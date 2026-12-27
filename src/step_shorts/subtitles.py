"""ASS subtitle generator with word-level active highlighting from faster-whisper output."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _strip_punct(token: str) -> tuple[str, str, str]:
    """Split a word token into (leading_punct, core_word, trailing_punct)."""
    # \W (not [^A-Za-z0-9]) so accented letters like "é" in "café" count as part of the word.
    m = re.match(r"^([\W_]*)(.*?)([\W_]*)$", token)
    if not m:
        return "", token, ""
    return m.group(1), m.group(2), m.group(3)


def apply_caption_fixes(
    words: list[dict[str, Any]],
    caption_fixes: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """Apply case-insensitive word/phrase replacements while preserving word timestamps."""
    if not caption_fixes or not words:
        return words

    # Sort longest source phrases first so multi-word matches win over single words
    rules: list[tuple[list[str], list[str]]] = []
    for wrong, right in sorted(caption_fixes.items(), key=lambda kv: len(kv[0]), reverse=True):
        w_tokens = [t.lower() for t in wrong.strip().split() if t.strip()]
        r_tokens = [t for t in right.strip().split() if t.strip()]
        if w_tokens and r_tokens:
            rules.append((w_tokens, r_tokens))

    if not rules:
        return words

    result = [dict(w) for w in words]
    i = 0
    while i < len(result):
        matched = False
        for w_tokens, r_tokens in rules:
            n = len(w_tokens)
            if i + n > len(result):
                continue
            window_cores = [_strip_punct(result[i + k]["word"])[1].lower() for k in range(n)]
            if window_cores == w_tokens:
                lead_p = _strip_punct(result[i]["word"])[0]
                trail_p = _strip_punct(result[i + n - 1]["word"])[2]
                span_start = float(result[i]["start"])
                span_end = float(result[i + n - 1]["end"])
                step_dur = max(0.05, (span_end - span_start) / len(r_tokens))

                replacement_items: list[dict[str, Any]] = []
                for idx, r_tok in enumerate(r_tokens):
                    tok_str = r_tok
                    if idx == 0:
                        tok_str = f"{lead_p}{tok_str}"
                    if idx == len(r_tokens) - 1:
                        tok_str = f"{tok_str}{trail_p}"
                    replacement_items.append(
                        {
                            "word": tok_str,
                            "start": span_start + idx * step_dur,
                            "end": span_start + (idx + 1) * step_dur,
                        }
                    )
                result[i : i + n] = replacement_items
                i += len(replacement_items)
                matched = True
                break
        if not matched:
            i += 1
    return result


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    total_cs = int(round(seconds * 100))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _hex_to_ass_bgr(hex_color: str) -> str:
    """Convert #RRGGBB to ASS &H00BBGGRR&."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "&H0015CCFA&"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}&".upper()


def transcript_words(transcript_json_path: str | Path) -> list[dict[str, float | str]]:
    """All words in the transcript as a flat, time-sorted list (zero-length words dropped)."""
    data = load_transcript(transcript_json_path)
    words: list[dict[str, float | str]] = []
    for seg in data.get("segments", []):
        for w in seg.get("words") or []:
            ws, we = float(w["start"]), float(w["end"])
            if we > ws:
                words.append({"word": str(w.get("word", "")).strip(), "start": ws, "end": we})
    words.sort(key=lambda w: float(w["start"]))
    return words


# How far an edge may move to stop it cutting through a word, and the breathing room kept around speech.
SNAP_MAX_SHIFT_SEC = 0.6
SNAP_START_PAD_SEC = 0.08
SNAP_END_PAD_SEC = 0.15
_SNAP_EPS = 0.04


def _word_at(words: list[dict[str, Any]], t: float) -> int | None:
    for i, w in enumerate(words):
        if float(w["start"]) + _SNAP_EPS < t < float(w["end"]) - _SNAP_EPS:
            return i
        if float(w["start"]) > t:
            return None
    return None


def _ends_sentence(word: Any) -> bool:
    return str(word.get("word", "")).rstrip("\"')").endswith((".", "!", "?"))


