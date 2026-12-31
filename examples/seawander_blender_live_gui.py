#!/usr/bin/env python3
"""SeaWander × Nefon v1.2 Live Blender 5.2.1 Continuous GUI + Anime-to-3D End-to-End Driver.

Demonstrates 100% Server-Centric (4x RTX 3090, Local LAN) continuous visual control of the
REAL open Blender 5.2.1 LTS GUI window on macOS:
  Stage 1: SeaWander v1.2 Binary WS ([0x06] SVB-24 + [0x01] LiveStream + Zero-AX [vis_boxes])
           visually inspects the live Blender 5.2.1 GUI, dismisses the Splash Screen, clears the
           default Cube via real macOS Quartz keyboard/mouse actions, and verifies the clean viewport.
  Stage 2: SeaWanderBlenderAgent takes the new Anime reference image, builds/shades/rigs/animates
           the 3D character across closed-loop visual self-critique rounds (BlenderGym QA + 552B
           Vision Forensics), pushing every round LIVE into the open Blender 5.2.1 GUI window!
  Stage 3: SeaWander v1.2 LiveStream visually inspects the finished 3D character inside the live
           Blender 5.2.1 GUI, starts live animation playback (Space), and records live GUI frames + MP4.
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from seawander.blender_agent import SeaWanderBlenderAgent
from seawander.blender_session import SeaWanderBlenderSession
from seawander.desktop_session import create_default_backend
from seawander.dsh_config import resolve_connection
from seawander.ws_client import SeaWanderStreamClient


def capture_live_blender_gui(sess: SeaWanderBlenderSession, out_png: Path, max_w: int = 1280) -> tuple[bytes, tuple[int, int], Image.Image]:
    """Capture the real live Blender 5.2.1 GUI window natively via the 127.0.0.1:9876 bridge (~85 ms)."""
    br = sess._call_bridge({"action": "gui_screenshot", "path": str(out_png)}, timeout_s=15.0)
    if not br or not br.get("ok") or not out_png.exists():
        raise RuntimeError(f"Blender GUI screenshot failed: {br}")
    im = Image.open(out_png).convert("RGB")
    win_w, win_h = int(br.get("width") or im.width), int(br.get("height") or im.height)
    # Resize smoothly for fast Binary WS streaming while preserving crisp GUI details
    if im.width > max_w:
        nh = max(1, int(round(im.height * (max_w / float(im.width)))))
        im_s = im.resize((max_w, nh), Image.Resampling.LANCZOS)
    else:
        im_s = im
    buf = io.BytesIO()
    im_s.save(buf, format="JPEG", quality=82)
    return buf.getvalue(), (win_w, win_h), im_s


def run_live_gui_loop(
    sess: SeaWanderBlenderSession,
    backend: Any,
    conn: Any,
    *,
    goal: str,
    max_steps: int,
    tmp_dir: Path,
    tag: str,
    gui_frames: list[Image.Image],
) -> dict[str, Any]:
    """Run SeaWander v1.2 Continuous Vision-Action Binary WS loop directly against the live Blender GUI."""
    sid = f"blender_gui_{tag}_{uuid.uuid4().hex[:6]}"
    ws = SeaWanderStreamClient(conn.base_url, conn.api_key, timeout_s=25.0)
    assert ws.connect(), "Binary WS connect failed"

    backend.open_or_focus_app("Blender")
    time.sleep(0.35)
    lw, lh = backend.get_logical_screen_size()
    # Map Blender window logical rect (for coordinate click translation)
    AS = backend._m["AS"]
    _, _, bpid = backend._find_app_pid("Blender")
    win_x, win_y, win_w, win_h = 0, 0, lw, lh
    if bpid > 0:
        app_el = AS.AXUIElementCreateApplication(bpid)
        wins = backend._ax_attr(app_el, "AXWindows") or []
        if wins:
            r = backend._ax_rect(wins[0])
            if r:
                win_x, win_y, win_w, win_h = r

    trace: list[dict[str, Any]] = []
    status = "max_steps"
    final_msg = ""

    # Position mouse cursor over Blender's 3D Viewport region (left-center ~40% X, 50% Y)
    # because Blender routes viewport hotkeys (`X`, `Space`, `Numpad .`) strictly to the area under the cursor!
    vp_x = win_x + int(win_w * 0.40)
    vp_y = win_y + int(win_h * 0.50)

    def _hover_viewport() -> None:
        if backend._has_quartz():
            Quartz = backend._m["Quartz"]
            from seawander.barge_in import tag_synthetic_cgevent
            mv = tag_synthetic_cgevent(
                Quartz,
                Quartz.CGEventCreateMouseEvent(
                    None, Quartz.kCGEventMouseMoved, (float(vp_x), float(vp_y)), Quartz.kCGMouseButtonLeft
                ),
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mv)
            time.sleep(0.03)

    try:
        for step in range(1, max_steps + 1):
            shot_p = tmp_dir / f"{tag}_step{step:02d}.png"
            jpg, (bw, bh), im_s = capture_live_blender_gui(sess, shot_p, max_w=1280)
            gui_frames.append(im_s.copy())
            # Feed continuous SVB-24 retina stream first
            ws.ingest_frame({"session_id": sid, "seq": step, "detail": "low", "dt_ms": 300.0}, jpg)

            br_sum = sess._call_bridge({"action": "summary"}, timeout_s=10.0) or {}
            sc_sum = br_sum.get("summary") or {}
            obj_names = [o.get("name", "") for o in (sc_sum.get("objects") or [])[:12]]
            cur_frame = int(sc_sum.get("frame_current", 1))
            state_hint = f"BlenderGUI objects={len(obj_names)} [{', '.join(obj_names)}] frame={cur_frame}"

            t0 = time.perf_counter()
            resp = ws.step_frame(
                {
                    "session_id": sid,
                    "seq": step,
                    "goal": goal,
                    "detail": "low",
                    "logical_w": win_w,
                    "logical_h": win_h,
                    "rich_ax": False,  # Blender is a Zero-AX Metal canvas -> activate C++ [vis_boxes]!
                    "ax_delta": state_hint,
                    "use_live_svb": (step == 1),
                    "enable_svb": True,
                    "force_act": False,
                    "allow_s2": True,
                    "max_cab_tokens": 48,
                    "reflex_tail_skip": 0.30,
                    "reflex_min_keep": 4,
                    "reflex_vram_only": 0,
                },
                b"" if step == 1 else jpg,
            )
            rtt = round((time.perf_counter() - t0) * 1000.0, 1)
            raw_cab = str(resp.get("raw_cab", "")).strip()
            resp_status = str(resp.get("status", ""))
            acts = list(resp.get("actions") or [])
            tm = resp.get("timings") or {}
            print(
                f"  [BlenderGUI {tag} step {step:02d}] rtt={rtt}ms vit={tm.get('vit_ms', 0):.1f}ms status={resp_status} | {state_hint} -> CAB: {raw_cab!r}",
                flush=True,
            )

            executed: list[str] = []
            done_now = False
            if resp_status == "done" and not acts:
                done_now = True
                status = "done"
                final_msg = str(resp.get("final_answer") or raw_cab)
                executed.append(f"done:{final_msg}")
            for act in acts:
                at = str(act.get("type", ""))
                if at in ("done", "finish"):
                    done_now = True
                    status = "done"
                    final_msg = str(act.get("message") or resp.get("final_answer") or "done")
                    executed.append(f"done:{final_msg}")
                    break
                if at == "click_xy":
                    px = win_x + max(4, min(win_w - 4, int(act.get("x", win_w // 2))))
                    py = win_y + max(4, min(win_h - 4, int(act.get("y", win_h // 2))))
                    backend.mouse_click(px, py, clicks=int(act.get("clicks", 1)), button=str(act.get("button", "left")))
                    executed.append(f"click_xy({px},{py})")
                    time.sleep(0.22)
                elif at == "hotkey" and act.get("keys"):
                    _hover_viewport()
                    keys = [str(k) for k in act["keys"]]
                    backend.press_hotkey(keys)
                    executed.append(f"hotkey({keys})")
                    time.sleep(0.30)
                elif at == "type_text" and act.get("text"):
                    backend.type_unicode(str(act["text"]))
                    executed.append(f"type({act['text'][:20]!r})")
                    time.sleep(0.2)
                elif at == "scroll":
                    backend.mouse_scroll(str(act.get("direction", "down")), int(act.get("amount", 4)), x=vp_x, y=vp_y)
                    executed.append("scroll")
                    time.sleep(0.2)
                elif at == "wait":
                    time.sleep(min(1.5, float(act.get("ms", 300)) / 1000.0))
                    executed.append("wait")

            trace.append(
                {
                    "step": step,
                    "rtt_ms": rtt,
                    "vit_ms": float(tm.get("vit_ms", 0.0)),
                    "raw_cab": raw_cab,
                    "executed": executed,
                    "objects_before": len(obj_names),
                    "frame_before": cur_frame,
                }
            )
            if done_now:
                _, _, im_end = capture_live_blender_gui(sess, tmp_dir / f"{tag}_final.png", max_w=1280)
                gui_frames.append(im_end.copy())
                break
            time.sleep(0.30)
    finally:
        ws.close()

    return {"tag": tag, "status": status, "message": final_msg, "steps": len(trace), "trace": trace}


def main() -> int:
    ap = argparse.ArgumentParser(description="SeaWander Live Blender 5.2.1 Continuous GUI + Anime-to-3D Runner")
    ap.add_argument("--ref-image", required=True, help="Path to new anime reference image")
    ap.add_argument("--work-dir", default="/Users/catoo/.gemini/antigravity/brain/981e71b4-e9a6-4412-b9f6-179c9d96c59e/scratch/blender_anime_live")
    ap.add_argument("--artifact-dir", default="/Users/catoo/.gemini/antigravity/brain/981e71b4-e9a6-4412-b9f6-179c9d96c59e")
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--mp4-frames", type=int, default=48)
    ap.add_argument("--mp4-res", type=int, default=512)
    args = ap.parse_args()

    conn = resolve_connection()
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    art_dir = Path(args.artifact_dir)
    sess = SeaWanderBlenderSession(work_dir=work_dir)
    st = sess.check_status()
    print("=== BLENDER SESSION STATUS ===", json.dumps(st, indent=2), flush=True)
    assert st["live_gui_bridge_connected"], "Live Blender GUI bridge (127.0.0.1:9876) is NOT connected!"

    backend = create_default_backend()
    gui_frames: list[Image.Image] = []

    # ---- STAGE 1: Live Continuous Vision-Action Control of Blender 5.2.1 GUI ----
    print("\n=== STAGE 1: SeaWander v1.2 Live Continuous Control of Blender 5.2.1 GUI ===", flush=True)
    stage1 = run_live_gui_loop(
        sess,
        backend,
        conn,
        goal=(
            "You are controlling the live Blender 5.2.1 GUI. "
            "1) If the Blender splash screen popup is visible in the center, press `K escape` (or click the empty 3D viewport background) to dismiss it. "
            "2) Once splash is gone and `Cube` is in objects list, select/delete the default Cube (`K x` then `K return`, or `B K x ; K return`). "
            "3) Once `Cube` is removed from BlenderGUI objects, immediately finish with `D VIEWPORT_CLEAN`."
        ),
        max_steps=6,
        tmp_dir=work_dir,
        tag="stage1_prep",
        gui_frames=gui_frames,
    )
    print("STAGE 1 RESULT:", json.dumps(stage1, indent=2, ensure_ascii=False), flush=True)

    # ---- STAGE 2: Closed-Loop Anime-to-3D Modeling, Shading, Rigging & Animation LIVE in Blender 5.2.1 ----
    print("\n=== STAGE 2: Closed-Loop Anime-to-3D Build + Visual Self-Critique LIVE in Blender 5.2.1 ===", flush=True)
    agent = SeaWanderBlenderAgent(sess, base_url=conn.base_url, api_key=conn.api_key)
    b_res = agent.run(
        reference_image=args.ref_image,
        goal=(
            "Model, anime cel-shade, rig (`Rig_SeaWander`), and animate (96 frames, 24fps) this anime cyber-mage "
            "shrine maiden FAITHFULLY matching TARGET ANIME REF in Blender 5.2.1 LTS: "
            "1) Soft warm-silver/platinum layered shoulder-length BOB hair (NO blond twin-tails, NO ahoge!) with TWO ornate branching golden geometric hairpins + cyan gem discs + hanging gold tassels clearly visible above her temples; "
            "2) Crisp tailored white-and-crimson cyber-kimono jacket (wrap front with crimson side panels, red shoulder guards, wide angled white sleeves with crimson/cyan cuffs, NO big red V tube!), dark-navy flared pleated mini-skirt; "
            "3) Sleek knee-high crimson-and-white armored cyber boots with black thigh bands, red knee pads, and cyan accents resting cleanly at Z=0.0; "
            "4) Ornate glowing cyan diamond crystal staff with silver ring head & loops held DIAGONALLY (~22 deg tilt) in her right hand, total staff top <= Z=1.52m (NEVER sticking way above her head so Front view frames her full body cleanly matching the reference aspect ratio ~0.68!)."
        ),
        max_rounds=args.rounds,
        render_mp4=True,
        mp4_frames=args.mp4_frames,
        mp4_resolution=args.mp4_res,
        mp4_samples=14,
        verbose=True,
    )
    print("STAGE 2 RESULT:", json.dumps(b_res.to_dict(), indent=2, ensure_ascii=False), flush=True)

    # Capture live Blender GUI showing the finished 3D anime character in Material Preview!
    sess._call_bridge({"action": "open_and_frame", "blend_path": str(sess.blend_path), "shading": "MATERIAL"}, timeout_s=30.0)
    time.sleep(0.8)
    _, _, im_gui_live = capture_live_blender_gui(sess, work_dir / "blender_gui_finished_anime.png", max_w=1440)
    gui_frames.append(im_gui_live.copy())

    # ---- STAGE 3: Live Continuous GUI Verification & Timeline Playback inside Blender 5.2.1 ----
    print("\n=== STAGE 3: SeaWander v1.2 Live GUI Verification & Animation Playback ===", flush=True)
    stage3 = run_live_gui_loop(
        sess,
        backend,
        conn,
        goal=(
            "You are inspecting the finished 3D anime cyber-mage character LIVE inside the Blender 5.2.1 GUI viewport. "
            "1) Press `K space` once to start live animation playback in the Blender timeline so the character animates live on screen. "
            "2) Wait briefly (`W 600`) and verify the frame counter advanced (`frame > 1`), then finish with `D LIVE_ANIMATION_RUNNING`."
        ),
        max_steps=4,
        tmp_dir=work_dir,
        tag="stage3_play",
        gui_frames=gui_frames,
    )
    print("STAGE 3 RESULT:", json.dumps(stage3, indent=2, ensure_ascii=False), flush=True)

    # Copy key visual proof files to artifacts directory!
    copied: dict[str, str] = {}
    live_gui_art = art_dir / "blender_live_gui_anime.jpg"
    im_gui_live.save(live_gui_art, format="JPEG", quality=92)
    copied["live_gui_screenshot"] = str(live_gui_art)

    if b_res.final_plate_path and Path(b_res.final_plate_path).exists():
        dst = art_dir / "blender_anime_diagnostic_plate.jpg"
        shutil.copy2(b_res.final_plate_path, dst)
        copied["diagnostic_plate"] = str(dst)
    if b_res.anim_strip_path and Path(b_res.anim_strip_path).exists():
        dst = art_dir / "blender_anime_anim_strip.jpg"
        shutil.copy2(b_res.anim_strip_path, dst)
        copied["anim_strip"] = str(dst)
    if b_res.mp4_path and Path(b_res.mp4_path).exists():
        dst = art_dir / "blender_anime_3d_turntable.mp4"
        shutil.copy2(b_res.mp4_path, dst)
        copied["mp4_turntable"] = str(dst)

    # Also compile a clean GUI progression MP4 from captured live Blender 5.2.1 GUI frames
    if gui_frames:
        gui_mp4 = art_dir / "blender_live_gui_session.mp4"
        gw, gh = gui_frames[0].size
        gw -= gw % 2
        gh -= gh % 2
        ff = subprocess.Popen(
            ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{gw}x{gh}", "-r", "12", "-i", "-",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", str(gui_mp4)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if ff.stdin:
            for fr in gui_frames:
                fr_r = fr.resize((gw, gh), Image.Resampling.LANCZOS)
                raw = fr_r.tobytes()
                for _ in range(18):  # 1.5s hold per live GUI step
                    ff.stdin.write(raw)
            ff.stdin.close()
        ff.wait(timeout=20)
        copied["live_gui_mp4"] = str(gui_mp4)

    summary = {
        "stage1_live_gui_prep": stage1,
        "stage2_anime_3d_build": b_res.to_dict(),
        "stage3_live_gui_playback": stage3,
        "artifacts": copied,
    }
    out_json = work_dir / "live_blender_summary.json"
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== FINAL END-TO-END SUMMARY ===", json.dumps(copied, indent=2, ensure_ascii=False), flush=True)
    return 0 if b_res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
