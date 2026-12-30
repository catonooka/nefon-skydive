#!/usr/bin/env python3
"""Command-line interface for nefon-skydive (Dual-Mode Desktop + Web CUA runner)."""

from __future__ import annotations

import argparse
import json
import os

from .agent_loop import AgentConfig, SkydiveAgent
from .browser_session import SkydiveBrowserSession
from .desktop_agent import SkydiveDesktopAgent
from .desktop_session import SkydiveDesktopSession


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="nefon-skydive: OpenAI-Skydive macOS Desktop + Skyvern 2.0 Web CUA runner for Nefon DeepSeek-V4.1-Flash"
    )
    ap.add_argument("--desktop", action="store_true", help="Run in native macOS Desktop CUA mode (instead of Playwright web mode)")
    ap.add_argument("--app", default="", help="Optional macOS app name to open/focus in --desktop mode (e.g. 'Safari', 'Notes', 'Finder')")
    ap.add_argument("--url", default="", help="Starting URL (required for Web mode)")
    ap.add_argument("--goal", required=True, help="Natural-language task goal")
    ap.add_argument("--base-url", default=os.environ.get("NEFON_BASE_URL", "http://127.0.0.1:8080"), help="Nefon OpenAI API base URL")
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

    if args.desktop:
        dsess = SkydiveDesktopSession(artifact_dir=args.artifacts or None)
        res = SkydiveDesktopAgent(dsess, cfg).run(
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

    sess = SkydiveBrowserSession(
        viewport=(1280, 800),
        headless=not args.headed,
        artifact_dir=args.artifacts or None,
        cdp_url=args.cdp_url or None,
    )
    try:
        res_w = SkydiveAgent(sess, cfg).run(args.url, args.goal)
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
