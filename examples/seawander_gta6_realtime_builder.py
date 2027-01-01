#!/usr/bin/env python3
"""Real-Time DeepSeek-V4.1-Flash 552B + SeaWander v1.2 Closed-Loop Three.js GTA 6 Builder & Live Screen Playtester.

100% Server-Centric (4x RTX 3090 Local LAN http://192.168.1.105:8080 + Binary WS :8081):
  1. Sends detailed English prompt (DEEPSEEK_PROMPT.md) to DeepSeek-V4.1-Flash 552B (SSE stream).
  2. Writes generated index.html + game.js into project dir served live on http://127.0.0.1:8766.
  3. Continuously playtests live in Chromium WebGL while streaming frames into SVB-24 ([0x06]):
       - Check 1: Zero JS/WebGL errors, rich non-black 3D city render (buildings, roads, traffic, HUD)
       - Check 2: Real-time on-foot WASD walking
       - Check 3: Real-time carjacking (F) -> mode='car', wantedLevel>=1, policeCount>=1
       - Check 4: Real-time driving stolen car (W/A/D/Space) with Police Cruiser(s) pursuing
       - Check 5: DeepSeek-V4.1-Flash Vision audit on 2x2 live gameplay contact sheet
  4. If ANY error or gameplay/visual defect occurs, sends live screenshot + errors + metrics back
     to DeepSeek-V4.1-Flash to patch in real time and re-verifies automatically (up to --max-rounds)!
  5. Records a 24 FPS H.264 MP4 gameplay video + 2x2 live verification plate!
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import re
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from seawander.dsh_config import resolve_connection
from seawander.ws_client import SeaWanderStreamClient


def call_nefon_sse(
    base_url: str,
    api_key: str,
    messages: list[dict[str, Any]],
    *,
    model: str = "deepseek-v4.1-flash",
    reasoning_effort: str = "high",
    max_tokens: int = 16000,
    temperature: float = 0.15,
    timeout_s: float = 360.0,
) -> tuple[str, dict[str, Any]]:
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
        "thinking": {"type": "enabled"},
        "reasoning_effort": reasoning_effort,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "User-Agent": "seawander-gta6-builder/1.2",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        f"{base_url}/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
    )
    t0 = time.perf_counter()
    parts: list[str] = []
    usage: dict[str, Any] = {}
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            s = line[5:].strip()
            if not s or s == "[DONE]":
                continue
            try:
                ev = json.loads(s)
            except Exception:
                continue
            if isinstance(ev.get("usage"), dict) and ev["usage"]:
                usage = ev["usage"]
            choices = ev.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                c = delta.get("content")
                if isinstance(c, str) and c:
                    parts.append(c)
    return "".join(parts), {
        "llm_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
    }


def extract_html_and_js(text: str) -> tuple[str, str]:
    html_m = re.search(r"```html\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    js_m = re.search(r"```(?:javascript|js)\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    html = html_m.group(1).strip() if html_m else ""
    js = js_m.group(1).strip() if js_m else ""
    if not js and html:
        # Handle case where model put module script inline in index.html
        return html, ""
    return html, js


def extract_json_obj(text: str) -> dict[str, Any]:
    s = text.strip()
    m = re.search(r"```(?:json)?\s*\n(.*?)```", s, flags=re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    i = s.find("{")
    if i >= 0:
        depth, in_s, esc = 0, False, False
        for j in range(i, len(s)):
            c = s[j]
            if in_s:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_s = False
            else:
                if c == '"':
                    in_s = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(s[i : j + 1])
                        except Exception:
                            break
    return {}


def img_to_b64_part(im: Image.Image, detail: str = "high") -> dict[str, Any]:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": detail}}


def compose_2x2_strip(shots: list[tuple[str, Image.Image]], title: str) -> Image.Image:
    tw, th = 640, 360
    pad, hdr = 10, 34
    canvas = Image.new("RGB", (2 * tw + 3 * pad, 2 * th + 3 * pad + hdr), (16, 18, 28))
    d = ImageDraw.Draw(canvas)
    d.text((pad, 9), title, fill=(240, 248, 255))
    coords = [(0, 0), (1, 0), (0, 1), (1, 1)]
    for idx, (label, im) in enumerate(shots[:4]):
        gx, gy = coords[idx]
        x0 = pad + gx * (tw + pad)
        y0 = hdr + pad + gy * (th + pad)
        im_r = im.resize((tw, th), Image.Resampling.LANCZOS)
        canvas.paste(im_r, (x0, y0))
        d.rectangle([x0, y0, x0 + 340, y0 + 24], fill=(12, 16, 26))
        d.text((x0 + 8, y0 + 5), label, fill=(90, 235, 255))
    return canvas


def run_realtime_playtest(
    url: str,
    conn: Any,
    *,
    round_idx: int,
    mp4_path: Path,
    strip_path: Path,
) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    sid = f"gta6_live_r{round_idx}_{uuid.uuid4().hex[:6]}"
    ws = SeaWanderStreamClient(conn.base_url, conn.api_key, timeout_s=20.0)
    ws_ok = ws.connect()

    console_errors: list[str] = []
    page_errors: list[str] = []
    video_frames: list[bytes] = []
    key_shots: list[tuple[str, Image.Image]] = []
    svb_frames = 0
    W, H = 960, 540

    def snap(page: Any, label: str = "", repeat: int = 2, send_svb: bool = True) -> Image.Image:
        nonlocal svb_frames
        jpg = page.screenshot(type="jpeg", quality=80)
        im = Image.open(io.BytesIO(jpg)).convert("RGB")
        raw = im.tobytes()
        for _ in range(repeat):
            video_frames.append(raw)
        if send_svb and ws_ok:
            try:
                ws.ingest_frame({"session_id": sid, "seq": svb_frames, "detail": "low", "dt_ms": 120.0}, jpg)
                svb_frames += 1
            except Exception:
                pass
        if label:
            key_shots.append((label, im.copy()))
        return im

    def get_state(page: Any) -> dict[str, Any]:
        try:
            st = page.evaluate("() => window.__GTA6_STATE__ || null")
            return st if isinstance(st, dict) else {}
        except Exception:
            return {}

    metrics: dict[str, Any] = {
        "round": round_idx,
        "ws_svb_connected": ws_ok,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "render_non_blank": False,
        "rgb_std": 0.0,
        "foot_moved_dist": 0.0,
        "carjacked": False,
        "wanted_triggered": False,
        "police_spawned": False,
        "max_speed_kmh": 0.0,
        "car_driven_dist": 0.0,
        "svb_ingests": 0,
        "initial_state": {},
        "post_hijack_state": {},
        "final_state": {},
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--enable-webgl",
                "--ignore-gpu-blocklist",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        )
        ctx = browser.new_context(viewport={"width": W, "height": H})
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        page.goto(url, wait_until="networkidle", timeout=20000)
        page.wait_for_timeout(1200)
        # Click canvas to ensure keyboard focus
        page.mouse.click(W // 2, H // 2)
        page.wait_for_timeout(400)

        # ---- CHECK 1: Initial Visual Render & Telemetry ----
        im0 = snap(page, "1. SPAWN: VICE CITY & TRAFFIC", repeat=12)
        arr0 = np.asarray(im0, dtype=np.float32)
        rgb_std = float(np.std(arr0))
        metrics["rgb_std"] = round(rgb_std, 2)
        metrics["render_non_blank"] = rgb_std > 14.0
        st0 = get_state(page)
        metrics["initial_state"] = st0
        print(f"  [Check 1 Spawn] rgb_std={rgb_std:.1f} errs={len(console_errors)+len(page_errors)} state={st0}", flush=True)

        if len(page_errors) == 0 and metrics["render_non_blank"]:
            p0 = st0.get("playerPos") or {"x": 0, "z": 0}

            # ---- CHECK 2: On-Foot Real-Time Walking (WASD) ----
            page.keyboard.down("KeyW")
            for _ in range(10):
                page.wait_for_timeout(120)
                snap(page, repeat=2)
            page.keyboard.up("KeyW")
            st1 = get_state(page)
            p1 = st1.get("playerPos") or {"x": 0, "z": 0}
            foot_dist = math.hypot(float(p1.get("x", 0)) - float(p0.get("x", 0)), float(p1.get("z", 0)) - float(p0.get("z", 0)))
            metrics["foot_moved_dist"] = round(foot_dist, 2)
            print(f"  [Check 2 Walk] foot_moved={foot_dist:.2f}m nearestCar={st1.get('nearestCarDist')} canHijack={st1.get('canHijack')}", flush=True)

            # ---- CHECK 3: Intercept Passing Traffic Car & Carjack (F)! ----
            # Walk toward the nearest road/intersection & wait for a passing car (up to ~8s)
            hijacked = False
            shot_approach_taken = False
            for t_i in range(45):
                st_now = get_state(page)
                if st_now.get("mode") == "car" or int(st_now.get("hijackCount", 0)) >= 1:
                    hijacked = True
                    break
                # Move smoothly toward intersection (0, 0) where traffic streams continuously
                pp = st_now.get("playerPos") or {"x": 0, "z": 0}
                px, pz = float(pp.get("x", 0)), float(pp.get("z", 0))
                nd = float(st_now.get("nearestCarDist", 99.0))
                if nd <= 14.0 and not shot_approach_taken:
                    snap(page, f"2. APPROACH CAR (dist={nd:.1f}m)", repeat=8)
                    shot_approach_taken = True
                if st_now.get("canHijack") or nd <= 10.0:
                    page.keyboard.press("KeyF")
                    page.wait_for_timeout(140)
                    snap(page, repeat=3)
                    st_chk = get_state(page)
                    if st_chk.get("mode") == "car" or int(st_chk.get("hijackCount", 0)) >= 1:
                        hijacked = True
                        break
                    # Also try KeyE fallback
                    page.keyboard.press("KeyE")
                    page.wait_for_timeout(140)
                else:
                    # Walk gently toward road lane (x~3.8, z~3.8) so passing cars come right beside player
                    key = "KeyA" if px > 4.5 else ("KeyD" if px < -4.5 else ("KeyW" if pz > 4.5 else "KeyS"))
                    page.keyboard.down(key)
                    page.wait_for_timeout(140)
                    page.keyboard.up(key)
                    if t_i % 2 == 0:
                        snap(page, repeat=2)

            st_hij = get_state(page)
            metrics["post_hijack_state"] = st_hij
            metrics["carjacked"] = hijacked or (st_hij.get("mode") == "car")
            metrics["wanted_triggered"] = int(st_hij.get("wantedLevel", 0)) >= 1
            metrics["police_spawned"] = int(st_hij.get("policeCount", 0)) >= 1
            if not shot_approach_taken:
                snap(page, "2. APPROACHING TRAFFIC CAR", repeat=6)
            snap(page, f"3. CARJACKED! WANTED={st_hij.get('wantedLevel',0)}★ POLICE={st_hij.get('policeCount',0)}", repeat=12)
            print(
                f"  [Check 3 Hijack] carjacked={metrics['carjacked']} wanted={st_hij.get('wantedLevel')} police={st_hij.get('policeCount')}",
                flush=True,
            )

            # ---- CHECK 4: Drive Stolen Car Around City While Police Chase! ----
            p_drive_start = st_hij.get("playerPos") or {"x": 0, "z": 0}
            max_spd = 0.0
            # Accelerate forward, carve right turn, accelerate, drift left, keep driving!
            drive_plan = [
                (["KeyW"], 16),
                (["KeyW", "KeyD"], 8),
                (["KeyW"], 14),
                (["KeyW", "KeyA", "Space"], 7),
                (["KeyW"], 12),
            ]
            for keys, ticks in drive_plan:
                for k in keys:
                    page.keyboard.down(k)
                for ti in range(ticks):
                    page.wait_for_timeout(95)
                    st_d = get_state(page)
                    spd = abs(float(st_d.get("speedKmh", 0.0)))
                    if spd > max_spd:
                        max_spd = spd
                    if int(st_d.get("wantedLevel", 0)) >= 1:
                        metrics["wanted_triggered"] = True
                    if int(st_d.get("policeCount", 0)) >= 1:
                        metrics["police_spawned"] = True
                    if ti % 2 == 0:
                        snap(page, repeat=2)
                for k in keys:
                    page.keyboard.up(k)

            st_end = get_state(page)
            p_drive_end = st_end.get("playerPos") or {"x": 0, "z": 0}
            drive_dist = math.hypot(
                float(p_drive_end.get("x", 0)) - float(p_drive_start.get("x", 0)),
                float(p_drive_end.get("z", 0)) - float(p_drive_start.get("z", 0)),
            )
            metrics["max_speed_kmh"] = round(max_spd, 1)
            metrics["car_driven_dist"] = round(drive_dist, 2)
            metrics["final_state"] = st_end
            snap(page, f"4. DRIVING ({max_spd:.0f} KM/H) & POLICE CHASE", repeat=16)
            print(
                f"  [Check 4 Drive & Chase] max_spd={max_spd:.1f}km/h driven={drive_dist:.1f}m police={st_end.get('policeCount')} near_pol={st_end.get('nearestPoliceDist')}",
                flush=True,
            )

        browser.close()

    if ws_ok:
        ws.close()
    metrics["svb_ingests"] = svb_frames

    # Write 2x2 verification strip
    while len(key_shots) < 4 and key_shots:
        key_shots.append(key_shots[-1])
    if key_shots:
        strip_im = compose_2x2_strip(key_shots, f"GTA 6 Three.js Real-Time Check — Round {round_idx}")
        strip_im.save(strip_path, format="JPEG", quality=90)

    # Compile 24 FPS H.264 gameplay MP4
    if video_frames:
        ff = subprocess.Popen(
            [
                "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-s", f"{W}x{H}", "-r", "24", "-i", "-",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
                str(mp4_path),
            ],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if ff.stdin:
            for fr in video_frames:
                ff.stdin.write(fr)
            ff.stdin.close()
        ff.wait(timeout=30)

    return metrics


def main() -> int:
    ap = argparse.ArgumentParser(description="Real-Time DeepSeek-V4.1-Flash + SeaWander Three.js GTA 6 Builder")
    ap.add_argument("--project-dir", default="/Users/catoo/.gemini/antigravity/scratch/gta6-threejs")
    ap.add_argument("--prompt-file", default="/Users/catoo/.gemini/antigravity/scratch/gta6-threejs/DEEPSEEK_PROMPT.md")
    ap.add_argument("--url", default="http://127.0.0.1:8766")
    ap.add_argument("--artifact-dir", default="/Users/catoo/.gemini/antigravity/brain/981e71b4-e9a6-4412-b9f6-179c9d96c59e")
    ap.add_argument("--max-rounds", type=int, default=3)
    args = ap.parse_args()

    conn = resolve_connection()
    proj = Path(args.project_dir)
    art = Path(args.artifact_dir)
    prompt_text = Path(args.prompt_file).read_text(encoding="utf-8")

    # ---- ROUND 1: Generate Full Three.js GTA 6 Mini-Clone via DeepSeek-V4.1-Flash 552B ----
    print("=== ROUND 1: Generating Three.js GTA 6 Mini-Clone via DeepSeek-V4.1-Flash 552B ===", flush=True)
    raw, meta = call_nefon_sse(
        conn.base_url,
        conn.api_key,
        [
            {"role": "system", "content": "You are an expert Three.js WebGL game engineer. Write clean, bug-free, visually polished, immediately playable code."},
            {"role": "user", "content": prompt_text},
        ],
        reasoning_effort="high",
        max_tokens=16000,
    )
    print(f"  DeepSeek-V4.1-Flash generated {len(raw)} chars in {meta['llm_ms']:.0f}ms ({meta['completion_tokens']} tok)", flush=True)
    html_code, js_code = extract_html_and_js(raw)
    if not html_code:
        html_code = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Vice Leonida Mini — GTA 6 Three.js</title>'
            '<style>html,body{margin:0;padding:0;overflow:hidden;background:#0d0b1a;width:100%;height:100%;}</style>'
            '</head><body><script type="module" src="./game.js"></script></body></html>'
        )
    (proj / "index.html").write_text(html_code, encoding="utf-8")
    if js_code:
        (proj / "game.js").write_text(js_code, encoding="utf-8")

    history: list[dict[str, Any]] = []
    final_passed = False

    for rd in range(1, args.max_rounds + 1):
        print(f"\n=== REAL-TIME SCREEN CHECK & PLAYTEST — ROUND {rd}/{args.max_rounds} ===", flush=True)
        mp4_p = art / "gta6_threejs_realtime_gameplay.mp4"
        strip_p = art / "gta6_threejs_realtime_check.jpg"
        metrics = run_realtime_playtest(args.url, conn, round_idx=rd, mp4_path=mp4_p, strip_path=strip_p)

        # Vision Audit by DeepSeek-V4.1-Flash 552B on the 2x2 Real-Time Gameplay Strip!
        vis_audit: dict[str, Any] = {"playable": False, "score": 0, "defects": ["Strip missing"]}
        if strip_p.exists():
            strip_im = Image.open(strip_p).convert("RGB")
            v_raw, v_meta = call_nefon_sse(
                conn.base_url,
                conn.api_key,
                [
                    {
                        "role": "system",
                        "content": (
                            "You are a strict Game QA Director visually inspecting a 2x2 real-time gameplay contact sheet "
                            "of our Three.js GTA 6 Mini-Clone. Verify: (1) crisp 3D buildings, roads, traffic cars, player, HUD & minimap visible (not black/broken), "
                            "(2) carjacking visibly works (HUD shows Driving/Wanted/Police), (3) driving & police cruiser chase with red/blue lights work smoothly. "
                            'Return ONLY JSON: {"playable": boolean, "score": number_1_to_10, "strengths": [string], "defects": [string], "fixes": [string]}'
                        ),
                    },
                    {
                        "role": "user",
                        "content": [
                            img_to_b64_part(strip_im, detail="high"),
                            {
                                "type": "text",
                                "text": (
                                    f"Round {rd} Real-Time Playtest Telemetry:\n"
                                    f"{json.dumps({k: v for k, v in metrics.items() if k != 'initial_state'}, indent=2)}\n"
                                    "Audit visually + functionally and return JSON."
                                ),
                            },
                        ],
                    },
                ],
                reasoning_effort="medium",
                max_tokens=1500,
            )
            vis_audit = extract_json_obj(v_raw) or {"playable": False, "score": 5, "defects": ["JSON parse fallback"]}
            vis_audit["vision_ms"] = v_meta["llm_ms"]
            print(f"  [Check 5 Vision Audit] score={vis_audit.get('score')}/10 playable={vis_audit.get('playable')} defects={vis_audit.get('defects')}", flush=True)

        hard_pass = (
            len(metrics["console_errors"]) == 0
            and len(metrics["page_errors"]) == 0
            and metrics["render_non_blank"]
            and metrics["foot_moved_dist"] >= 1.5
            and metrics["carjacked"]
            and metrics["wanted_triggered"]
            and metrics["police_spawned"]
            and metrics["car_driven_dist"] >= 8.0
            and bool(vis_audit.get("playable", False))
            and float(vis_audit.get("score", 0)) >= 7.0
        )
        metrics["vision_audit"] = vis_audit
        metrics["hard_pass"] = hard_pass
        history.append(metrics)

        if hard_pass:
            final_passed = True
            print(f"\n>>> ALL 5 REAL-TIME CHECKS PASSED ON ROUND {rd}! <<<", flush=True)
            break

        if rd >= args.max_rounds:
            break

        # ---- REAL-TIME AUTO-REPAIR BY DEEPSEEK-V4.1-FLASH 552B ----
        print(f"\n=== REAL-TIME AUTO-FIX — ROUND {rd + 1} (Sending Live Screenshot + Errors to DeepSeek-V4.1-Flash) ===", flush=True)
        cur_html = (proj / "index.html").read_text(encoding="utf-8") if (proj / "index.html").exists() else ""
        cur_js = (proj / "game.js").read_text(encoding="utf-8") if (proj / "game.js").exists() else ""
        user_content: list[dict[str, Any]] = []
        if strip_p.exists():
            user_content.append(img_to_b64_part(Image.open(strip_p).convert("RGB"), detail="high"))
        user_content.append(
            {
                "type": "text",
                "text": (
                    f"Real-Time Playtest Round {rd} FAILED some checks. Fix EVERY issue cleanly!\n\n"
                    f"PLAYTEST METRICS:\n{json.dumps(metrics, indent=2)}\n\n"
                    f"CURRENT index.html:\n```html\n{cur_html}\n```\n\n"
                    f"CURRENT game.js:\n```javascript\n{cur_js}\n```\n\n"
                    "Fix ALL runtime errors, carjacking proximity/trigger reliability (make sure passing traffic cars pass near player start and pressing F/E within 11 units IMMEDIATELY hijacks the car, sets wantedLevel>=1, spawns 2 chasing Police Cruisers with flashing red/blue lights, and allows smooth WASD driving!), "
                    "plus any visual defects noted in vision_audit. "
                    "Return the complete fixed ```html and ```javascript blocks ONLY."
                ),
            }
        )
        fix_raw, fix_meta = call_nefon_sse(
            conn.base_url,
            conn.api_key,
            [
                {"role": "system", "content": "You are a senior Three.js WebGL debugger. Fix every runtime, gameplay, and visual defect completely and return ```html and ```javascript blocks."},
                {"role": "user", "content": user_content},
            ],
            reasoning_effort="high",
            max_tokens=16000,
        )
        print(f"  Auto-fix generated {len(fix_raw)} chars in {fix_meta['llm_ms']:.0f}ms", flush=True)
        n_html, n_js = extract_html_and_js(fix_raw)
        if n_html:
            (proj / "index.html").write_text(n_html, encoding="utf-8")
        if n_js:
            (proj / "game.js").write_text(n_js, encoding="utf-8")

    summary = {
        "passed": final_passed,
        "project_dir": str(proj),
        "live_url": args.url,
        "mp4_path": str(art / "gta6_threejs_realtime_gameplay.mp4"),
        "strip_path": str(art / "gta6_threejs_realtime_check.jpg"),
        "rounds": history,
    }
    (proj / "playtest_report.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== FINAL REAL-TIME BUILD & PLAYTEST SUMMARY ===")
    print(json.dumps({k: v for k, v in summary.items() if k != "rounds"}, indent=2, ensure_ascii=False))
    return 0 if final_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
