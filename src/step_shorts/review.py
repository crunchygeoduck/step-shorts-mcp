"""Self-contained HTML visual review gallery (review.html) for rendered Shorts."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .media import format_timestamp


def write_review_html(
    output_dir: Path,
    source_filename: str,
    clips: list[dict[str, Any]],
    excerpts: list[str],
    brand_name: str = "",
) -> Path:
    """Generate a zero-dependency review.html gallery to watch all rendered Shorts side-by-side."""
    cards: list[str] = []
    for clip, excerpt in zip(clips, excerpts):
        is_tip = clip.get("category") == "tip" or str(clip.get("base_name", "")).startswith("tip_")
        badge = f"PRO TIP {clip['step_number']}" if is_tip else f"STEP {clip['step_number']}"
        badge_cls = "badge tip" if is_tip else "badge step"
        error = clip.get("error")
        short_rel = Path(clip["short_path"]).name if clip.get("short_path") else ""
        title_esc = html.escape(str(clip["title"]))
        dur = clip.get("output_duration_sec", 0)
        segs = clip.get("segments") or []
        seg_str = " + ".join(
            f"{format_timestamp(seg[0])}→{format_timestamp(seg[1])}"
            + (f" ({float(seg[2]):g}x)" if len(seg) > 2 and abs(float(seg[2]) - 1) > 1e-3 else "")
            for seg in segs
        )
        jump_pill = f'<span class="meta-pill">{len(segs)}-seg jump cut</span>' if len(segs) > 1 else ""

        landscape_link = ""
        if clip.get("landscape_path"):
            l_rel = Path(clip["landscape_path"]).name
            landscape_link = f'<a class="web-link" href="{html.escape(l_rel)}" target="_blank">16:9 Web Clip</a>'

        excerpt_esc = html.escape(excerpt) if excerpt else "<em>No transcript excerpt</em>"
        if error:
            video_html = (
                '<div class="render-error"><strong>Render failed</strong>'
                f"<pre>{html.escape(str(error)[-1200:])}</pre></div>"
            )
        else:
            video_html = (
                '<div class="video-wrap">'
                f'<video controls preload="metadata" playsinline src="{html.escape(short_rel)}"></video>'
                "</div>"
            )
        cards.append(
            f"""
            <article class="card">
              <div class="card-head">
                <span class="{badge_cls}">{html.escape(badge)}</span>
                <span class="dur">{dur:.1f}s</span>
              </div>
              <h2>{title_esc}</h2>
              {video_html}
              <div class="meta">
                <span class="meta-pill">{html.escape(seg_str)}</span>
                {jump_pill}
                {landscape_link}
              </div>
              <details class="transcript">
                <summary>Transcript</summary>
                <p>{excerpt_esc}</p>
              </details>
            </article>
            """
        )

    brand_header = f"<span class='brand'>{html.escape(brand_name)}</span>" if brand_name else ""
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Shorts Review — {html.escape(source_filename)}</title>
  <style>
    :root {{ --bg: #0b1120; --card: #111827; --border: #1f2937; --text: #f8fafc; --muted: #94a3b8; --accent: #f59e0b; --tip: #38bdf8; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); padding: 28px; }}
    header {{ max-width: 1400px; margin: 0 auto 24px; display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 12px; border-bottom: 1px solid var(--border); padding-bottom: 16px; }}
    .brand {{ font-size: 12px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent); font-weight: 700; display: block; margin-bottom: 4px; }}
    h1 {{ margin: 0; font-size: 22px; }}
    .sub {{ color: var(--muted); font-size: 14px; margin-top: 4px; }}
    .grid {{ max-width: 1400px; margin: 0 auto; display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 20px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px; display: flex; flex-direction: column; gap: 10px; }}
    .card-head {{ display: flex; justify-content: space-between; align-items: center; }}
    .badge {{ font-size: 11px; font-weight: 800; padding: 4px 10px; border-radius: 999px; letter-spacing: 0.05em; }}
    .badge.step {{ background: var(--accent); color: #0f172a; }}
    .badge.tip {{ background: var(--tip); color: #0f172a; }}
    .dur {{ font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }}
    h2 {{ margin: 0; font-size: 16px; line-height: 1.3; }}
    .video-wrap {{ width: 100%; aspect-ratio: 9 / 16; background: #000; border-radius: 10px; overflow: hidden; }}
    video {{ width: 100%; height: 100%; object-fit: contain; display: block; }}
    .meta {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .meta-pill {{ font-size: 11px; color: var(--muted); background: #1e293b; padding: 3px 8px; border-radius: 6px; }}
    .web-link {{ font-size: 11px; color: var(--accent); text-decoration: none; font-weight: 600; margin-left: auto; }}
    .web-link:hover {{ text-decoration: underline; }}
    .render-error {{ background: #3f1d1d; border: 1px solid #7f1d1d; color: #fecaca; border-radius: 10px; padding: 12px; font-size: 12px; }}
    .render-error pre {{ white-space: pre-wrap; word-break: break-word; margin: 8px 0 0; max-height: 240px; overflow: auto; }}
    details.transcript {{ font-size: 12px; color: var(--muted); border-top: 1px solid var(--border); padding-top: 8px; }}
    details.transcript summary {{ cursor: pointer; font-weight: 600; color: #cbd5e1; }}
    details.transcript p {{ margin: 8px 0 0; line-height: 1.5; }}
  </style>
</head>
<body>
  <header>
    <div>
      {brand_header}
      <h1>{html.escape(source_filename)}</h1>
      <div class="sub">{len(clips)} rendered Shorts &middot; Edit <code>project.json</code> and re-run <code>render_project</code> to tweak any individual clip.</div>
    </div>
  </header>
  <main class="grid">
    {''.join(cards)}
  </main>
</body>
</html>
"""
    review_path = output_dir / "review.html"
    review_path.write_text(page, encoding="utf-8")
    return review_path
