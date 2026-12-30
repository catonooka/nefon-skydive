#!/usr/bin/env python3
"""Diagnostic CLI (`nefon-skydive-doctor`) verifying macOS permissions, Retina scaling, Playwright, and live Nefon API."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

from .agent_loop import load_nefon_api_key, normalize_base_url
from .desktop_session import create_default_backend


def _http_get_json(url: str, api_key: str = "", timeout_s: int = 8) -> tuple[bool, Any]:
    headers = {"User-Agent": "nefon-skydive-doctor/0.2"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return True, json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return False, str(e)


def run_doctor(base_url: str, check_capture: bool = False) -> dict[str, Any]:
    base = normalize_base_url(base_url)
    api_key = load_nefon_api_key()
    report: dict[str, Any] = {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": sys.version.split()[0],
        "nefon_base_url": base,
        "api_key_configured": bool(api_key),
        "dsh_path": shutil.which("dsh") or "",
        "desktop": {},
        "playwright": {},
        "nefon_server": {},
    }

    # 1. Desktop backend & macOS permissions
    backend = create_default_backend()
    perm = backend.check_permissions()
    desktop_info: dict[str, Any] = {"backend": backend.name, "permissions": perm}
    if platform.system() == "Darwin":
        try:
            lw, lh = backend.get_logical_screen_size()
            desktop_info["logical_screen"] = [lw, lh]
            apps = backend.list_running_apps()
            desktop_info["running_gui_apps_count"] = len(apps)
            if check_capture and perm.get("screen_recording"):
                img, _, scale = backend.capture_screen()
                desktop_info["capture_test"] = {
                    "ok": True,
                    "physical_size": list(img.size),
                    "retina_scale": round(scale, 2),
                }
        except Exception as e:
            desktop_info["error"] = str(e)
    report["desktop"] = desktop_info

    # 2. Playwright availability
    try:
        import playwright  # type: ignore

        pw_ver = getattr(playwright, "__version__", "installed")
        report["playwright"] = {"installed": True, "version": pw_ver}
    except Exception as e:
        report["playwright"] = {"installed": False, "error": str(e)}

    # 3. Live Nefon server connectivity
    ok_h, health = _http_get_json(f"{base}/health", api_key=api_key)
    ok_m, models = _http_get_json(f"{base}/v1/models", api_key=api_key)
    srv: dict[str, Any] = {"health_ok": ok_h}
    if ok_h and isinstance(health, dict):
        srv["status"] = health.get("status")
        srv["engine"] = health.get("engine")
        srv["model"] = health.get("model")
        srv["vision_enabled"] = health.get("vision_enabled")
        srv["features"] = health.get("features", [])
    else:
        srv["health_error"] = health
    if ok_m and isinstance(models, dict):
        srv["models"] = [m.get("id") for m in models.get("data", []) if isinstance(m, dict)]
    else:
        srv["models_error"] = models
    report["nefon_server"] = srv
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Diagnose nefon-skydive setup (macOS permissions, Playwright, Nefon API)")
    ap.add_argument("--base-url", default=os.environ.get("NEFON_BASE_URL", "http://127.0.0.1:8080"))
    ap.add_argument("--capture-test", action="store_true", help="Attempt a live macOS screencapture test")
    ap.add_argument("--json", action="store_true", help="Output raw JSON")
    args = ap.parse_args(argv)

    rep = run_doctor(args.base_url, check_capture=args.capture_test)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0 if rep["nefon_server"].get("health_ok") else 1

    print(f"=== nefon-skydive doctor ({rep['os']}, Python {rep['python']}) ===")
    print(f"  dsh CLI          : {rep['dsh_path'] or 'NOT FOUND (install: npm i -g @deepseek-ai/dsh)'}")
    print(f"  NEFON_BASE_URL   : {rep['nefon_base_url']}")
    print(f"  NEFON_API_KEY    : {'configured' if rep['api_key_configured'] else 'NOT SET (ok only if local keyless)'}")

    srv = rep["nefon_server"]
    if srv.get("health_ok"):
        feats = srv.get("features") or []
        p4v = "parallel_4gpu_vision" in feats
        print(f"  Nefon /health    : OK (engine={srv.get('engine')}, model={srv.get('model')}, vision={srv.get('vision_enabled')}, 4gpu_vision={p4v})")
    else:
        print(f"  Nefon /health    : FAIL ({srv.get('health_error')})")

    if srv.get("models"):
        print(f"  Nefon /v1/models : {', '.join(srv['models'][:6])}")
    elif srv.get("models_error"):
        print(f"  Nefon /v1/models : FAIL ({srv.get('models_error')})")

    pw = rep["playwright"]
    print(f"  Playwright       : {'OK (' + str(pw.get('version')) + ')' if pw.get('installed') else 'MISSING (' + str(pw.get('error')) + ')'}")

    desk = rep["desktop"]
    perm = desk.get("permissions") or {}
    print(f"  Desktop backend  : {desk.get('backend')}")
    if platform.system() == "Darwin":
        print(f"  Accessibility    : {'GRANTED' if perm.get('accessibility') else 'MISSING — enable Terminal/dsh in System Settings -> Privacy & Security -> Accessibility'}")
        print(f"  Screen Recording : {'GRANTED' if perm.get('screen_recording') else 'MISSING — enable Terminal/dsh in System Settings -> Privacy & Security -> Screen & System Audio Recording'}")
        if desk.get("logical_screen"):
            print(f"  Logical Screen   : {desk['logical_screen'][0]}x{desk['logical_screen'][1]} ({desk.get('running_gui_apps_count', 0)} GUI apps visible)")
        if desk.get("capture_test"):
            ct = desk["capture_test"]
            print(f"  Capture Test     : OK (physical={ct['physical_size']}, retina={ct['retina_scale']}x)")
    for w in perm.get("warnings") or []:
        print(f"  [!] {w}")

    return 0 if srv.get("health_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
