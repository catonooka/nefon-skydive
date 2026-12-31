#!/usr/bin/env python3
"""Command-line interface for SeaWander (Dual-Mode macOS Desktop + Web Browser CUA runner)."""

from __future__ import annotations

import argparse
import json

from .agent_loop import AgentConfig, SeaWanderAgent
from .blender_agent import SeaWanderBlenderAgent
from .blender_session import SeaWanderBlenderSession
from .browser_session import SeaWanderBrowserSession
from .desktop_agent import SeaWanderDesktopAgent
from .desktop_session import SeaWanderDesktopSession
from .live_daemon import SeaWanderLiveDaemon


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="SeaWander: Dual-Mode macOS Desktop + Web Browser CUA runner for Nefon DeepSeek-V4.1-Flash"
    )
    ap.add_argument("--desktop", action="store_true", help="Run in native macOS Desktop CUA mode (instead of Playwright web mode)")
    ap.add_argument("--live", action="store_true", help="Run SeaWander LiveStream v1.0 (Binary WebSocket + 4-GPU Delta-ViT + Optical Flow + HUD + <10ms Barge-In)")
    ap.add_argument("--guide", action="store_true", help="Skydive App Guidance mode (highlight targets on HUD without clicking; implies --live)")
    ap.add_argument("--voice", action="store_true", help="Enable full-duplex voice steering & instant stop in --live mode")
    ap.add_argument("--no-hud", action="store_true", help="Disable the transparent 60 FPS macOS HUD overlay in --live mode")
    ap.add_argument("--fps", type=float, default=15.0, help="Local capture FPS for Optical Flow tracker in --live mode (default 15.0)")
    ap.add_argument("--blender", action="store_true", help="Run in SeaWander Blender 3D Image-to-3D + Rig + Animation mode")
    ap.add_argument("--ref-image", default="", help="Reference 2D anime/character image path (for --blender mode)")
    ap.add_argument("--work-dir", default="", help="Workspace/output directory (for --blender mode)")
    ap.add_argument("--rounds", type=int, default=3, help="Max visual self-critique rounds (for --blender mode)")
    ap.add_argument("--mp4-frames", type=int, default=72, help="Animation frame count for MP4 output (for --blender mode)")
    ap.add_argument("--no-mp4", action="store_true", help="Skip MP4 animation rendering (for --blender mode)")
    ap.add_argument("--app", default="", help="Optional macOS app name to open/focus in --desktop mode (e.g. 'Safari', 'Notes', 'Finder')")
    ap.add_argument("--url", default="", help="Starting URL (required for Web mode)")
    ap.add_argument("--goal", required=True, help="Natural-language task goal")
    ap.add_argument("--base-url", default="", help="Optional API base URL override (auto-reads from ~/.dsh by default)")
    ap.add_argument("--max-steps", type=int, default=14, help="Max agent steps")
    ap.add_argument("--artifacts", default="", help="Optional directory to save step screenshots")
    ap.add_argument("--headed", action="store_true", help="Show visible Playwright browser window in Web mode")
    ap.add_argument("--cdp-url", default="", help="Attach Playwright to an already-running Chrome CDP endpoint (e.g. http://127.0.0.1:9222)")
    ap.add_argument("--allow-destructive", action="store_true", help="Disable Safety Gate pause in --desktop mode")
    ap.add_argument("--s1-detail", default="low", choices=["low", "medium", "high", "auto"])
    ap.add_argument("--s2-detail", default="high", choices=["low", "medium", "high", "auto"])
    ap.add_argument("--no-two-brain", action="store_true")
    ap.add_argument("--no-validator", action="store_true")
    ap.add_argument("--json", action="store_true", help="Print full JSON result")
    args = ap.parse_args(argv)

    cfg = AgentConfig(
        base_url=args.base_url,
        max_steps=args.max_steps,
        use_two_brain=not args.no_two_brain,
        use_validator=not args.no_validator,
        s1_detail=args.s1_detail,
        s2_detail=args.s2_detail,
    )

    if args.blender:
        if not args.ref_image:
            ap.error("--ref-image is required in --blender mode")
        bsess = SeaWanderBlenderSession(work_dir=args.work_dir or "/tmp/seawander_blender")
        bres = SeaWanderBlenderAgent(bsess, base_url=args.base_url).run(
            reference_image=args.ref_image,
            goal=args.goal,
            max_rounds=args.rounds,
            render_mp4=not args.no_mp4,
            mp4_frames=args.mp4_frames,
            verbose=not args.json,
        )
        if args.json:
            print(json.dumps(bres.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(f"STATUS: {'OK' if bres.ok else 'FAIL'} | score={bres.final_score}/10 | rounds={bres.rounds_completed} | wall={bres.total_wall_s:.1f}s")
            print(f"BLEND : {bres.blend_path}")
            print(f"PLATE : {bres.final_plate_path}")
            print(f"STRIP : {bres.anim_strip_path}")
            print(f"MP4   : {bres.mp4_path}")
        return 0 if bres.ok else 1

    if args.live or args.guide:
        daemon = SeaWanderLiveDaemon(
            base_url=args.base_url,
            target_fps=args.fps,
            enable_hud=not args.no_hud,
            enable_barge_in=not args.guide,
            enable_voice=args.voice,
            detail=args.s1_detail,
        )
        lres = daemon.run(
            goal=args.goal,
            target_app=args.app or None,
            max_steps=args.max_steps,
            allow_destructive=args.allow_destructive,
            guidance_only=args.guide,
        )
        if args.json:
            print(json.dumps(lres.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(
                f"STATUS: {lres.status} | steps={lres.steps} | actions={lres.total_actions} "
                f"({lres.actions_per_min:.0f} act/min) | wall={lres.total_wall_s:.2f}s | "
                f"avg_step={lres.avg_step_ms:.0f}ms | kf={lres.keyframes} delta={lres.delta_frames} s2={lres.s2_escalations} | transport={lres.transport}"
            )
            if lres.overlays:
                print(f"OVERLAYS: {lres.overlays}")
            print(f"ANSWER:\n{lres.final_answer}")
        return 0 if lres.status == "done" else 1

    if args.desktop:
        dsess = SeaWanderDesktopSession(artifact_dir=args.artifacts or None)
        res = SeaWanderDesktopAgent(dsess, cfg).run(
            goal=args.goal,
            target_app=args.app or None,
            allow_destructive=args.allow_destructive,
        )
        if args.json:
            print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(
                f"STATUS: {res.status} ({res.steps} steps, {res.total_wall_s:.1f}s, "
                f"S1={res.s1_calls}, S2={res.s2_calls}, V={res.validator_calls})"
            )
            print(f"APP/WINDOW: {res.active_app} — {res.active_window}")
            print(f"ANSWER:\n{res.final_answer}")
        return 0 if res.status == "done" else 1

    if not args.url:
        ap.error("--url is required in Web mode (or pass --desktop for macOS Desktop control)")

    sess = SeaWanderBrowserSession(
        viewport=(1280, 800),
        headless=not args.headed,
        artifact_dir=args.artifacts or None,
        cdp_url=args.cdp_url or None,
    )
    try:
        res_w = SeaWanderAgent(sess, cfg).run(args.url, args.goal)
    finally:
        sess.close()

    if args.json:
        print(json.dumps(res_w.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(
            f"STATUS: {res_w.status} ({res_w.steps} steps, {res_w.total_wall_s:.1f}s, "
            f"S1={res_w.s1_calls}, S2={res_w.s2_calls}, V={res_w.validator_calls})"
        )
        print(f"FINAL URL: {res_w.url}")
        if res_w.downloads:
            print(f"DOWNLOADS: {res_w.downloads}")
        print(f"ANSWER:\n{res_w.final_answer}")
    return 0 if res_w.status == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
