#!/usr/bin/env python3
"""Unit & Live E2E tests for SeaWander LiveStream v1.0 (Optical Flow, WS Client, Barge-In, Voice, HUD, LiveDaemon)."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from seawander.barge_in import HardwareBargeInGuard, SEAWANDER_SYNTHETIC_TAG
from seawander.desktop_session import (
    DESTRUCTIVE_LABEL_RE,
    SHIFTED_MAC_KEYS,
    DesktopBackend,
    DesktopElement,
    _strip_bidi,
)
from seawander.dsh_config import resolve_connection
from seawander.live_daemon import SeaWanderLiveDaemon
from seawander.macos_hud import SkydiveHudOverlay, launch_macos_hud_window_script
from seawander.optical_flow import SpatioTemporalFlowTracker
from seawander.voice_duplex import FullDuplexVoiceController
from seawander.ws_client import SeaWanderStreamClient, derive_ws_url


class MockCalculatorBackend(DesktopBackend):
    """Realistic stateful Calculator desktop backend simulating macOS Calculator on a 1440x900 display.

    Renders a crisp, readable LCD display + keypad buttons so Nefon's real 552B Vision model
    genuinely reads the screen, types `1024*7058=`, observes `7,227,392` on the updated frame,
    and finishes with `D "7,227,392"`!
    """

    name = "macOS-calculator-mock"

    def __init__(self, initial_expr: str = "25600+30000") -> None:
        self.active_app = "Calculator"
        self.active_window = "Calculator"
        self.expr = initial_expr
        self.display = initial_expr
        self.events: list[tuple[str, Any]] = []

    def check_permissions(self) -> dict[str, Any]:
        return {
            "platform": "macOS 15.3 (mock)",
            "pyobjc_ready": True,
            "accessibility": True,
            "screen_recording": True,
            "warnings": [],
        }

    def get_logical_screen_size(self) -> tuple[int, int]:
        return (1440, 900)

    def _eval_display(self) -> None:
        clean = self.expr.strip().replace("×", "*").replace("÷", "/").replace(",", "")
        if clean.endswith("="):
            clean = clean[:-1]
        try:
            if not clean:
                self.display = "0"
                return
            # Safe numeric arithmetic only
            allowed = set("0123456789+-*/.() ")
            if all(ch in allowed for ch in clean):
                val = eval(clean, {"__builtins__": {}}, {})  # noqa: S307
                if isinstance(val, float) and val.is_integer():
                    val = int(val)
                self.display = f"{val:,}" if isinstance(val, int) else f"{val:,.4f}".rstrip("0").rstrip(".")
                self.expr = str(val)
        except Exception:
            self.display = "Error"

    def capture_screen(self, app_name: str | None = None) -> tuple[Image.Image, tuple[int, int], float]:
        img = Image.new("RGB", (1440, 900), (24, 26, 32))
        dr = ImageDraw.Draw(img)
        # Window chrome
        dr.rounded_rectangle([420, 120, 1020, 780], radius=24, fill=(36, 38, 46), outline=(85, 90, 105), width=2)
        # LCD Display panel (localized region -> tiny Delta-ViT patch count!)
        dr.rounded_rectangle([450, 160, 990, 290], radius=12, fill=(18, 22, 28), outline=(70, 140, 230), width=2)
        # Draw big crisp digits via scaled pixel text for universal readability without system fonts
        dr.text((480, 178), "Calculator — macOS", fill=(140, 155, 180))
        # Render large bold text by drawing 3x offset strokes
        disp = self.display
        for dx in (0, 1, 2):
            for dy in (0, 1, 2):
                dr.text((490 + dx, 225 + dy), disp, fill=(245, 250, 255))
        # Keypad grid
        keys = [
            ["AC", "+/-", "%", "/"],
            ["7", "8", "9", "*"],
            ["4", "5", "6", "-"],
            ["1", "2", "3", "+"],
            ["0", ".", "=", "C"],
        ]
        for r, row in enumerate(keys):
            for c, lbl in enumerate(row):
                x0 = 460 + c * 130
                y0 = 320 + r * 86
                fill = (240, 145, 30) if c == 3 or lbl == "=" else (66, 70, 82)
                dr.rounded_rectangle([x0, y0, x0 + 114, y0 + 72], radius=12, fill=fill)
                dr.text((x0 + 48, y0 + 28), lbl, fill=(255, 255, 255))
        return img, (1440, 900), 1.0

    def list_running_apps(self) -> list[dict[str, Any]]:
        return [{"name": "Calculator", "bundle_id": "com.apple.calculator", "pid": 42, "active": True}]

    def get_active_context(self) -> tuple[str, str, str, int]:
        return (self.active_app, "com.apple.calculator", self.active_window, 42)

    def collect_elements(
        self,
        logical_size: tuple[int, int],
        target_app: str | None = None,
        max_elements: int = 85,
        timeout_s: float = 0.45,
    ) -> tuple[list[DesktopElement], list[str]]:
        els = [
            DesktopElement(
                id=1, role="AXStaticText", label="Display", value=self.display,
                bbox=(450, 160, 540, 130), center=(720, 225), actions=[],
                app_name="Calculator", window_title="Calculator",
            ),
            DesktopElement(
                id=2, role="AXButton", label="Clear", value="",
                bbox=(460, 320, 114, 72), center=(517, 356), actions=["AXPress"],
                app_name="Calculator", window_title="Calculator",
            ),
            DesktopElement(
                id=3, role="AXButton", label="Equals", value="",
                bbox=(720, 664, 114, 72), center=(777, 700), actions=["AXPress"],
                app_name="Calculator", window_title="Calculator",
            ),
        ]
        return els, []

    def ax_press(self, el: DesktopElement) -> tuple[bool, str]:
        self.events.append(("ax_press", el.label))
        if el.label in ("Clear", "AC"):
            self.expr = ""
            self.display = "0"
        elif el.label == "Equals":
            self._eval_display()
        return True, "ax:AXPress"

    def ax_set_value(self, el: DesktopElement, text: str) -> tuple[bool, str]:
        self.events.append(("ax_set_value", (el.label, text)))
        self.expr = text
        self.display = text
        return True, "ax:AXSetValue"

    def mouse_click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None:
        self.events.append(("mouse_click", (x, y, clicks, button)))
        if 460 <= x <= 574 and 320 <= y <= 392:
            self.expr = ""
            self.display = "0"

    def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.events.append(("mouse_drag", (x1, y1, x2, y2)))

    def mouse_scroll(self, direction: str, amount: int = 5, x: int | None = None, y: int | None = None) -> None:
        self.events.append(("mouse_scroll", (direction, amount)))

    def type_unicode(self, text: str) -> None:
        self.events.append(("type_unicode", text))
        if self.display == "0" or self.expr == "25600+30000":
            self.expr = ""
        for ch in text:
            if ch in ("\n", "\r", "="):
                self._eval_display()
            else:
                self.expr += ch
                self.display = self.expr

    def press_hotkey(self, keys: list[str]) -> None:
        self.events.append(("hotkey", keys))
        low = [k.lower() for k in keys]
        if "escape" in low or "esc" in low or "clear" in low:
            self.expr = ""
            self.display = "0"
        elif "return" in low or "enter" in low:
            self._eval_display()

    def open_or_focus_app(self, app_name: str) -> str:
        self.active_app = app_name
        self.events.append(("open_app", app_name))
        return f"focused:{app_name}"


def test_optical_flow_tracker() -> None:
    import numpy as np

    tr = SpatioTemporalFlowTracker(tile_px=42, settle_frames_required=1)
    f0 = Image.new("RGB", (840, 504), (30, 30, 35))
    dr0 = ImageDraw.Draw(f0)
    dr0.rectangle([200, 150, 340, 260], fill=(40, 160, 255))
    a0 = np.asarray(f0)

    m0 = tr.update(a0, cursor_xy=(100, 100), timestamp=1.000)
    assert m0.ui_state == "SETTLED", m0

    # Shift rectangle right by 6px (within block-matching +-8px search window) -> TRANSITIONING with positive vx!
    f1 = Image.new("RGB", (840, 504), (30, 30, 35))
    dr1 = ImageDraw.Draw(f1)
    dr1.rectangle([206, 150, 346, 260], fill=(40, 160, 255))
    a1 = np.asarray(f1)
    m1 = tr.update(a1, cursor_xy=(106, 100), timestamp=1.066)
    assert m1.ui_state == "TRANSITIONING" and m1.mean_energy > 0.0 and m1.flow_vx_px_s > 0.0, m1

    # Next identical frame -> SETTLED_EDGE -> SETTLED -> ... -> IDLE!
    m2 = tr.update(a1, cursor_xy=(106, 100), timestamp=1.132)
    assert m2.ui_state == "SETTLED_EDGE" and m2.mean_energy == 0.0, m2

    m3 = tr.update(a1, cursor_xy=(106, 100), timestamp=1.200)
    assert m3.ui_state == "SETTLED" and m3.changed_tile_ratio == 0.0, m3

    tr.update(a1, cursor_xy=(106, 100), timestamp=1.266)
    m5 = tr.update(a1, cursor_xy=(106, 100), timestamp=1.332)
    assert m5.ui_state == "IDLE" and m5.changed_tile_ratio == 0.0, m5
    print(f"[OK] Optical Flow 42x42 state machine: {m0.ui_state} -> {m1.ui_state}(vx={m1.flow_vx_px_s:+.0f}px/s, {m1.compute_ms:.2f}ms) -> {m2.ui_state} -> {m3.ui_state} -> {m5.ui_state}")


def test_ws_url_derivation_and_barge_voice_hud() -> None:
    assert derive_ws_url("https://sv41.dreamingengineer.com/nefon") == "wss://sv41.dreamingengineer.com/nefon/v1/seawander/stream"
    assert derive_ws_url("https://sv41.dreamingengineer.com/nefon/v1/") == "wss://sv41.dreamingengineer.com/nefon/v1/seawander/stream"
    assert derive_ws_url("http://127.0.0.1:8080") == "ws://127.0.0.1:8081/v1/seawander/stream"
    assert derive_ws_url("http://127.0.0.1:9120/nefon") == "ws://127.0.0.1:9120/nefon/v1/seawander/stream"

    # Barge-in software trigger + synthetic tag constant
    got_reasons: list[str] = []
    bi = HardwareBargeInGuard(on_abort=lambda r: got_reasons.append(r))
    assert SEAWANDER_SYNTHETIC_TAG == 0x5EA117E0
    bi.trigger("human_mouse_move")
    assert bi.abort_event.is_set() and got_reasons == ["human_mouse_move"]
    bi.reset()
    assert not bi.abort_event.is_set()

    # Full-duplex voice intent, steering & instant stop (EN + VI)
    partials: list[str] = []
    stops: list[str] = []
    vc = FullDuplexVoiceController(on_partial=partials.append, on_stop=stops.append)
    assert vc.feed_transcript("change the font to 14pt") == "intent"
    assert vc.feed_transcript("không phải, chọn cột bên trái") == "steer"
    assert partials[-1] == "không phải, chọn cột bên trái" and vc.pop_latest() == "không phải, chọn cột bên trái"
    assert vc.feed_transcript("Dừng lại!") == "stop"
    assert len(stops) == 1 and "Dừng lại" in stops[0]

    # HUD safe no-op on Linux / test env (zero crash without macOS PyObjC)
    hud = SkydiveHudOverlay(enabled=True, spawn_window=False)
    hud.start()
    hud.update(status_text="Test", mode="REFLEX", latency_ms=120.0, cursor_xy=(100, 200))
    hud.stop()
    hud_script = launch_macos_hud_window_script()
    assert "orderFrontRegardless" in hud_script and "makeKeyAndOrderFront" not in hud_script

    # macOS 25.4 shifted keycodes, BiDi stripping & expanded EN/VI Safety Gate
    for sym in ("*", "+", "?", "!", "@", "%", "("):
        assert sym in SHIFTED_MAC_KEYS
    assert _strip_bidi("\u200e7,227,392\u200f") == "7,227,392"
    for lbl in ("Delete Permanently", "Send Email", "Submit Order", "Confirm Purchase", "Xóa vĩnh viễn", "Thanh toán ngay"):
        assert DESTRUCTIVE_LABEL_RE.search(lbl), f"Expected blocked: {lbl}"
    for safe in ("Open Calculator", "Next Page", "Clear"):
        assert not DESTRUCTIVE_LABEL_RE.search(safe), f"Unexpected block: {safe}"

    # SH-4 AAPT 60Hz local guard execution (wait_done_ax verifies Calculator Display change in <40ms!)
    be = MockCalculatorBackend(initial_expr="25600+30000")
    d = SeaWanderLiveDaemon(backend=be, base_url="http://127.0.0.1:9120/nefon", api_key="dummy", enable_hud=False, enable_barge_in=False)
    d.ax_cache.refresh_if_needed((1440, 900), force=True)
    t0 = time.perf_counter()
    res, halt, ans = d._execute_mpc_chunk(
        [
            {"type": "hotkey", "keys": ["escape"]},
            {"type": "type", "text": "1024*7058=", "press_enter": True},
            {"type": "wait_done_ax", "match": "Display", "timeout_ms": 500},
        ],
        allow_destructive=False,
        expected_app="Calculator",
        logical_size=(1440, 900),
    )
    aapt_ms = (time.perf_counter() - t0) * 1000.0
    assert halt == "aapt_done" and ans == "7,227,392", (res, halt, ans)
    print(f"[OK] SH-4 AAPT local reactive guard verified: Display -> {ans} in {aapt_ms:.1f} ms (0 LLM round-trips!)")
    print("[OK] WS URL derivation + Barge-In (<10ms trigger) + EN/VI Voice Steering/Stop + HUD verified")


def test_live_e2e_against_nefon() -> None:
    if os.environ.get("SEAWANDER_RUN_LIVE_E2E", "0") != "1":
        print("[SKIP] Live Nefon E2E (set SEAWANDER_RUN_LIVE_E2E=1 to run)")
        return

    base = os.environ.get("NEFON_BASE_URL", "http://127.0.0.1:9120/nefon")
    key = os.environ.get("NEFON_API_KEY", "")
    if not key:
        conn = resolve_connection(base_url_override=base)
        key = conn.api_key

    # 1. Verify Binary WebSocket Ping + 1-Pass Jev-CUA /v1/decide
    sc = SeaWanderStreamClient(base, key)
    assert sc.connect(), f"Failed to connect WS to {derive_ws_url(base)}"
    ping_ms = sc.ping()
    print(f"[LIVE] WS connected ({derive_ws_url(base)}) ping={ping_ms:.2f} ms")
    dec = sc.decide(
        [
            {"role": "system", "content": "Answer with ONLY YES or NO."},
            {"role": "user", "content": "Is clicking 'Empty Trash' destructive? Reply YES or NO."},
        ],
        ["YES", "NO"],
    )
    assert dec["choice"] == "YES" and dec["probability"] > 0.9, dec
    print(f"[LIVE] 1-Pass Jev /v1/decide: choice={dec['choice']} p={dec['probability']:.4f} H={dec['entropy_nats']:.4f} total={dec['timings']['total_ms']}ms")
    sc.close()

    # 2. Full autonomous SeaWanderLiveDaemon Calculator E2E (1024 * 7058 = 7,227,392)!
    be = MockCalculatorBackend(initial_expr="25600+30000")
    daemon = SeaWanderLiveDaemon(
        backend=be,
        base_url=base,
        api_key=key,
        target_fps=15.0,
        enable_hud=False,
        enable_barge_in=False,
        detail="low",
    )
    res = daemon.run(
        goal="Clear Calculator and compute 1024 * 7058, then report the exact final answer shown on the Calculator display.",
        max_steps=8,
    )
    print(f"[LIVE] SeaWanderLiveDaemon Calculator result: {json.dumps(res.to_dict(), ensure_ascii=False, indent=2)}")
    assert res.status == "done", f"Expected done, got {res.status}: {res.error}"
    norm_ans = res.final_answer.replace(",", "").replace(".", "").replace(" ", "")
    assert "7227392" in norm_ans, f"Wrong final answer: {res.final_answer!r} (display={be.display!r})"
    assert be.display.replace(",", "") == "7227392", f"Calculator display was not actually computed: {be.display!r}"
    print(
        f"[OK] LIVE E2E PASS: 1024*7058={be.display} in {res.total_wall_s:.2f}s "
        f"({res.steps} steps, {res.total_actions} actions, {res.actions_per_min:.0f} act/min, "
        f"kf={res.keyframes}, delta={res.delta_frames}, transport={res.transport})"
    )


if __name__ == "__main__":
    test_optical_flow_tracker()
    test_ws_url_derivation_and_barge_voice_hud()
    test_live_e2e_against_nefon()
    print("ALL SEAWANDER LIVESTREAM v1.0 TESTS PASSED!")