def _snap_edge(words: list[dict[str, Any]], t: float, is_start: bool) -> tuple[float, str]:
    """Move one clip edge out of the word it cuts through (into a neighbouring gap). Returns (time, word)."""
    i = _word_at(words, t)
    if i is None:
        return t, ""
    w = words[i]
    ws, we = float(w["start"]), float(w["end"])
    prev_end = float(words[i - 1]["end"]) if i > 0 else None
    next_start = float(words[i + 1]["start"]) if i + 1 < len(words) else None
    before = max(0.0, ws - SNAP_START_PAD_SEC if prev_end is None else max((prev_end + ws) / 2.0, ws - SNAP_START_PAD_SEC))
    after = we + SNAP_END_PAD_SEC if next_start is None else min((we + next_start) / 2.0, we + SNAP_END_PAD_SEC)

    if is_start:
        # Keep the word, unless it's the last word of the previous sentence ("...let it go.|So next").
        target = after if _ends_sentence(w) else before
    else:
        # Keep the word, unless it's the first word of a new sentence ("...it sets.| Now we").
        starts_sentence = i > 0 and _ends_sentence(words[i - 1])
        target = before if starts_sentence else after
    if abs(target - t) > SNAP_MAX_SHIFT_SEC:
        return t, ""
    return round(target, 2), str(w.get("word", ""))


def snap_segments_to_words(
    transcript_json_path: str | Path,
    segments: list[tuple[float, float]],
) -> tuple[list[tuple[float, float]], list[dict[str, Any]]]:
    """Nudge segment edges that fall inside a spoken word to the nearest gap between words.

    Returns (new_segments, adjustments). Idempotent: snapped edges sit in gaps, so snapping again is a no-op.
    """
    words = transcript_words(transcript_json_path)
    if not words:
        return list(segments), []
    out: list[tuple[float, float]] = []
    changes: list[dict[str, Any]] = []
    for idx, (s, e) in enumerate(segments):
        s, e = float(s), float(e)
        ns, s_word = _snap_edge(words, s, is_start=True)
        ne, e_word = _snap_edge(words, e, is_start=False)
        if ne <= ns + 0.2:  # never collapse a segment
            (ns, s_word), (ne, e_word) = (s, ""), (e, "")
        for edge, old, new, word in (("start", s, ns, s_word), ("end", e, ne, e_word)):
            if abs(new - old) > 1e-6:
                changes.append({"segment": idx + 1, "edge": edge, "from": round(old, 2), "to": new, "word": word})
        out.append((ns, ne))
    return out, changes


_TRANSCRIPT_CACHE: dict[tuple[str, float, int], dict[str, Any]] = {}


def load_transcript(transcript_json_path: str | Path) -> dict[str, Any]:
    """Parse a transcript JSON once per (path, mtime, size) — renders read it for every clip & segment."""
    path = Path(transcript_json_path)
    st = path.stat()
    key = (str(path.resolve()), st.st_mtime, st.st_size)
    cached = _TRANSCRIPT_CACHE.get(key)
    if cached is None:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if len(_TRANSCRIPT_CACHE) > 8:
            _TRANSCRIPT_CACHE.clear()
        _TRANSCRIPT_CACHE[key] = cached
    return cached


