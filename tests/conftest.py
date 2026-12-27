from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg/ffprobe not on PATH")


@pytest.fixture(scope="session")
def synthetic_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """6s 1280x720 30fps test pattern with a 440Hz tone (keyframe every 1s)."""
    if not HAS_FFMPEG:
        pytest.skip("FFmpeg/ffprobe not on PATH")
    out = tmp_path_factory.mktemp("media") / "sample_grill_demo.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
            "-c:v", "libx264", "-g", "30", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(out),
        ],
        check=True,
    )
    return out


def write_transcript(path: Path) -> Path:
    words = [{"word": f"word{i}.", "start": 0.2 + i * 0.5, "end": 0.6 + i * 0.5} for i in range(10)]
    path.write_text(
        json.dumps({"segments": [{"id": 0, "start": 0.2, "end": 5.2, "text": " ".join(w["word"] for w in words), "words": words}]}),
        encoding="utf-8",
    )
    return path
