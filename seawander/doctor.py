#!/usr/bin/env python3
"""Diagnostic CLI (`seawander-doctor`) verifying ~/.dsh Nefon provider/key, toggle state, macOS permissions, Playwright, and live API."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import urllib.request
from typing import Any

from .blender_forge import forge_status
from .blender_session import SeaWanderBlenderSession
from .desktop_session import create_default_backend
from .dsh_config import resolve_connection
from .dsh_setup import get_seawander_profile_status
from .ws_client import SeaWanderStreamClient, derive_ws_url


def _http_get_json(url: str, api_key: str = "", timeout_s: int = 8) -> tuple[bool, Any]:
    headers = {"User-Agent": "seawander-doctor/0.5"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return True, json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return False, str(e)


def run_doctor(base_url: str = "", check_capture: bool = False) -> dict[str, Any]:
    conn = resolve_connection(base_url_override=base_url)
    base = conn.base_url
    api_key = conn.api_key
    profiles = get_seawander_profile_status()

    report: dict[str, Any] = {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": sys.version.split()[0],
        "provider_id": conn.provider_id,
        "endpoint": base,
        "endpoint_source": conn.url_source,
        "api_key_configured": bool(api_key),
        "api_key_source": conn.key_source,
        "api_key_ref": conn.api_key_env,
        "models_s1_s2": [conn.s1_model, conn.s2_model],
        "dsh_path": shutil.which("dsh") or "",
        "dsh_profiles": profiles,
        "desktop": {},
        "playwright": {},
        "blender": SeaWanderBlenderSession().check_status(),
        "blender_forge": forge_status(),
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

    # 3. Live Nefon server connectivity (using the SINGLE resolved endpoint & key!)
    ok_h, health = _http_get_json(f"{base}/health", api_key=api_key)
    ok_m, models = _http_get_json(f"{base}/v1/models", api_key=api_key)
    srv: dict[str, Any] = {"health_ok": ok_h, "auth_ok": ok_m}
    if ok_h and isinstance(health, dict):
        srv["status"] = health.get("status")
        srv["engine"] = health.get("engine")
        srv["model"] = health.get("model")
        srv["vision_enabled"] = health.get("vision_enabled")
        srv["vision_resident"] = health.get("vision_resident")
        srv["vision_delta_kv"] = health.get("vision_delta_kv")
        srv["seawander_ws_port"] = health.get("seawander_ws_port")
        srv["sw_frames_total"] = health.get("sw_frames_total")
        srv["sw_delta_frames"] = health.get("sw_delta_frames")
        srv["features"] = health.get("features", [])
    else:
        srv["health_error"] = health
    if ok_m and isinstance(models, dict):
        srv["models"] = [m.get("id") for m in models.get("data", []) if isinstance(m, dict)]
    else:
        srv["models_error"] = models

    # 3b. Live Binary WebSocket ping (/v1/seawander/stream)
    ws_info: dict[str, Any] = {"url": derive_ws_url(base), "ok": False}
    try:
        wsc = SeaWanderStreamClient(base, api_key, timeout_s=5.0)
        if wsc.connect():
            ws_info["ok"] = True
            ws_info["ping_ms"] = round(wsc.ping(), 2)
        else:
            ws_info["error"] = "ws_upgrade_failed"
        wsc.close()
    except Exception as e:
        ws_info["error"] = str(e)
    srv["livestream_ws"] = ws_info
    report["nefon_server"] = srv
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Diagnose SeaWander setup (Nefon provider/key, toggle state, macOS permissions, Playwright, live API)")
    ap.add_argument("--base-url", default="", help="Optional base URL override (auto-reads from ~/.dsh by default)")
    ap.add_argument("--capture-test", action="store_true", help="Attempt a live macOS screencapture test")
    ap.add_argument("--json", action="store_true", help="Output raw JSON")
    args = ap.parse_args(argv)

    rep = run_doctor(args.base_url, check_capture=args.capture_test)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0 if rep["nefon_server"].get("health_ok") and rep["nefon_server"].get("auth_ok") else 1

    print(f"=== seawander doctor ({rep['os']}, Python {rep['python']}) ===")
    print(f"  dsh CLI          : {rep['dsh_path'] or 'NOT FOUND (install: npm install -g --prefix ~/.local @deepseek-ai/dsh@latest)'}")
    print(f"  Nefon Provider   : {rep['provider_id']}  ->  {rep['endpoint']}  [{rep['endpoint_source']}]")
    print(f"  Nefon API Key    : {'configured' if rep['api_key_configured'] else 'NOT SET'}  [{rep['api_key_source']}, ref={rep['api_key_ref']}]")
    print(f"  SeaWander Model  : {rep['models_s1_s2'][0]} (S1: no-think+low | S2: think+high)")

    for pname, info in (rep.get("dsh_profiles") or {}).items():
        st = "ON" if info["enabled"] is True else ("OFF" if info["enabled"] is False else "NOT ATTACHED")
        print(f"  dsh `{pname}`       : provider={info.get('provider')} ({info.get('model_count', 0)} models) | seawander={st} ({info['mode']})")

    srv = rep["nefon_server"]
    if srv.get("health_ok"):
        feats = srv.get("features") or []
        p4v = "parallel_4gpu_vision" in feats
        print(
            f"  Nefon /health    : OK (engine={srv.get('engine')}, model={srv.get('model')}, "
            f"vision={srv.get('vision_enabled')}, resident={srv.get('vision_resident')}, "
            f"delta_kv={srv.get('vision_delta_kv')}, 4gpu_vision={p4v})"
        )
    else:
        print(f"  Nefon /health    : FAIL ({srv.get('health_error')})")

    ws = srv.get("livestream_ws") or {}
    if ws.get("ok"):
        print(f"  LiveStream WS    : OK ({ws.get('url')} | ping={ws.get('ping_ms')} ms)")
    else:
        print(f"  LiveStream WS    : FALLBACK HTTP ({ws.get('url')} | {ws.get('error')})")

    if srv.get("models"):
        print(f"  Nefon /v1/models : OK ({', '.join(srv['models'][:6])})")
    elif srv.get("models_error"):
        print(f"  Nefon /v1/models : FAIL ({srv.get('models_error')})")

    pw = rep["playwright"]
    print(f"  Playwright       : {'OK (' + str(pw.get('version')) + ')' if pw.get('installed') else 'MISSING (' + str(pw.get('error')) + ')'}")
    bl = rep.get("blender") or {}
    bl_lbl = f"OK ({bl.get('blender_version')}, {bl.get('cpu_threads')} CPU threads, bridge={'LIVE' if bl.get('live_gui_bridge_connected') else 'headless'})" if bl.get("blender_bin") else "NOT FOUND (install Blender 4.2+ for 3D tools)"
    print(f"  Blender 3D       : {bl_lbl}")
    bf = rep.get("blender_forge") or {}
    bf_lbl = f"hy3d21={bf.get('hunyuan3d_21_ready')} hy3d2mv={bf.get('hunyuan3d_2mv_ready')} mia_v2={bf.get('mia_v2_ready')} skills={len(bf.get('skills') or [])}"
    print(f"  Neural 3D Forge  : {bf_lbl}")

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

    return 0 if srv.get("health_ok") and srv.get("auth_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
