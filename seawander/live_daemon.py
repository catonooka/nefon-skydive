"""SeaWander LiveStream v1.0 — Real-Time Skydive-Speed Desktop Daemon & MPC Executor.

Connects persistently to Nefon's Binary WebSocket (`/v1/seawander/stream`) using the
same single endpoint & `NEFON_API_KEY` as `dsh`, pairing:
  - 15-30 FPS in-memory screen capture + 42x42 Optical Flow (`video_stream.py`)
  - Event-driven Accessibility Tree cache & AX deltas (`FastAXCache`)
  - 4-GPU Resident BF16 Delta-ViT + Causal Video KV Tube + 1-Pass Jev-CUA Gate + CAB
  - MPC Speculative Action Horizon executor (checks visual invariants + Safety Gate
    + <10ms Hardware Barge-In between every micro-action!)
  - Transparent 60 FPS Skydive HUD overlay + optional Full-Duplex Voice steering
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from PIL import Image
import numpy as np

from .barge_in import HardwareBargeInGuard, tag_synthetic_cgevent
from .desktop_session import (
    DESTRUCTIVE_LABEL_RE,
    DesktopBackend,
    MacOSDesktopBackend,
    _annotate_desktop_image,
    create_default_backend,
)
from .dsh_config import resolve_connection
from .macos_hud import SkydiveHudOverlay
from .video_stream import FastAXCache, LiveScreenRingBuffer, encode_rgb_to_jpeg
from .voice_duplex import FullDuplexVoiceController
from .ws_client import SeaWanderStreamClient


@dataclass
class LiveTaskResult:
    goal: str
    status: str                  # "done" | "aborted_by_user" | "needs_confirmation" | "max_steps" | "error"
    final_answer: str
    steps: int
    total_actions: int
    total_wall_s: float
    avg_step_ms: float
    actions_per_min: float
    keyframes: int
    delta_frames: int
    s2_escalations: int
    transport: str
    overlays: list[dict[str, Any]] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "status": self.status,
            "final_answer": self.final_answer,
            "steps": self.steps,
            "total_actions": self.total_actions,
            "total_wall_s": round(self.total_wall_s, 3),
            "avg_step_ms": round(self.avg_step_ms, 1),
            "actions_per_min": round(self.actions_per_min, 1),
            "keyframes": self.keyframes,
            "delta_frames": self.delta_frames,
            "s2_escalations": self.s2_escalations,
            "transport": self.transport,
            "overlays": self.overlays,
            "trace": self.trace,
            "error": self.error,
        }


class SeaWanderLiveDaemon:
    """Real-time Skydive-class streaming desktop controller over persistent Binary WebSocket."""

    def __init__(
        self,
        backend: DesktopBackend | None = None,
        base_url: str = "",
        api_key: str = "",
        target_fps: float = 15.0,
        enable_hud: bool = True,
        enable_barge_in: bool = True,
        enable_voice: bool = False,
        entropy_threshold: float = 0.85,
        detail: str = "low",
        reflex_tail_skip: float = 0.30,
        reflex_min_keep: int = 4,
        reflex_ghost_cold: int = 0,
        reflex_vram_only: int = 0,
        enable_svb: bool = False,
        use_live_svb: bool = False,
        read_only_safe: bool = False,
        svb_track_provider: Any = None,
    ) -> None:
        self.backend = backend or create_default_backend()
        conn = resolve_connection(base_url_override=base_url, api_key_override=api_key)
        self.base_url = conn.base_url
        self.api_key = conn.api_key
        self.target_fps = target_fps
        self.entropy_threshold = entropy_threshold
        self.detail = detail
        self.reflex_tail_skip = reflex_tail_skip
        self.reflex_min_keep = reflex_min_keep
        self.reflex_ghost_cold = reflex_ghost_cold
        self.reflex_vram_only = reflex_vram_only
        self.enable_svb = enable_svb
        self.use_live_svb = use_live_svb
        self.read_only_safe = read_only_safe
        self.svb_track_provider = svb_track_provider

        self.client = SeaWanderStreamClient(self.base_url, self.api_key)
        self.ring = LiveScreenRingBuffer(self.backend, target_fps=target_fps)
        self.ax_cache = FastAXCache(self.backend)
        self.hud = SkydiveHudOverlay(enabled=enable_hud)
        self.barge_in = HardwareBargeInGuard(on_abort=self._on_user_barge_in)
        self.enable_barge_in = enable_barge_in
        self.voice = FullDuplexVoiceController(
            on_partial=self._on_voice_partial,
            on_stop=lambda r: self.barge_in.trigger(r),
        )
        self.enable_voice = enable_voice
        self._voice_lock = threading.Lock()
        self._pending_voice: str = ""
        self._pre_enc_lock = threading.Lock()
        self._pre_enc_seq: int = -1
        self._pre_enc_thread: threading.Thread | None = None

    def _fire_overlapped_pre_encode(
        self,
        sid: str,
        pre_seq: int,
        detail: str,
        rich_ax: bool,
    ) -> None:
        """SH-3 Overlapped Background Vision Pre-Encode: streams frame via [0x05] WHILE motor executes final actions!"""
        if not self.client.connected:
            return
        pkt = self.ring.get_latest(wait_s=0.05)
        if pkt is None:
            return
        lw, lh = pkt.logical_size
        hdr = {
            "session_id": sid,
            "pre_seq": pre_seq,
            "detail": detail,
            "logical_w": lw,
            "logical_h": lh,
            "rich_ax": rich_ax,
            "force_keyframe": False,
        }
        def _bg() -> None:
            try:
                ack = self.client.pre_encode_frame(hdr, pkt.jpeg_bytes)
                if ack.get("ok"):
                    with self._pre_enc_lock:
                        self._pre_enc_seq = pre_seq
            except Exception:
                pass
        t = threading.Thread(target=_bg, daemon=True)
        self._pre_enc_thread = t
        t.start()

    def _on_user_barge_in(self, reason: str) -> None:
        self.client.send_cancel()
        self.hud.update(status_text=f"Paused ({reason})", mode="PAUSED")

    def _on_voice_partial(self, text: str) -> None:
        with self._voice_lock:
            self._pending_voice = text

    def inject_voice_partial(self, text: str) -> str:
        """External hook for streaming speech steering."""
        return self.voice.feed_transcript(text)

    def _is_destructive_click(self, el_id: int | None) -> tuple[bool, str]:
        if el_id is None:
            return False, ""
        el = self.ax_cache.get_element(el_id)
        if el is None:
            return False, ""
        hay = f"{el.label} {el.value}".strip()
        if DESTRUCTIVE_LABEL_RE.search(hay):
            return True, f"Safety Gate blocked destructive button [{el.id}] '{el.label}'"
        if self.read_only_safe and re.search(
            r"\b(post|reply|repost|retweet|like|follow|unfollow|bookmark|publish|send|đăng|trả lời|thích|theo dõi)\b",
            hay,
            re.IGNORECASE,
        ):
            return True, f"Read-Only Safe Mode blocked social write button [{el.id}] '{el.label}'"
        return False, ""

    def _execute_mpc_chunk(
        self,
        actions: list[dict[str, Any]],
        allow_destructive: bool,
        expected_app: str,
        logical_size: tuple[int, int] = (1280, 800),
        session_id: str = "",
        pre_encode_seq: int = -1,
        rich_ax: bool = True,
    ) -> tuple[list[dict[str, Any]], str | None, str]:
        """Execute 1..12 batched MPC micro-actions + SH-3 Overlapped Pre-Encode + SH-4 60Hz AAPT Guards!"""
        results: list[dict[str, Any]] = []
        halt_status: str | None = None
        aapt_done_answer: str = ""
        # Snapshot pre-chunk AX values by label (plus StaticText readouts) so WD ("wait_done_ax") detects exact value updates!
        def _clean_ax_val(v: str) -> str:
            return re.sub(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", v or "").strip()

        pre_ax_vals: dict[str, str] = {
            e.label.lower(): _clean_ax_val(e.value) for e in self.ax_cache.elements if e.label
        }
        pre_static_vals: dict[int, str] = {
            e.id: _clean_ax_val(e.value or e.label)
            for e in self.ax_cache.elements
            if e.role == "AXStaticText"
        }
        has_aapt_done = any(a.get("type") == "wait_done_ax" for a in actions)

        for idx, act in enumerate(actions[:12]):
            # SH-3 Overlapped Pre-Encode: on chunks >=3 actions (without AAPT done), fire [0x05] while final action executes!
            if (
                pre_encode_seq > 0
                and session_id
                and not has_aapt_done
                and len(actions) >= 3
                and idx == len(actions) - 1
            ):
                self._fire_overlapped_pre_encode(session_id, pre_encode_seq, self.detail, rich_ax)
            if self.barge_in.abort_event.is_set():
                halt_status = "aborted_by_user"
                break

            # Visual/App Invariant check between actions in a multi-action chunk
            if idx > 0 and expected_app:
                cur_app, _, _, _ = self.backend.get_active_context()
                if cur_app and cur_app != expected_app:
                    results.append({"type": act.get("type"), "ok": False, "invariant_break": f"app changed {expected_app}->{cur_app}"})
                    break

            atype = str(act.get("type", ""))
            t0 = time.perf_counter()
            try:
                if atype == "click":
                    el_id = int(act["id"])
                    if not allow_destructive:
                        blk, reason = self._is_destructive_click(el_id)
                        if blk:
                            results.append({"type": atype, "id": el_id, "ok": False, "blocked_by_safety_gate": True, "error": reason})
                            halt_status = "needs_confirmation"
                            break
                    el = self.ax_cache.get_element(el_id)
                    if el is None:
                        results.append({"type": atype, "id": el_id, "ok": False, "error": f"element {el_id} not found"})
                        break
                    self.hud.update(cursor_xy=el.center)
                    clicks = int(act.get("clicks", 1))
                    button = str(act.get("button", "left"))
                    ok = False
                    method = "mouse"
                    if clicks == 1 and button == "left" and "AXPress" in el.actions:
                        ok, method = self.backend.ax_press(el)
                    if not ok:
                        self.backend.mouse_click(el.center[0], el.center[1], clicks=clicks, button=button)
                        ok = True
                        method = "mouse"
                    results.append({"type": atype, "id": el_id, "ok": ok, "method": method, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "click_xy":
                    x, y = int(round(float(act["x"]))), int(round(float(act["y"])))
                    self.hud.update(cursor_xy=(x, y))
                    self.backend.mouse_click(x, y, clicks=int(act.get("clicks", 1)), button=str(act.get("button", "left")))
                    results.append({"type": atype, "x": x, "y": y, "ok": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "drag":
                    x1, y1 = int(round(float(act["x1"]))), int(round(float(act["y1"])))
                    x2, y2 = int(round(float(act["x2"]))), int(round(float(act["y2"])))
                    self.hud.update(cursor_xy=(x2, y2))
                    self.backend.mouse_drag(x1, y1, x2, y2, duration_ms=int(act.get("duration_ms", 180)))
                    results.append({"type": atype, "ok": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "fill":
                    el_id = int(act["id"])
                    txt = str(act.get("text", ""))
                    el = self.ax_cache.get_element(el_id)
                    if el is None:
                        results.append({"type": atype, "id": el_id, "ok": False, "error": f"element {el_id} not found"})
                        break
                    self.hud.update(cursor_xy=el.center)
                    ok, method = self.backend.ax_set_value(el, txt)
                    if not ok:
                        self.backend.mouse_click(el.center[0], el.center[1])
                        if act.get("clear_first", True):
                            self.backend.press_hotkey(["cmd", "a"])
                        self.backend.type_unicode(txt)
                        method = "mouse+type"
                    if act.get("press_enter"):
                        self.backend.press_hotkey(["return"])
                    results.append({"type": atype, "id": el_id, "ok": True, "method": method, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "type":
                    txt = str(act.get("text", ""))
                    self.backend.type_unicode(txt)
                    if act.get("press_enter"):
                        # macOS Calculator treats Return after '=' as "repeat last operation" (e.g. ×7058 again!)
                        if not (expected_app == "Calculator" and txt.rstrip().endswith("=")):
                            self.backend.press_hotkey(["return"])
                    results.append({"type": atype, "len": len(txt), "ok": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "hotkey":
                    keys = [str(k) for k in (act.get("keys") or [])]
                    self.backend.press_hotkey(keys)
                    results.append({"type": atype, "keys": keys, "ok": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "scroll":
                    self.backend.mouse_scroll(
                        str(act.get("direction", "down")),
                        int(act.get("amount", 5)),
                        act.get("x"),
                        act.get("y"),
                    )
                    results.append({"type": atype, "ok": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "open_app":
                    app_name = str(act.get("app", ""))
                    info = self.backend.open_or_focus_app(app_name)
                    results.append({"type": atype, "app": app_name, "ok": True, "info": info, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})
                    # Stop chunk after app switch so next tick observes the new app's AX tree
                    self.ax_cache.invalidate()
                    break

                elif atype == "wait_ax":
                    # SH-4 AAPT 60Hz Dumb Matcher: polls AX every 15ms until matching element appears, then fires immediately!
                    match_s = str(act.get("match", "")).strip().lower()
                    timeout_s = max(0.1, min(10.0, int(act.get("timeout_ms", 2500)) / 1000.0))
                    sub_op = str(act.get("action", "click"))
                    deadline = time.perf_counter() + timeout_s
                    matched_el = None
                    while time.perf_counter() < deadline:
                        if self.barge_in.abort_event.is_set():
                            halt_status = "aborted_by_user"
                            break
                        self.ax_cache.refresh_if_needed(logical_size, force=True)
                        for el in self.ax_cache.elements:
                            hay = f"{el.label} {el.value}".lower()
                            if match_s and match_s in hay and el.role != "AXStaticText":
                                matched_el = el
                                break
                        if matched_el is not None:
                            break
                        time.sleep(0.015)
                    if halt_status:
                        break
                    if matched_el is not None:
                        if not allow_destructive:
                            blk, reason = self._is_destructive_click(matched_el.id)
                            if blk:
                                results.append({"type": atype, "match": match_s, "ok": False, "blocked_by_safety_gate": True, "error": reason})
                                halt_status = "needs_confirmation"
                                break
                        self.hud.update(cursor_xy=matched_el.center)
                        clicks = 2 if sub_op == "double_click" else 1
                        ok = False
                        if clicks == 1 and "AXPress" in matched_el.actions:
                            ok, _ = self.backend.ax_press(matched_el)
                        if not ok:
                            self.backend.mouse_click(matched_el.center[0], matched_el.center[1], clicks=clicks)
                        results.append({
                            "type": atype, "match": match_s, "id": matched_el.id, "ok": True,
                            "ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        })
                    else:
                        results.append({"type": atype, "match": match_s, "ok": False, "timeout": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})
                        break

                elif atype == "wait_done_ax":
                    # SH-4 AAPT 60Hz Dumb Verifier: waits for target AX Display/Status value to update, returns verified answer!
                    match_s = str(act.get("match", "")).strip().lower()
                    timeout_s = max(0.1, min(10.0, int(act.get("timeout_ms", 1200)) / 1000.0))
                    old_val = next((v for k, v in pre_ax_vals.items() if match_s in k), None)
                    generic_display = match_s in ("display", "result", "output", "status", "value")
                    deadline = time.perf_counter() + timeout_s
                    got_val = ""
                    while time.perf_counter() < deadline:
                        if self.barge_in.abort_event.is_set():
                            halt_status = "aborted_by_user"
                            break
                        self.ax_cache.refresh_if_needed(logical_size, force=True)
                        for el in self.ax_cache.elements:
                            clean_v = _clean_ax_val(el.value)
                            clean_l = _clean_ax_val(el.label)
                            if match_s in clean_l.lower() or match_s in clean_v.lower():
                                cur_v = clean_v or clean_l
                                if cur_v and (old_val is None or cur_v != old_val):
                                    got_val = cur_v
                                    break
                        if not got_val and generic_display:
                            # macOS 25.4+ fallback: match any AXStaticText readout whose value changed
                            for el in self.ax_cache.elements:
                                if el.role == "AXStaticText":
                                    cur_v = _clean_ax_val(el.value or el.label)
                                    prev_v = pre_static_vals.get(el.id)
                                    if cur_v and (prev_v is None or cur_v != prev_v):
                                        got_val = cur_v
                                        break
                        if got_val:
                            break
                        time.sleep(0.015)
                    if halt_status:
                        break
                    if got_val:
                        results.append({"type": atype, "match": match_s, "value": got_val, "ok": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})
                        aapt_done_answer = got_val
                        halt_status = "aapt_done"
                        break
                    else:
                        results.append({"type": atype, "match": match_s, "ok": False, "timeout": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})

                elif atype == "wait_pos":
                    # v1.2 Spatial AAPT 60Hz Positional Trigger: polls SVB-24 track coords -> fires sub-action in <15ms!
                    target = str(act.get("target", "")).strip().lower()
                    axis = str(act.get("axis", "x")).strip().lower()
                    cmp_op = str(act.get("cmp", ">=")).strip()
                    val_px = float(act.get("value", 0))
                    timeout_s = max(0.1, min(10.0, int(act.get("timeout_ms", 2500)) / 1000.0))
                    sub_act = act.get("then")
                    deadline = time.perf_counter() + timeout_s
                    triggered = False
                    while time.perf_counter() < deadline:
                        if self.barge_in.abort_event.is_set():
                            halt_status = "aborted_by_user"
                            break
                        tracks = self.svb_track_provider() if callable(self.svb_track_provider) else []
                        for tr in tracks or []:
                            tid_s = f"t{tr.get('id', '')}".lower()
                            col_s = str(tr.get("color", "")).lower()
                            if target in (tid_s, col_s) or (target and target in col_s):
                                cur_c = float(tr.get("cx", 0.0) if axis == "x" else tr.get("cy", 0.0))
                                hit = (
                                    (cmp_op == ">=" and cur_c >= val_px)
                                    or (cmp_op == "<=" and cur_c <= val_px)
                                    or (cmp_op == ">" and cur_c > val_px)
                                    or (cmp_op == "<" and cur_c < val_px)
                                    or (cmp_op == "==" and abs(cur_c - val_px) <= 12.0)
                                )
                                if hit:
                                    triggered = True
                                    break
                        if triggered:
                            break
                        time.sleep(0.015)
                    if halt_status:
                        break
                    if triggered and isinstance(sub_act, dict):
                        sub_res, sub_halt, sub_ans = self._execute_actions(
                            [sub_act], logical_size, allow_destructive=allow_destructive
                        )
                        results.append({
                            "type": atype, "target": target, "axis": axis, "cmp": cmp_op, "value": val_px,
                            "ok": True, "then": sub_res, "ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        })
                        if sub_halt:
                            halt_status = sub_halt
                            aapt_done_answer = sub_ans
                            break
                    else:
                        results.append({"type": atype, "target": target, "ok": False, "timeout": True, "ms": round((time.perf_counter() - t0) * 1000.0, 1)})
                        break

                elif atype == "wait":
                    ms = max(20, min(2000, int(act.get("ms", 80))))
                    self.barge_in.abort_event.wait(timeout=ms / 1000.0)
                    results.append({"type": atype, "ms": ms, "ok": True})
                else:
                    results.append({"type": atype, "ok": False, "error": "unknown_action"})
            except Exception as e:
                results.append({"type": atype, "ok": False, "error": str(e)})
                break

            # Crisp 10ms pacing between micro-actions in an MPC chunk
            if idx + 1 < len(actions) and not self.barge_in.abort_event.is_set():
                time.sleep(0.010)

        if results:
            self.ax_cache.invalidate()
        return results, halt_status, aapt_done_answer

    def run(
        self,
        goal: str,
        target_app: str | None = None,
        max_steps: int = 24,
        allow_destructive: bool = False,
        guidance_only: bool = False,
        session_id: str | None = None,
    ) -> LiveTaskResult:
        t_start = time.perf_counter()
        sid = session_id or f"sw_live_{uuid.uuid4().hex[:10]}"
        trace: list[dict[str, Any]] = []
        collected_overlays: list[dict[str, Any]] = []
        total_actions = 0
        keyframes = 0
        delta_frames = 0
        s2_escalations = 0
        step_latencies: list[float] = []
        transport = "ws"

        self.barge_in.reset()
        if self.enable_barge_in:
            self.barge_in.start()
        self.hud.start()
        self.hud.update(status_text=goal[:36], mode="GUIDANCE" if guidance_only else "REFLEX")
        if self.enable_voice:
            self.voice.start_microphone()

        try:
            self.client.connect()
            if target_app:
                try:
                    self.backend.open_or_focus_app(target_app)
                except Exception:
                    pass

            self.ring.start()
            last_seq = 0
            last_step_failed = False
            last_action_err = ""

            for step in range(1, max_steps + 1):
                if self.barge_in.abort_event.is_set():
                    return self._finish(
                        goal, "aborted_by_user", f"Stopped by user ({self.barge_in.abort_reason})",
                        step - 1, total_actions, t_start, step_latencies, keyframes, delta_frames,
                        s2_escalations, transport, collected_overlays, trace,
                    )

                pkt = self.ring.wait_for_settle_or_edge(max_wait_s=0.25, min_seq=last_seq)
                if pkt is None:
                    pkt = self.ring.capture_once()
                last_seq = pkt.seq

                full_ax, delta_ax, switched, ax_ms = self.ax_cache.refresh_if_needed(
                    pkt.logical_size, force=(step == 1 or last_step_failed), target_app=target_app if step == 1 else None
                )
                with self._voice_lock:
                    v_partial = self._pending_voice
                    self._pending_voice = ""
                if not v_partial:
                    v_partial = self.voice.pop_latest()

                # True zero-AX visual apps (Canvas, Blender, Games): keep detail="low" for 4-GPU Delta-KV
                # and send CLEAN image so server-side C++ `detect_visual_boxes_compact` extracts exact centers!
                sparse_ax = len(self.ax_cache.elements) == 0
                send_jpeg = pkt.jpeg_bytes
                motion_hdr = pkt.flow.format_motion_header()
                lw, lh = pkt.logical_size
                eff_detail = self.detail
                if sparse_ax:
                    motion_hdr += f" ZERO_AX_CANVAS({lw}x{lh})"

                # Wait briefly if a background SH-3 pre-encode thread is finishing (<12ms)
                if self._pre_enc_thread is not None and self._pre_enc_thread.is_alive():
                    self._pre_enc_thread.join(timeout=0.05)
                use_pre_seq = -1
                with self._pre_enc_lock:
                    if self._pre_enc_seq == step and not (step == 1 or switched or sparse_ax):
                        use_pre_seq = self._pre_enc_seq
                    self._pre_enc_seq = -1

                eff_delta_ax = delta_ax
                if last_action_err:
                    eff_delta_ax = (f"{delta_ax} " if delta_ax else "") + f"LAST_ACTION_ERROR=\"{last_action_err[:120]}\""
                    last_action_err = ""
                hdr: dict[str, Any] = {
                    "session_id": sid,
                    "seq": step,
                    "pre_seq": use_pre_seq,
                    "goal": (
                        f"[GUIDANCE ONLY — DO NOT CLICK, emit H <id> \"<tip>\" or HX <x> <y> \"<tip>\"] {goal}"
                        if guidance_only else goal
                    ),
                    "detail": eff_detail,
                    "logical_w": lw,
                    "logical_h": lh,
                    "rich_ax": not sparse_ax,
                    "dt_ms": pkt.flow.dt_ms,
                    "motion": motion_hdr,
                    "ax_text": full_ax if (step == 1 or switched) else "",
                    "ax_delta": eff_delta_ax,
                    "voice_partial": v_partial,
                    "force_keyframe": (step == 1 or switched),
                    "force_act": (step == 1 or switched or last_step_failed or bool(v_partial) or sparse_ax or pkt.flow.ui_state == "SETTLED_EDGE"),
                    "allow_s2": True,
                    "max_cab_tokens": 128,
                    "reflex_tail_skip": self.reflex_tail_skip,
                    "reflex_min_keep": self.reflex_min_keep,
                    "reflex_ghost_cold": self.reflex_ghost_cold,
                    "reflex_vram_only": self.reflex_vram_only,
                    "enable_svb": self.enable_svb,
                    "use_live_svb": bool(self.use_live_svb and step == 1),
                }

                skip_img_upload = (use_pre_seq >= 0) or (self.use_live_svb and step == 1)
                resp = self.client.step_frame(hdr, b"" if skip_img_upload else send_jpeg)
                transport = str(resp.get("transport", transport))
                if resp.get("is_keyframe"):
                    keyframes += 1
                else:
                    delta_frames += 1
                if resp.get("escalated_s2"):
                    s2_escalations += 1

                rtt_ms = float(resp.get("client_rtt_ms") or resp.get("timings", {}).get("total_ms", 0.0))
                step_latencies.append(rtt_ms)
                status = str(resp.get("status", "continue"))
                actions = list(resp.get("actions") or [])
                overlays = list(resp.get("overlays") or [])
                last_step_failed = (status == "error") or (status == "continue" and not actions and not overlays)

                # Resolve overlay element IDs -> screen coordinates for HUD highlight circles
                hud_hl: list[dict[str, Any]] = []
                for ov in overlays:
                    if ov.get("type") == "highlight_id":
                        el = self.ax_cache.get_element(int(ov.get("id", -1)))
                        if el is not None:
                            hl_obj = {"x": el.center[0], "y": el.center[1], "r": max(22, max(el.bbox[2], el.bbox[3]) // 2), "label": ov.get("label", el.label)}
                            hud_hl.append(hl_obj)
                            collected_overlays.append(hl_obj)
                    elif ov.get("type") == "highlight_xy":
                        hl_obj = {"x": int(ov.get("x", 0)), "y": int(ov.get("y", 0)), "r": 26, "label": ov.get("label", "")}
                        hud_hl.append(hl_obj)
                        collected_overlays.append(hl_obj)

                self.hud.update(
                    status_text=str(resp.get("raw_cab", status))[:36],
                    mode="THINKING" if resp.get("escalated_s2") else ("GUIDANCE" if guidance_only else "REFLEX"),
                    latency_ms=rtt_ms,
                    highlights=hud_hl if hud_hl else None,
                )

                rec: dict[str, Any] = {
                    "step": step,
                    "status": status,
                    "raw_cab": resp.get("raw_cab", ""),
                    "is_keyframe": resp.get("is_keyframe", False),
                    "active_patches": resp.get("active_patches", 0),
                    "micro_crops": resp.get("micro_crops", 0),
                    "cached_tokens": resp.get("cached_prompt_tokens", 0),
                    "escalated_s2": resp.get("escalated_s2", False),
                    "timings": resp.get("timings", {}),
                    "client_rtt_ms": rtt_ms,
                    "ax_ms": round(ax_ms, 1),
                    "flow": pkt.flow.to_dict(),
                }

                if status == "cancelled":
                    trace.append(rec)
                    return self._finish(
                        goal, "aborted_by_user", "Cancelled via barge-in",
                        step, total_actions, t_start, step_latencies, keyframes, delta_frames,
                        s2_escalations, transport, collected_overlays, trace,
                    )

                if status == "done" or (guidance_only and hud_hl):
                    trace.append(rec)
                    self.hud.update(status_text="Done!", mode="DONE", latency_ms=rtt_ms)
                    ans = str(resp.get("final_answer") or "")
                    if not ans and hud_hl:
                        ans = "; ".join(f"{h.get('label','target')} @({h['x']},{h['y']})" for h in hud_hl)
                    return self._finish(
                        goal, "done", ans,
                        step, total_actions, t_start, step_latencies, keyframes, delta_frames,
                        s2_escalations, transport, collected_overlays, trace,
                    )

                if status == "wait":
                    wait_ms = max(30, min(500, int(resp.get("wait_ms", 66))))
                    trace.append(rec)
                    self.barge_in.abort_event.wait(timeout=wait_ms / 1000.0)
                    continue

                if actions and not guidance_only:
                    act_res, halt, aapt_ans = self._execute_mpc_chunk(
                        actions,
                        allow_destructive=allow_destructive,
                        expected_app=self.ax_cache.active_app,
                        logical_size=pkt.logical_size,
                        session_id=sid,
                        pre_encode_seq=step + 1,
                        rich_ax=not sparse_ax,
                    )
                    total_actions += sum(1 for r in act_res if r.get("ok"))
                    failed_acts = [r for r in act_res if not r.get("ok")]
                    if failed_acts:
                        last_step_failed = True
                        last_action_err = "; ".join(
                            str(r.get("error") or r.get("invariant_break") or ("timeout" if r.get("timeout") else r.get("type")))
                            for r in failed_acts[:3]
                        )
                    rec["action_results"] = act_res
                    trace.append(rec)
                    if halt == "aapt_done":
                        self.hud.update(status_text="Done!", mode="DONE", latency_ms=rtt_ms)
                        return self._finish(
                            goal, "done", aapt_ans,
                            step, total_actions, t_start, step_latencies, keyframes, delta_frames,
                            s2_escalations, transport, collected_overlays, trace,
                        )
                    if halt == "aborted_by_user":
                        return self._finish(
                            goal, "aborted_by_user", f"Stopped by user ({self.barge_in.abort_reason})",
                            step, total_actions, t_start, step_latencies, keyframes, delta_frames,
                            s2_escalations, transport, collected_overlays, trace,
                        )
                    if halt == "needs_confirmation":
                        blk = next((r for r in act_res if r.get("blocked_by_safety_gate")), {})
                        return self._finish(
                            goal, "needs_confirmation", str(blk.get("error", "Destructive action requires confirmation")),
                            step, total_actions, t_start, step_latencies, keyframes, delta_frames,
                            s2_escalations, transport, collected_overlays, trace,
                        )
                else:
                    trace.append(rec)

            return self._finish(
                goal, "max_steps", "",
                max_steps, total_actions, t_start, step_latencies, keyframes, delta_frames,
                s2_escalations, transport, collected_overlays, trace,
            )
        except Exception as e:
            return LiveTaskResult(
                goal=goal,
                status="error",
                final_answer="",
                steps=len(trace),
                total_actions=total_actions,
                total_wall_s=time.perf_counter() - t_start,
                avg_step_ms=(sum(step_latencies) / len(step_latencies)) if step_latencies else 0.0,
                actions_per_min=0.0,
                keyframes=keyframes,
                delta_frames=delta_frames,
                s2_escalations=s2_escalations,
                transport=transport,
                overlays=collected_overlays,
                trace=trace,
                error=str(e),
            )
        finally:
            self.ring.stop()
            self.voice.stop()
            self.barge_in.stop()
            self.hud.stop()
            try:
                self.client.reset_session(sid)
            except Exception:
                pass
            self.client.close()

    def _finish(
        self,
        goal: str,
        status: str,
        final_answer: str,
        steps: int,
        total_actions: int,
        t_start: float,
        step_latencies: list[float],
        keyframes: int,
        delta_frames: int,
        s2_escalations: int,
        transport: str,
        overlays: list[dict[str, Any]],
        trace: list[dict[str, Any]],
    ) -> LiveTaskResult:
        wall = max(0.001, time.perf_counter() - t_start)
        avg_ms = (sum(step_latencies) / len(step_latencies)) if step_latencies else 0.0
        apm = (total_actions / wall) * 60.0 if total_actions > 0 else 0.0
        return LiveTaskResult(
            goal=goal,
            status=status,
            final_answer=final_answer,
            steps=steps,
            total_actions=total_actions,
            total_wall_s=wall,
            avg_step_ms=avg_ms,
            actions_per_min=apm,
            keyframes=keyframes,
            delta_frames=delta_frames,
            s2_escalations=s2_escalations,
            transport=transport,
            overlays=overlays,
            trace=trace,
        )
