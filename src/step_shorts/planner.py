"""Clip planning for the Studio's "New Project": any AI model, or an automatic split with no model.

Providers:
- Anthropic Claude via the official `anthropic` SDK (saved API key, ANTHROPIC_API_KEY, or `ant auth login`)
- Any OpenAI-compatible chat endpoint (OpenAI, OpenRouter, Gemini, Groq, Ollama, LM Studio, vLLM, ...)
- "none": a deterministic split of the transcript at pauses (no model, no key)

Whatever the model returns is validated and repaired before it becomes project steps: times are clamped
to the video, overlapping ranges merged, clips trimmed to the enforced max length, and titles made unique.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from .render import StepSpec, step_base_name
from .settings import PROVIDER_PRESETS, ModelSettings, get_api_key

DEFAULT_TARGET_SEC = 45.0
MIN_CLIP_SEC = 5.0

# Claude models that accept server-side refusal fallbacks (`fallbacks: "default"`).
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


class PlannerError(RuntimeError):
    """A readable failure to show in the Studio (bad key, unknown model, unreachable server, ...).

    `code` lets the Studio offer the right fix: "auth" (key), "model" (model/URL choice), "rate", "offline" or "".
    """

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": ["step", "tip"]},
                    "title": {"type": "string"},
                    "segments": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"start": {"type": "number"}, "end": {"type": "number"}},
                            "required": ["start", "end"],
                            "additionalProperties": False,
                        },
                    },
                    "description": {"type": "string"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["category", "title", "segments", "description", "hashtags"],
                "additionalProperties": False,
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["clips", "notes"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You turn long tutorial, how-to and hands-on demo videos into short-form clips.

Each clip must make sense on its own to someone who hasn't seen the rest: start where a thought starts and \
end after a finished sentence. A clip may join several ranges of the video (jump cuts) to drop tangents, \
long pauses, repeated takes and filler. Core process steps use category "step" and follow the order of the \
video; extra advice, warnings and gotchas use category "tip". Titles are short and specific (under 50 \
characters, no clip numbers). Descriptions are one or two plain sentences for the upload; hashtags have no \
"#". All times are seconds, taken from the transcript's (start s-end s) values.

Reply with JSON only, in the shape {"clips": [...], "notes": "..."}; use notes for anything the editor should know."""


def _constraints_text(duration: float, max_sec: float | None, max_clips: int, focus: str, instructions: str) -> str:
    longest = f"{max_sec:g} s (hard limit — never longer)" if max_sec else "no hard limit, but keep clips short"
    focus_text = {
        "steps_and_tips": "every core step of the process, plus the most useful tips",
        "steps_only": "the core steps of the process only",
        "highlights": "the most interesting, self-contained moments",
    }.get(focus, focus)
    parts = [
        f"Video length: {duration:.1f} s.",
        f"Longest allowed clip: {longest}. Aim for 20-60 s per clip.",
        f"At most {max_clips} clips. Cover: {focus_text}.",
    ]
    if instructions.strip():
        parts.append(f"Editor's instructions: {instructions.strip()}")
    return "\n".join(parts)


# ---------------------------------------------------------------- providers


