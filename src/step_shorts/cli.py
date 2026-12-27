"""Simple CLI wrapper for testing step-shorts-mcp tools directly from the terminal."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .brand import load_brand_profile
from .media import detect_dead_air, detect_scene_cuts, download_video, extract_keyframes, inspect_video, list_videos
from .render import DEFAULT_DURATION_LIMITS, render_condensed, render_project, render_step_shorts
from .review_server import run_review_server
from .speech_clean import clean_speech_video
from .transcribe import transcribe_video


def main() -> None:
    parser = argparse.ArgumentParser(prog="step-shorts-cli", description="CLI for step-shorts-mcp")
    sub = parser.add_subparsers(dest="command", required=True)

    p_dl = sub.add_parser("download", help="Download a YouTube video as MP4")
    p_dl.add_argument("url")
    p_dl.add_argument("--out", default=None)
    p_dl.add_argument("--max-height", type=int, default=1080)

    p_in = sub.add_parser("inspect", help="Inspect a video file")
    p_in.add_argument("video")

    p_ls = sub.add_parser("list-videos", help="List videos in a folder (newest first)")
    p_ls.add_argument("--dir", default=None)
    p_ls.add_argument("--brand-json", default=None)
    p_ls.add_argument("--limit", type=int, default=20)

    p_tr = sub.add_parser("transcribe", help="Transcribe a video with faster-whisper")
    p_tr.add_argument("video")
    p_tr.add_argument("--model", default="auto", help="auto = large-v3-turbo on GPU, small on CPU")
    p_tr.add_argument("--prompt", default=None, help="Domain glossary initial_prompt")
    p_tr.add_argument("--beam-size", type=int, default=1)
    p_tr.add_argument("--out", default=None)
    p_tr.add_argument("--force", action="store_true")

    p_kf = sub.add_parser("keyframes", help="Generate a timestamped keyframe contact sheet PNG")
    p_kf.add_argument("video")
    p_kf.add_argument("--start", type=float, default=0.0)
    p_kf.add_argument("--end", type=float, default=None)
    p_kf.add_argument("--frames", type=int, default=16)
    p_kf.add_argument("--out", default=None)

    p_da = sub.add_parser("dead-air", help="Detect silent spans")
    p_da.add_argument("video")
    p_da.add_argument("--noise-db", type=float, default=-32.0)
    p_da.add_argument("--min-sec", type=float, default=1.5)

    p_sc = sub.add_parser("scene-cuts", help="Detect visual camera/scene cuts")
    p_sc.add_argument("video")
    p_sc.add_argument("--threshold", type=float, default=0.35)

    p_cs = sub.add_parser("clean-speech", help="Isolate speech using speech-isolator (or FFmpeg fallback)")
    p_cs.add_argument("video")
    p_cs.add_argument("--out", default=None)
    p_cs.add_argument("--strength", type=int, default=None)
    p_cs.add_argument("--engine", default="auto")
    p_cs.add_argument("--isolator-path", default=None)
    p_cs.add_argument("--brand-json", default=None)
    p_cs.add_argument("--overwrite", action="store_true")

    p_rn = sub.add_parser("render", help="Render step shorts from a JSON plan file")
    p_rn.add_argument("video")
    p_rn.add_argument("plan_json", help="Path to JSON file containing a list of step objects")
    p_rn.add_argument("--transcript", default=None)
    p_rn.add_argument("--out", default=None)
    p_rn.add_argument("--brand-json", default=None, help="Path to brand.json profile")
    p_rn.add_argument("--brand", default=None)
    p_rn.add_argument("--fixes", default=None, help="Path to JSON dict of caption_fixes")
    p_rn.add_argument("--encoder", choices=["cpu", "nvenc", "auto"], default="cpu", help="auto = nvenc when it works here")
    p_rn.add_argument("--workers", type=int, default=None, help="Clips rendered at once (default: chosen for this machine)")
    p_rn.add_argument("--no-incremental", action="store_true")
    p_rn.add_argument("--aspect", choices=["9:16", "4:5", "1:1", "16:9"], default=None, help="Default: brand.json aspect")

    p_rp = sub.add_parser("render-project", help="Incrementally re-render an editable project.json")
    p_rp.add_argument("project_json")
    p_rp.add_argument("--encoder", choices=["cpu", "nvenc", "auto"], default=None)
    p_rp.add_argument("--workers", type=int, default=None)
    p_rp.add_argument("--no-incremental", action="store_true")

    p_st = sub.add_parser("studio", help="Open Step Shorts Studio (starts it in the background if needed)")
    p_st.add_argument("--port", type=int, default=None, help="Port (default 8765, or the last one used)")
    p_st.add_argument("--no-open", action="store_true", help="Start it, print the URL, don't open a browser")
    p_st.add_argument("--foreground", action="store_true", help="Serve in this terminal instead of the background")

    sub.add_parser("shortcut", help="Create desktop / Start-menu shortcuts that open the Studio")

    p_rv = sub.add_parser("review", help="Open a project.json in Step Shorts Studio")
    p_rv.add_argument("project_json")
    p_rv.add_argument("--host", default="127.0.0.1")
    p_rv.add_argument("--port", type=int, default=None)
    p_rv.add_argument("--no-open", action="store_true", help="Do not auto-open the browser")
    p_rv.add_argument("--standalone", action="store_true", help="Serve only this project in the foreground (old single-project server)")
    p_rv.add_argument(
        "--token",
        default=None,
        help="Session token (default: $STEP_SHORTS_STUDIO_TOKEN or a random one; printed in the URL)",
    )

    p_rs = sub.add_parser("review-stop", help="Stop Step Shorts Studio")
    p_rs.add_argument("project_json", nargs="?", default=None, help="(ignored; kept for compatibility)")

    p_cd = sub.add_parser("condensed", help="Join a project's rendered clips into one video with chapters")
    p_cd.add_argument("project_json")
    p_cd.add_argument("--approved-only", action="store_true")
    p_cd.add_argument("--no-tips", action="store_true")
    p_cd.add_argument("--order", choices=["project", "source"], default="project")
    p_cd.add_argument("--name", default=None, help="Output file name (default condensed.mp4)")

    p_doc = sub.add_parser("doctor", help="Check FFmpeg, GPU transcription, brand.json and fonts")
    p_doc.add_argument("--brand-json", default=None)

    p_ib = sub.add_parser("init-brand", help="Write a starter brand.json to edit (no clone needed)")
    p_ib.add_argument("--path", default=None, help="Where to write it (default: $STEP_SHORTS_BRAND or the per-user config folder)")
    p_ib.add_argument("--force", action="store_true", help="Overwrite an existing file")

    sub.add_parser("rotate-token", help="Replace the Studio sign-in token (stops the Studio; browsers sign in again)")

    args = parser.parse_args()

    if args.command == "download":
        res = download_video(args.url, output_dir=args.out, max_height=args.max_height)
    elif args.command == "inspect":
        res = inspect_video(args.video)
    elif args.command == "list-videos":
        brand = load_brand_profile(args.brand_json)
        res = list_videos(directory=args.dir or brand.videos_dir, limit=args.limit)
    elif args.command == "transcribe":
        res = transcribe_video(
            args.video,
            output_dir=args.out,
            model_size=args.model,
            initial_prompt=args.prompt,
            beam_size=args.beam_size,
            force=args.force,
        )
    elif args.command == "keyframes":
        res = extract_keyframes(
            args.video,
            output_dir=args.out,
            start_sec=args.start,
            end_sec=args.end,
            max_frames=args.frames,
        )
    elif args.command == "dead-air":
        res = detect_dead_air(args.video, noise_db=args.noise_db, min_silence_sec=args.min_sec)
    elif args.command == "scene-cuts":
        res = {"video": args.video, "scene_cuts": detect_scene_cuts(args.video, threshold=args.threshold)}
    elif args.command == "clean-speech":
        brand = load_brand_profile(args.brand_json)
        res = clean_speech_video(
            args.video,
            output_dir=args.out,
            strength=args.strength if args.strength is not None else brand.speech_isolator_strength,
            engine=args.engine,
            speech_isolator_path=args.isolator_path or brand.speech_isolator_path,
            overwrite=args.overwrite,
        )
    elif args.command == "render":
        steps = json.loads(Path(args.plan_json).read_text(encoding="utf-8"))
        brand = load_brand_profile(args.brand_json)
        fixes = dict(brand.caption_fixes)
        if args.fixes:
            fixes.update(json.loads(Path(args.fixes).read_text(encoding="utf-8")))
        res = render_step_shorts(
            args.video,
            steps=steps,
            output_dir=args.out,
            transcript_json_path=args.transcript,
            style={
                "brand_name": args.brand if args.brand is not None else brand.brand_name,
                "logo_path": brand.logo_path,
                "bg_color": brand.bg_color,
                "accent_color": brand.accent_color,
                "caption_fixes": fixes,
                "aspect": args.aspect or brand.aspect,
                "end_card_text": brand.end_card_text,
                "show_step_total": brand.show_step_total,
                "tighten_pauses_sec": brand.tighten_pauses_sec,
                "default_hashtags": brand.default_hashtags,
                "duration_limits": brand.duration_limits if brand.duration_limits is not None else dict(DEFAULT_DURATION_LIMITS),
                "target_platforms": brand.target_platforms,
                "custom_max_sec": brand.custom_max_sec,
            },
            encoder=args.encoder,
            max_workers=args.workers,
            incremental=not args.no_incremental,
        )
    elif args.command == "render-project":
        res = render_project(
            args.project_json,
            incremental=not args.no_incremental,
            encoder=args.encoder,
            max_workers=args.workers,
        )
    elif args.command == "studio":
        from .hub import DEFAULT_PORT, open_studio, run_studio

        if args.foreground:
            run_studio(args.port or DEFAULT_PORT)
            return
        res = open_studio(port=args.port, open_browser=not args.no_open)
        print(res["url"])
        return
    elif args.command == "shortcut":
        from .hub import create_shortcuts

        made = create_shortcuts()
        print("\n".join(made) if made else "No shortcut created (desktop folder not found).")
        return
    elif args.command == "review":
        if args.standalone:
            run_review_server(
                args.project_json,
                host=args.host,
                port=args.port or 8765,
                open_browser=not args.no_open,
                token=args.token or os.environ.get("STEP_SHORTS_STUDIO_TOKEN") or None,
            )
            return
        from .hub import open_studio

        res = open_studio(args.project_json, port=args.port, open_browser=not args.no_open)
        print(res["url"])
        return
    elif args.command == "condensed":
        res = render_condensed(
            args.project_json,
            only_approved=args.approved_only,
            include_tips=not args.no_tips,
            order=args.order,
            output_name=args.name,
        )
    elif args.command == "doctor":
        from .server import check_setup

        print(json.dumps(json.loads(check_setup(args.brand_json)), indent=2))
        return
    elif args.command == "init-brand":
        from .brand import init_brand

        try:
            dest = init_brand(args.path, force=args.force)
        except FileExistsError as exc:
            raise SystemExit(str(exc)) from None
        print(f"Wrote {dest}\nEdit it with your business name, colors, logo and glossary.")
        return
    elif args.command == "rotate-token":
        from .hub import stop_studio
        from .settings import rotate_studio_token

        was_running = stop_studio()  # a running Studio keeps the old token in memory
        rotate_studio_token()
        print("Studio token replaced." + (" The Studio was stopped." if was_running else "")
              + " Open it again with `step-shorts-cli studio` to sign in.")
        return
    elif args.command == "review-stop":
        from .hub import stop_studio

        print("Studio stopped." if stop_studio() else "Studio wasn't running.")
        return
    else:
        raise ValueError(f"Unknown command: {args.command}")

    print(json.dumps(res, indent=2))


def studio_main() -> None:
    """`step-shorts-studio`: open the Studio (used by shortcuts; no console window on Windows)."""
    from .hub import open_studio

    try:
        open_studio()
    except Exception as exc:
        # A GUI script has no console, so without this a failed start would be completely silent.
        from .settings import config_dir

        try:
            (config_dir() / "studio_launch_error.log").write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
        except OSError:
            pass
        raise


if __name__ == "__main__":
    main()