def extract_words_for_window(
    transcript_json_path: str | Path,
    clip_start: float,
    clip_end: float,
    speed: float = 1.0,
    caption_fixes: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return word timestamps shifted into [0, (clip_end - clip_start)/speed]."""
    data = load_transcript(transcript_json_path)
    words_out: list[dict[str, Any]] = []

    for seg in data.get("segments", []):
        seg_words = seg.get("words") or []
        if seg_words:
            for w in seg_words:
                ws = float(w["start"])
                we = float(w["end"])
                # Only caption words whose midpoint is inside the clip: a word mostly cut away at a
                # jump cut / clip edge isn't heard, so it must not flash on screen either.
                mid = (ws + we) / 2.0
                if mid < clip_start or mid >= clip_end:
                    continue
                src_rel_start = max(0.0, ws - clip_start)
                src_rel_end = max(src_rel_start + 0.05, min(clip_end, we) - clip_start)
                rel_start = src_rel_start / speed
                rel_end = src_rel_end / speed
                text = str(w.get("word", "")).strip()
                if text:
                    words_out.append({"word": text, "start": rel_start, "end": rel_end})
        else:
            # Fallback if word timestamps are missing
            ss = float(seg["start"])
            se = float(seg["end"])
            if se <= clip_start or ss >= clip_end:
                continue
            tokens = str(seg.get("text", "")).strip().split()
            if not tokens:
                continue
            src_rel_s = max(0.0, ss - clip_start)
            rel_s = src_rel_s / speed
            rel_e = max(src_rel_s + 0.1, min(clip_end, se) - clip_start) / speed
            step = (rel_e - rel_s) / len(tokens)
            for i, tok in enumerate(tokens):
                words_out.append({"word": tok, "start": rel_s + i * step, "end": rel_s + (i + 1) * step})

    return apply_caption_fixes(words_out, caption_fixes)


def extract_words_for_segments(
    transcript_json_path: str | Path,
    segments: list[tuple[float, float]],
    speed: float = 1.0,
    caption_fixes: dict[str, str] | None = None,
    speeds: list[float] | None = None,
    skip: list[bool] | None = None,
) -> list[dict[str, Any]]:
    """Return word timestamps across one or more jump-cut segments, shifted into continuous output time.

    `speeds` gives each segment's playback speed (default: `speed` for all); segments flagged in `skip`
    (fast-forwarded action) get no captions but still advance the timeline.
    """
    combined: list[dict[str, Any]] = []
    offset = 0.0
    for idx, (seg_start, seg_end) in enumerate(segments):
        seg_speed = speeds[idx] if speeds else speed
        if skip and skip[idx]:
            offset += (seg_end - seg_start) / seg_speed
            continue
        seg_words = extract_words_for_window(
            transcript_json_path,
            seg_start,
            seg_end,
            speed=seg_speed,
            caption_fixes=caption_fixes,
        )
        for w in seg_words:
            combined.append(
                {
                    "word": w["word"],
                    "start": w["start"] + offset,
                    "end": w["end"] + offset,
                }
            )
        offset += (seg_end - seg_start) / seg_speed
    return combined


def extract_plain_text_for_segments(
    transcript_json_path: str | Path,
    segments: list[tuple[float, float]],
    caption_fixes: dict[str, str] | None = None,
) -> str:
    """Return plain transcript text across one or more segments (marking jump cuts with ' / ')."""
    parts = [
        extract_plain_text_for_window(transcript_json_path, s, e, caption_fixes=caption_fixes)
        for s, e in segments
    ]
    return " / ".join(p for p in parts if p).strip()


def extract_plain_text_for_window(
    transcript_json_path: str | Path,
    clip_start: float,
    clip_end: float,
    caption_fixes: dict[str, str] | None = None,
) -> str:
    """Return plain transcript text overlapping a clip window."""
    words = extract_words_for_window(
        transcript_json_path, clip_start, clip_end, speed=1.0, caption_fixes=caption_fixes
    )
    return " ".join(w["word"] for w in words).strip()


def write_ass_subtitles(
    words: list[dict[str, Any]],
    output_ass_path: str | Path,
    *,
    play_res_x: int = 1080,
    play_res_y: int = 1920,
    top_y: int = 1450,
    font_size: int = 60,
    highlight_hex: str = "#FACC15",
    max_words_per_chunk: int = 6,
    max_chars_per_line: int = 20,
    font_name: str = "Inter",
    callouts: list[tuple[float, float, str]] | None = None,
    callout_y: int = 560,
    end_card: tuple[float, float, str] | None = None,
    end_card_y: int = 960,
) -> Path:
    """Write rock-steady Shorts-style .ass subtitles with zero vertical/horizontal jump.

    Uses top-center anchoring (Alignment=8) at a fixed Y coordinate, WrapStyle: 2
    (explicit balanced line breaks only), and color-only active-word highlighting
    (no font weight toggles) so text never shifts or bounces between words or lines.

    `callouts` (start, end, text) are on-screen labels in an accent box (e.g. "40 mm rebar cover");
    `end_card` is a closing message box. Both use their own layers/positions, so caption timing
    invariants are unaffected.
    """
    out_path = Path(output_ass_path)
    highlight_bgr = _hex_to_ass_bgr(highlight_hex)

    # Group words into balanced 1-2 line chunks (up to max_words_per_chunk / ~2*max_chars_per_line)
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    max_chunk_chars = max_chars_per_line * 2

    for w in words:
        word_text = w["word"]
        gap = (w["start"] - current[-1]["end"]) if current else 0.0
        ends_sentence = bool(current and current[-1]["word"][-1:] in ".!?")

        if current and (
            len(current) >= max_words_per_chunk
            or current_chars + len(word_text) + 1 > max_chunk_chars
            or gap > 0.55
            or ends_sentence
        ):
            chunks.append(current)
            current = []
            current_chars = 0

        current.append(w)
        current_chars += len(word_text) + 1

    if current:
        chunks.append(current)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: {play_res_y}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},&H00FFFFFF,&H00FFFFFF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,8,70,70,{top_y},1
Style: Callout,{font_name},{int(font_size * 0.8)},&H002A170F,&H002A170F,{highlight_bgr},&H00000000,-1,0,0,0,100,100,0,0,3,16,0,8,70,70,{callout_y},1
Style: EndCard,{font_name},{int(font_size * 0.85)},&H00FFFFFF,&H00FFFFFF,&H33000000,&H00000000,-1,0,0,0,100,100,0,0,3,26,0,5,70,70,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[tuple[float, float, str]] = []
    pos_x = play_res_x // 2
    for chunk_idx, chunk in enumerate(chunks):
        # Decide fixed line-break index once for the entire chunk so lines never re-wrap mid-chunk
        joined_len = sum(len(item["word"]) for item in chunk) + max(0, len(chunk) - 1)
        break_after: int | None = None
        if joined_len > max_chars_per_line and len(chunk) >= 2:
            best_idx = 0
            best_diff = 10**9
            for split_i in range(len(chunk) - 1):
                l1 = sum(len(x["word"]) for x in chunk[: split_i + 1]) + split_i
                l2 = sum(len(x["word"]) for x in chunk[split_i + 1 :]) + (len(chunk) - split_i - 2)
                diff = abs(l1 - l2)
                if diff < best_diff:
                    best_diff = diff
                    best_idx = split_i
            break_after = best_idx

        next_chunk_start = chunks[chunk_idx + 1][0]["start"] if chunk_idx + 1 < len(chunks) else None

        for active_idx, active_word in enumerate(chunk):
            ev_start = active_word["start"]
            if active_idx + 1 < len(chunk):
                ev_end = chunk[active_idx + 1]["start"]
            else:
                ev_end = active_word["end"] + 0.08
                if next_chunk_start is not None:
                    ev_end = min(ev_end, next_chunk_start)

            # Guarantee strictly non-overlapping timestamps
            if events and ev_start < events[-1][1]:
                ev_start = events[-1][1]
            if ev_end <= ev_start:
                ev_end = ev_start + 0.04

            line1_parts: list[str] = []
            line2_parts: list[str] = []
            for idx, item in enumerate(chunk):
                safe = _escape_ass(item["word"])
                if idx == active_idx:
                    # Color-only change (font is already bold) -> zero glyph-width shift
                    token_str = f"{{\\c{highlight_bgr}}}{safe}{{\\c&H00FFFFFF&}}"
                else:
                    token_str = safe

                if break_after is not None and idx > break_after:
                    line2_parts.append(token_str)
                else:
                    line1_parts.append(token_str)

            line_text = " ".join(line1_parts)
            if line2_parts:
                line_text += "\\N" + " ".join(line2_parts)

            # Explicit \an8\pos(x,y) disables libass collision-avoidance vertical shifting completely
            events.append((ev_start, ev_end, f"{{\\an8\\pos({pos_x},{top_y})}}{line_text}"))

    # Final safety pass: clamp every event end <= next event start so zero overlap can ever occur
    dialogue_lines: list[str] = []
    for i, (ev_start, ev_end, text) in enumerate(events):
        if i + 1 < len(events) and ev_end > events[i + 1][0]:
            ev_end = events[i + 1][0]
        if ev_end <= ev_start:
            continue
        dialogue_lines.append(
            f"Dialogue: 0,{_ass_time(ev_start)},{_ass_time(ev_end)},Default,,0,0,0,,{text}"
        )

    for c_start, c_end, c_text in callouts or []:
        if c_end > c_start and c_text.strip():
            dialogue_lines.append(
                f"Dialogue: 1,{_ass_time(c_start)},{_ass_time(c_end)},Callout,,0,0,0,,"
                f"{{\\an8\\pos({pos_x},{callout_y})\\fad(150,150)}}{_escape_ass(c_text.strip())}"
            )
    if end_card and end_card[1] > end_card[0] and end_card[2].strip():
        dialogue_lines.append(
            f"Dialogue: 2,{_ass_time(end_card[0])},{_ass_time(end_card[1])},EndCard,,0,0,0,,"
            f"{{\\an5\\pos({pos_x},{end_card_y})\\fad(200,0)}}{_escape_ass(end_card[2].strip())}"
        )

    out_path.write_text(header + "\n".join(dialogue_lines) + "\n", encoding="utf-8")
    return out_path