def _parse_json_text(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise PlannerError("The model didn't return JSON. Try a stronger model or the automatic split.") from None
        try:
            data = json.loads(text[start : end + 1])
        except ValueError as exc:
            raise PlannerError(f"The model returned invalid JSON ({exc}).") from None
    if isinstance(data, list):
        data = {"clips": data, "notes": ""}
    if not isinstance(data, dict) or not isinstance(data.get("clips"), list):
        raise PlannerError("The model's reply had no 'clips' list.")
    return data


def _anthropic_client(settings: ModelSettings):
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise PlannerError(
            "The 'anthropic' package is not installed. Install the Studio extra: pip install \"step-shorts-mcp[studio]\"."
        ) from exc
    key, _ = get_api_key(settings.preset)
    try:
        return anthropic, (anthropic.Anthropic(api_key=key, timeout=settings.timeout_sec) if key
                           else anthropic.Anthropic(timeout=settings.timeout_sec))
    except Exception as exc:
        raise PlannerError(
            "No Anthropic credentials: save an API key in Studio → AI Model, set ANTHROPIC_API_KEY, "
            f"or run `ant auth login`. ({exc})",
            "auth",
        ) from exc


def _anthropic_error(anthropic: Any, exc: Exception, model: str) -> PlannerError:
    if isinstance(exc, anthropic.AuthenticationError):
        return PlannerError("Anthropic rejected the API key — check it in Studio → AI Model.", "auth")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return PlannerError(f"This API key can't use {model}.", "model")
    if isinstance(exc, anthropic.NotFoundError):
        return PlannerError(f"Model '{model}' was not found — pick one from the model list.", "model")
    if isinstance(exc, anthropic.RateLimitError):
        return PlannerError("Anthropic rate limit reached — try again in a minute.", "rate")
    if isinstance(exc, anthropic.APIConnectionError):
        return PlannerError("Couldn't reach the Anthropic API — check the internet connection.", "offline")
    if isinstance(exc, anthropic.APIStatusError):
        return PlannerError(f"Anthropic API error {exc.status_code}: {getattr(exc, 'message', exc)}")
    if "authentication" in str(exc).lower():  # the SDK found no key or sign-in at request time
        return PlannerError("No Anthropic credentials: save an API key in Studio → AI Model or run `ant auth login`.", "auth")
    return PlannerError(f"Anthropic request failed: {exc}")


def _call_anthropic(settings: ModelSettings, system: str, user: str) -> str:
    anthropic, client = _anthropic_client(settings)
    model = settings.resolved_model() or "claude-opus-5-5"
    base: dict[str, Any] = {
        "model": model,
        "max_tokens": 32000,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    rich = {**base, "output_config": {"effort": settings.effort, "format": {"type": "json_schema", "schema": PLAN_SCHEMA}}}
    try:
        try:
            if model in _FALLBACK_MODELS:
                # Server-side refusal fallback: if this model declines, the API re-runs on a fallback model.
                with client.beta.messages.stream(
                    **rich, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
                ) as stream:
                    msg = stream.get_final_message()
            else:
                with client.messages.stream(**rich) as stream:
                    msg = stream.get_final_message()
        except anthropic.BadRequestError:
            # Older or third-party-hosted models may not take effort / structured outputs: plain request.
            with client.messages.stream(**base) as stream:
                msg = stream.get_final_message()
    except PlannerError:
        raise
    except Exception as exc:
        raise _anthropic_error(anthropic, exc, model) from exc
    if msg.stop_reason == "refusal":
        raise PlannerError("The model declined this request. Try another model or the automatic split.")
    if msg.stop_reason == "max_tokens":
        raise PlannerError("The model's answer was cut off (too long). Ask for fewer clips.")
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _openai_headers(settings: ModelSettings) -> dict[str, str]:
    key, _ = get_api_key(settings.preset)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if settings.preset == "openrouter":
        headers["X-Title"] = "Step Shorts Studio"
    return headers


def _call_openai_compatible(settings: ModelSettings, system: str, user: str) -> str:
    import httpx

    base_url = settings.resolved_base_url()
    model = settings.resolved_model()
    if not base_url:
        raise PlannerError("Set the server URL for this provider in Studio → AI Model.", "model")
    if not model:
        raise PlannerError("Choose a model in Studio → AI Model.", "model")
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        "max_tokens": 16000,  # a cap, so a misbehaving model can't generate until the timeout
    }
    url = f"{base_url}/chat/completions"
    try:
        with httpx.Client(timeout=settings.timeout_sec) as http:
            resp = http.post(url, headers=_openai_headers(settings), json=body)
            # Servers differ: adapt and retry (at most 3 times) instead of failing on an optional field.
            for _ in range(3):
                if resp.status_code < 400 or resp.status_code in (401, 403, 404, 429):
                    break
                err = resp.text.lower()
                if "max_tokens" in err and "max_tokens" in body:
                    # Newer OpenAI models want max_completion_tokens; others may reject the size.
                    cap = body.pop("max_tokens")
                    if "max_completion_tokens" in err:
                        body["max_completion_tokens"] = cap
                elif "response_format" in body:
                    # JSON mode unsupported or broken (e.g. a llama.cpp grammar error): the prompt still asks
                    # for JSON and the reply is parsed leniently.
                    body.pop("response_format")
                elif "max_tokens" in body:
                    body.pop("max_tokens")
                else:
                    break
                resp = http.post(url, headers=_openai_headers(settings), json=body)
    except httpx.ConnectError as exc:
        hint = " Is the local server running?" if "localhost" in base_url or "127.0.0.1" in base_url else ""
        raise PlannerError(f"Couldn't connect to {base_url}.{hint}", "offline") from exc
    except httpx.TimeoutException as exc:
        raise PlannerError(f"{base_url} didn't answer within {settings.timeout_sec:g} s.") from exc
    if resp.status_code in (401, 403):
        raise PlannerError("The server rejected the API key — check it in Studio → AI Model.", "auth")
    if resp.status_code == 429:
        raise PlannerError("Rate limit or quota reached at the provider — try again later.", "rate")
    if resp.status_code == 404:
        raise PlannerError(f"Model '{model}' or the endpoint {url} was not found.", "model")
    if resp.status_code >= 400:
        raise PlannerError(f"{base_url} returned {resp.status_code}: {resp.text[:300]}")
    try:
        choice = resp.json()["choices"][0]
        content = choice["message"].get("content") or ""
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise PlannerError(f"Unexpected reply from {base_url}: {resp.text[:300]}") from exc
    if choice.get("finish_reason") == "length":
        raise PlannerError("The model's answer was cut off (too long or the context is too small).")
    return content


def list_models(settings: ModelSettings) -> list[str]:
    """Model ids the provider offers (for the Studio's model picker)."""
    if settings.kind == "none":
        return []
    if settings.kind == "anthropic":
        anthropic, client = _anthropic_client(settings)
        try:
            return [m.id for m in client.models.list(limit=100)]
        except Exception as exc:
            raise _anthropic_error(anthropic, exc, settings.resolved_model()) from exc
    import httpx

    base_url = settings.resolved_base_url()
    if not base_url:
        raise PlannerError("Set the server URL first.")
    try:
        resp = httpx.get(f"{base_url}/models", headers=_openai_headers(settings), timeout=20)
    except httpx.HTTPError as exc:
        raise PlannerError(f"Couldn't reach {base_url}: {exc}") from exc
    if resp.status_code in (401, 403):
        raise PlannerError("The server rejected the API key.", "auth")
    if resp.status_code >= 400:
        raise PlannerError(f"{base_url}/models returned {resp.status_code}")
    try:
        data = resp.json()
        items = data.get("data", data) if isinstance(data, dict) else data
        ids = sorted({str(m["id"]).removeprefix("models/") for m in items if isinstance(m, dict) and m.get("id")})
    except (ValueError, TypeError) as exc:
        raise PlannerError(f"Unexpected model list from {base_url}") from exc
    return ids


def test_connection(settings: ModelSettings) -> dict[str, Any]:
    """Check credentials and the chosen model without spending tokens (uses the provider's model list)."""
    if settings.kind == "none":
        return {"ok": True, "message": "No model needed — clips are split automatically."}
    models = list_models(settings)
    model = settings.resolved_model()
    if model and models and model not in models:
        return {"ok": False, "message": f"Connected, but '{model}' isn't in this provider's model list.", "models": models[:200]}
    return {"ok": True, "message": f"Connected — {len(models)} models available." + (f" Using {model}." if model else ""),
            "models": models[:200]}


# ---------------------------------------------------------------- automatic split (no model)


def _title_from_text(text: str, n: int) -> str:
    words = re.findall(r"[\w'’-]+", text)
    if not words:
        return f"Part {n}"
    title = " ".join(words[:7])
    return title[:1].upper() + title[1:]


def heuristic_plan(segments: list[dict[str, Any]], duration: float, max_sec: float | None, max_clips: int) -> dict[str, Any]:
    """Split the transcript into consecutive clips at natural pauses, aiming for ~45 s (never over max_sec).

    The clips cover the whole video: when ~45 s clips would need more than `max_clips`, the clips are made
    longer (up to max_sec). If even that isn't enough, the plan stops early and `notes` says where.
    """
    target = min(DEFAULT_TARGET_SEC, max_sec * 0.9) if max_sec else DEFAULT_TARGET_SEC
    spoken = [s for s in segments if str(s.get("text", "")).strip()]
    if spoken and max_clips > 0:
        span = float(spoken[-1]["end"]) - float(spoken[0]["start"])
        # A clip can end at the first pause past 60 % of the target; sizing for that worst case keeps the
        # count within max_clips.
        needed = span / max_clips / 0.6
        if needed > target:
            target = min(needed, max_sec * 0.9) if max_sec else needed
    limit = max_sec * 0.98 if max_sec else target * 2
    clips: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []

    def flush() -> None:
        if not cur:
            return
        start, end = float(cur[0]["start"]), float(cur[-1]["end"])
        if end - start >= MIN_CLIP_SEC:
            clips.append({"category": "step", "title": _title_from_text(" ".join(s.get("text", "") for s in cur), len(clips) + 1),
                          "segments": [{"start": max(0.0, start - 0.1), "end": min(duration, end + 0.25)}],
                          "description": "", "hashtags": []})
        cur.clear()

    prev_end = None
    for seg in segments:
        if not str(seg.get("text", "")).strip():
            continue
        s, e = float(seg["start"]), float(seg["end"])
        gap = s - prev_end if prev_end is not None else 0.0
        length = (e - float(cur[0]["start"])) if cur else (e - s)
        if cur and (length > limit or (length >= target * 0.6 and gap >= 0.8) or length >= target * 1.4):
            flush()
        cur.append(seg)
        prev_end = e
    flush()
    plan: dict[str, Any] = {
        "clips": clips[:max_clips],
        "notes": "Split automatically at pauses (no AI model). Rename and trim clips in the Studio.",
    }
    if len(clips) > max_clips:
        covered = float(clips[max_clips - 1]["segments"][0]["end"])
        plan["coverage_warning"] = (
            f"Only the first {covered:.0f} s of the {duration:.0f} s video is covered: {max_clips} clips can't hold "
            "more at this max length. Raise the number of clips or the max length to cover the rest."
        )
    return plan


# ---------------------------------------------------------------- validation / repair


def _clean_segments(raw: Any, duration: float) -> list[tuple[float, float]]:
    pairs: list[tuple[float, float]] = []
    for seg in raw or []:
        try:
            if isinstance(seg, dict):
                s, e = float(seg["start"]), float(seg["end"])
            else:
                s, e = float(seg[0]), float(seg[1])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        s, e = max(0.0, min(s, duration)), max(0.0, min(e, duration))
        if e - s >= 0.5:
            pairs.append((round(s, 2), round(e, 2)))
    pairs.sort()
    merged: list[tuple[float, float]] = []
    for s, e in pairs:
        if merged and s <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def _trim_to(pairs: list[tuple[float, float]], max_sec: float) -> list[tuple[float, float]]:
    out, total = [], 0.0
    for s, e in pairs:
        room = max_sec - total
        if room < 0.5:
            break
        e = min(e, s + room)
        out.append((s, round(e, 2)))
        total += e - s
    return out


def plan_to_steps(plan: dict[str, Any], duration: float, max_sec: float | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Turn a (possibly messy) model plan into valid StepSpec dicts + warnings."""
    warnings: list[str] = []
    steps: list[dict[str, Any]] = []
    counters = {"step": 0, "tip": 0}
    seen_names: set[str] = set()
    for i, clip in enumerate(plan.get("clips") or []):
        if not isinstance(clip, dict):
            continue
        pairs = _clean_segments(clip.get("segments"), duration)
        if not pairs:
            warnings.append(f"Skipped clip {i + 1}: no valid time ranges.")
            continue
        total = sum(e - s for s, e in pairs)
        if max_sec and total > max_sec:
            pairs = _trim_to(pairs, max_sec)
            warnings.append(f"Trimmed '{clip.get('title', '')}' from {total:.0f} s to the {max_sec:g} s max.")
        if sum(e - s for s, e in pairs) < MIN_CLIP_SEC:
            warnings.append(f"Skipped '{clip.get('title', '')}': shorter than {MIN_CLIP_SEC:g} s.")
            continue
        category = "tip" if str(clip.get("category", "step")).lower() == "tip" else "step"
        counters[category] += 1
        title = re.sub(r"\s+", " ", str(clip.get("title") or "").strip())[:80] or f"Part {i + 1}"
        step: dict[str, Any] = {
            "step_number": counters[category],
            "category": category,
            "title": title,
            "description": str(clip.get("description") or "").strip()[:2000],
            "hashtags": [str(h).lstrip("#").strip() for h in (clip.get("hashtags") or []) if str(h).strip()][:10],
        }
        if len(pairs) == 1:
            step["start"], step["end"] = pairs[0]
        else:
            step["segments"] = [list(p) for p in pairs]
        try:
            spec = StepSpec(**step)
        except Exception as exc:
            warnings.append(f"Skipped '{title}': {exc}")
            counters[category] -= 1
            continue
        name = step_base_name(spec)
        n = 2
        while name in seen_names:  # unique file names
            spec.title = f"{title} ({n})"
            step["title"] = spec.title
            name = step_base_name(spec)
            n += 1
        seen_names.add(name)
        steps.append(step)
    return steps, warnings


# ---------------------------------------------------------------- entry point


def propose_clips(
    transcript_json_path: str | Path,
    readable_transcript: str,
    duration: float,
    settings: ModelSettings,
    max_sec: float | None = None,
    max_clips: int = 12,
    focus: str = "steps_and_tips",
    instructions: str = "",
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Plan clips with the configured model (or the automatic split). Returns {steps, notes, warnings, planner}."""
    data = json.loads(Path(transcript_json_path).read_text(encoding="utf-8"))
    segments = data.get("segments") or []
    if not any(str(s.get("text", "")).strip() for s in segments):
        raise PlannerError("The transcript is empty — this video has no detectable speech to plan clips from.")
    warnings: list[str] = []
    if settings.kind == "none":
        plan = heuristic_plan(segments, duration, max_sec, max_clips)
        planner = "automatic split"
    else:
        user = _constraints_text(duration, max_sec, max_clips, focus, instructions) + "\n\nTranscript:\n" + readable_transcript
        model = settings.resolved_model()
        label = PROVIDER_PRESETS.get(settings.preset, {}).get("label", settings.preset)
        if settings.preset == "ollama" and len(user) > 12000:
            warnings.append("Long transcript: Ollama cuts off prompts beyond the model's context length "
                            "(raise OLLAMA_CONTEXT_LENGTH if clips only cover the start of the video).")
        if progress:
            progress(f"Asking {model or label} to plan clips")
        text = (_call_anthropic if settings.kind == "anthropic" else _call_openai_compatible)(settings, SYSTEM_PROMPT, user)
        plan = _parse_json_text(text)
        planner = f"{label}: {model}" if model else label
    steps, fix_warnings = plan_to_steps(plan, duration, max_sec)
    warnings += fix_warnings
    if plan.get("coverage_warning"):
        warnings.append(str(plan["coverage_warning"]))
    if not steps:
        raise PlannerError("No usable clips came back. Try again, another model, or the automatic split.")
    return {"steps": steps, "notes": str(plan.get("notes") or ""), "warnings": warnings, "planner": planner}
