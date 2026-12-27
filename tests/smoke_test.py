"""End-to-end smoke test for step-shorts-mcp (all v4 UX & polish features)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw

from step_shorts.brand import load_brand_profile
from step_shorts.media import detect_dead_air, detect_scene_cuts, extract_keyframes, inspect_video, list_videos
from step_shorts.render import render_project, render_step_shorts
from step_shorts.server import (
    edit_tutorial_into_shorts,
    extract_keyframes as mcp_extract_keyframes,
    mcp,
    preview_rendered_clip,
)
from step_shorts.speech_clean import clean_speech_video, resolve_speech_isolator
from step_shorts.subtitles import apply_caption_fixes
from step_shorts.transcribe import format_readable_transcript


def main() -> None:
    print(f"Loaded MCP server: {mcp.name}")

    # 0. Verify 1-click MCP prompt template (both with and without video_path)
    p_auto = edit_tutorial_into_shorts()
    assert "list_videos" in p_auto and "review.html" in p_auto
    p_explicit = edit_tutorial_into_shorts("C:/Videos/oven.mp4")
    assert "C:/Videos/oven.mp4" in p_explicit and "Pro-Tips" in p_explicit
    print("OK edit_tutorial_into_shorts prompt template (auto + explicit)")

    # 1. Verify caption_fixes
    raw_words = [
        {"word": "Welcome", "start": 0.0, "end": 0.4},
        {"word": "to", "start": 0.4, "end": 0.6},
        {"word": "Fieldstone", "start": 0.6, "end": 1.1},
        {"word": "Company,", "start": 1.1, "end": 1.6},
        {"word": "tie", "start": 1.6, "end": 1.9},
        {"word": "your", "start": 1.9, "end": 2.1},
        {"word": "Rio.", "start": 2.1, "end": 2.5},
    ]
    fixed = apply_caption_fixes(raw_words, {"Fieldstone Company": "Field Stone Company", "Rio": "Reo"})
    fixed_text = " ".join(w["word"] for w in fixed)
    assert fixed_text == "Welcome to Field Stone Company, tie your Reo.", fixed_text
    print("OK apply_caption_fixes:", fixed_text)

    # 2. Verify scene/pause boundary markers
    marked = format_readable_transcript(
        [
            {"start": 0.0, "end": 2.0, "text": "Step one intro."},
            {"start": 5.5, "end": 8.0, "text": "Now step two begins."},
        ],
        scene_cuts=[5.2],
        pause_threshold_sec=2.0,
    )
    assert "SCENE CUT + PAUSE 3.5s" in marked, marked
    print("OK scene/pause boundary markers")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sample_mp4 = tmp_dir / "sample_grill_demo.mp4"

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1280x720:rate=30:duration=6",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=6",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(sample_mp4),
            ],
            check=True,
            capture_output=True,
        )

        # 3. Verify list_videos discovery
        listed = list_videos(tmp_dir)
        assert listed["count"] == 1 and listed["videos"][0]["filename"] == "sample_grill_demo.mp4", listed
        print("OK list_videos:", listed["videos"][0]["filename"])

        # 4. Verify brand.json with relative logo_path & videos_dir
        logo_png = tmp_dir / "logo.png"
        logo_img = Image.new("RGBA", (240, 60), (245, 158, 11, 220))
        ImageDraw.Draw(logo_img).text((20, 20), "DEMO LOGO", fill=(15, 23, 42, 255))
        logo_img.save(logo_png)

        brand_json = tmp_dir / "brand.json"
        brand_json.write_text(
            json.dumps(
                {
                    "brand_name": "DEMO GRILLS",
                    "logo_path": "logo.png",
                    "videos_dir": str(tmp_dir),
                    "bg_color": "#0F172A",
                    "accent_color": "#F59E0B",
                    "initial_prompt": "Field Stone Company, Reo, troweling",
                    "caption_fixes": {
                        "Fieldstone Company": "Field Stone Company",
                        "Rio": "Reo",
                        "trailing": "troweling",
                    },
                }
            ),
            encoding="utf-8",
        )
        brand = load_brand_profile(brand_json)
        assert brand.logo_path == str(logo_png.resolve()) and brand.videos_dir == str(tmp_dir)
        print("OK load_brand_profile (logo + videos_dir)")

        # 5. Verify MCP ImageContent return from extract_keyframes
        kf_items = mcp_extract_keyframes(str(sample_mp4), output_dir=str(tmp_dir / "work"), max_frames=4, columns=2)
        mime = getattr(kf_items[1], "mime_type", None) or getattr(kf_items[1], "mimeType", None)
        assert len(kf_items) == 2 and kf_items[1].type == "image" and mime == "image/jpeg"
        print("OK MCP extract_keyframes ImageContent")

        meta = inspect_video(sample_mp4)
        da = detect_dead_air(sample_mp4)
        cuts = detect_scene_cuts(sample_mp4)
        print("OK inspect/dead_air/scene_cuts:", meta["duration_formatted"], f"silences={da['silence_count']} cuts={len(cuts)}")

        transcript_path = tmp_dir / "work" / "transcript_test.json"
        transcript_payload = {
            "video_path": str(sample_mp4),
            "segments": [
                {
                    "id": 0,
                    "start": 0.2,
                    "end": 2.8,
                    "text": "Fieldstone Company checks the Rio.",
                    "words": [
                        {"word": "Fieldstone", "start": 0.2, "end": 0.8},
                        {"word": "Company", "start": 0.8, "end": 1.4},
                        {"word": "checks", "start": 1.4, "end": 1.9},
                        {"word": "the", "start": 1.9, "end": 2.2},
                        {"word": "Rio.", "start": 2.2, "end": 2.8},
                    ],
                },
                {
                    "id": 1,
                    "start": 3.1,
                    "end": 5.6,
                    "text": "Next start trailing the slab.",
                    "words": [
                        {"word": "Next", "start": 3.1, "end": 3.5},
                        {"word": "start", "start": 3.5, "end": 4.0},
                        {"word": "trailing", "start": 4.0, "end": 4.7},
                        {"word": "the", "start": 4.7, "end": 5.0},
                        {"word": "slab.", "start": 5.0, "end": 5.6},
                    ],
                },
            ],
        }
        transcript_path.write_text(json.dumps(transcript_payload, indent=2), encoding="utf-8")

        # 6. Render with loudnorm + jump-cut de-click fades + review.html + timeline.fcpxml
        out = render_step_shorts(
            sample_mp4,
            steps=[
                {
                    "step_number": 1,
                    "category": "step",
                    "title": "Check the Reo Mesh",
                    "start": 0.0,
                    "end": 3.0,
                    "framing": "branded_letterbox",
                    "export_landscape": True,
                },
                {
                    "step_number": 1,
                    "category": "tip",
                    "title": "Trowel the Slab",
                    "segments": [[0.2, 1.4], [3.0, 5.6]],
                    "framing": "crop_center",
                    "speed": 1.0,
                },
            ],
            output_dir=tmp_dir / "shorts",
            transcript_json_path=transcript_path,
            style={
                "brand_name": brand.brand_name,
                "logo_path": brand.logo_path,
                "normalize_audio": True,
                "caption_fixes": brand.caption_fixes,
            },
            max_workers=2,
        )

        assert out["clips_rendered"] == 2 and out["clips_skipped_unchanged"] == 0, out
        review_html = Path(out["review_html_path"])
        assert review_html.exists() and "PRO TIP 1" in review_html.read_text(encoding="utf-8")
        fcpxml_path = Path(out["timeline_fcpxml_path"])
        assert fcpxml_path.exists()
        root = ET.parse(fcpxml_path).getroot()
        assert root.tag == "fcpxml" and len(root.findall(".//asset-clip")) == 3  # 1 seg + 2 segs
        assert len(root.findall(".//marker")) == 2
        print("OK render (loudnorm + de-click fades + review.html + timeline.fcpxml)")

        # 7. Verify preview_rendered_clip MCP ImageContent
        prev_items = preview_rendered_clip(out["clips"][0]["short_path"], timestamp_sec=1.0)
        assert len(prev_items) == 2 and prev_items[1].type == "image"
        print("OK preview_rendered_clip ImageContent")

        # 8. Verify incremental caching
        proj_path = Path(out["project_json_path"])
        out_cached = render_project(proj_path, incremental=True)
        assert out_cached["clips_rendered"] == 0 and out_cached["clips_skipped_unchanged"] == 2, out_cached
        print("OK incremental skip (0 rendered, 2 skipped)")

        # 9. Verify speech-isolator resolver + FFmpeg fallback + caching
        fake_iso = tmp_dir / "fake_isolator"
        (fake_iso / ".venv" / "Scripts").mkdir(parents=True)
        (fake_iso / "main.py").write_text("# mock", encoding="utf-8")
        (fake_iso / ".venv" / "Scripts" / "python.exe").write_text("", encoding="utf-8")
        resolved = resolve_speech_isolator(fake_iso)
        assert resolved is not None and resolved[0] == "venv", resolved

        cleaned = clean_speech_video(sample_mp4, output_dir=tmp_dir / "cleaned", strength=50, fallback_ffmpeg=True)
        assert Path(cleaned["cleaned_video_path"]).exists() and cleaned["cached"] is False
        cleaned_cached = clean_speech_video(sample_mp4, output_dir=tmp_dir / "cleaned", strength=50, fallback_ffmpeg=True)
        assert cleaned_cached["cached"] is True
        print("OK speech_clean (resolver + fallback + cache):", cleaned["backend"])


if __name__ == "__main__":
    main()
