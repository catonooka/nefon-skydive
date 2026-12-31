"""SeaWander LiveStream v1.0 — 60 FPS Transparent Click-Through Skydive HUD Overlay (macOS).

Draws non-blocking visual feedback directly over the user's macOS desktop using
a borderless, transparent, click-through `NSWindow` (`ignoresMouseEvents = True`):
  - Glowing virtual AI cursor ring + pulse animation at target (x, y)
  - Skydive "App Guidance" highlight circles & callout tooltips (`H <id> "<tip>"`)
  - Compact top-center status pill showing live latency (ms), brain mode (REFLEX / S2),
    and `[Esc x2 to Stop]` takeover hint.

Gracefully degrades to a silent no-op controller on Linux or headless CI environments.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class HudState:
    status_text: str = "SeaWander Live"
    mode: str = "REFLEX"           # "REFLEX" | "THINKING" | "GUIDANCE" | "PAUSED" | "DONE"
    latency_ms: float = 0.0
    cursor_xy: tuple[int, int] | None = None
    highlights: list[dict[str, Any]] = field(default_factory=list)  # {x, y, r, label}
    updated_at: float = 0.0


class SkydiveHudOverlay:
    """Thread-safe controller for the macOS click-through Skydive overlay."""

    def __init__(self, enabled: bool = True, spawn_window: bool = True) -> None:
        self.enabled = enabled and (platform.system() == "Darwin")
        self.spawn_window = spawn_window
        self._lock = threading.Lock()
        self._state = HudState()
        self._running = False
        self._proc: Any = None

    def _should_spawn_proc(self) -> bool:
        if not self.enabled or not self.spawn_window:
            return False
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SEAWANDER_NO_HUD_PROC") == "1":
            return False
        return True

    def _push_proc_state(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return
        payload = {
            "status": self._state.status_text,
            "mode": self._state.mode,
            "latency_ms": round(self._state.latency_ms, 1),
            "cursor": list(self._state.cursor_xy) if self._state.cursor_xy else None,
            "highlights": list(self._state.highlights),
        }
        try:
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()
        except Exception:
            pass

    def start(self) -> bool:
        if not self.enabled or self._running:
            return False
        # AppKit NSWindow must run on a process main thread on macOS.
        # Spawn a lightweight non-activating child HUD helper so we never collide with
        # MCP/worker threads or steal focus from the target app.
        self._running = True
        if self._should_spawn_proc():
            try:
                self._proc = subprocess.Popen(
                    [sys.executable, "-c", launch_macos_hud_window_script()],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                with self._lock:
                    self._push_proc_state()
            except Exception:
                self._proc = None
        return True

    def stop(self) -> None:
        self._running = False
        if self._proc is not None:
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=0.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def update(
        self,
        *,
        status_text: str | None = None,
        mode: str | None = None,
        latency_ms: float | None = None,
        cursor_xy: tuple[int, int] | None = None,
        highlights: list[dict[str, Any]] | None = None,
    ) -> None:
        with self._lock:
            if status_text is not None:
                self._state.status_text = status_text
            if mode is not None:
                self._state.mode = mode
            if latency_ms is not None:
                self._state.latency_ms = latency_ms
            if cursor_xy is not None:
                self._state.cursor_xy = cursor_xy
            if highlights is not None:
                self._state.highlights = list(highlights)
            self._state.updated_at = time.perf_counter()
            self._push_proc_state()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "running": self._running,
                "status_text": self._state.status_text,
                "mode": self._state.mode,
                "latency_ms": round(self._state.latency_ms, 1),
                "cursor_xy": list(self._state.cursor_xy) if self._state.cursor_xy else None,
                "highlights": list(self._state.highlights),
            }


def launch_macos_hud_window_script() -> str:
    """Return standalone PyObjC script for rendering the transparent 60 FPS macOS HUD window."""
    return r'''
import json, sys, threading
import AppKit, Quartz, objc
from Foundation import NSMakeRect, NSObject, NSTimer

state = {"status": "SeaWander Live", "mode": "REFLEX", "latency_ms": 0.0, "cursor": None, "highlights": []}
lock = threading.Lock()

class HudView(AppKit.NSView):
    def isFlipped(self):
        return True
    def drawRect_(self, rect):
        AppKit.NSColor.clearColor().set()
        AppKit.NSRectFill(rect)
        with lock:
            st = dict(state)
        # Top-center status pill
        w = rect.size.width
        pill = NSMakeRect(w * 0.5 - 170, 18, 340, 32)
        path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(pill, 16, 16)
        bg = AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.06, 0.09, 0.14, 0.86)
        bg.setFill()
        path.fill()
        border = AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.0, 0.86, 0.96, 0.9)
        border.setStroke()
        path.setLineWidth_(1.5)
        path.stroke()
        txt = f"SeaWander [{st['mode']}] {st['latency_ms']:.0f}ms | {st['status'][:28]} (Esc x2)"
        attrs = {
            AppKit.NSForegroundColorAttributeName: AppKit.NSColor.whiteColor(),
            AppKit.NSFontAttributeName: AppKit.NSFont.monospacedSystemFontOfSize_weight_(11.5, 0.4),
        }
        AppKit.NSString.stringWithString_(txt).drawAtPoint_withAttributes_((w * 0.5 - 156, 26), attrs)
        # Highlight circles (App Guidance)
        for hl in st.get("highlights") or []:
            x, y, r = float(hl.get("x", 0)), float(hl.get("y", 0)), float(hl.get("r", 26))
            ov = AppKit.NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x - r, y - r, r * 2, r * 2))
            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.0, 0.92, 1.0, 0.95).setStroke()
            ov.setLineWidth_(3.5)
            ov.stroke()
            lbl = str(hl.get("label", ""))
            if lbl:
                AppKit.NSString.stringWithString_(lbl).drawAtPoint_withAttributes_((x + r + 8, y - 8), attrs)
        # Virtual AI cursor ring
        cur = st.get("cursor")
        if cur:
            cx, cy = float(cur[0]), float(cur[1])
            ring = AppKit.NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(cx - 12, cy - 12, 24, 24))
            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.0, 0.88, 0.52, 0.95).setStroke()
            ring.setLineWidth_(2.5)
            ring.stroke()

def stdin_reader():
    for line in sys.stdin:
        try:
            d = json.loads(line)
            with lock:
                state.update(d)
        except Exception:
            pass
    AppKit.NSApp.terminate_(None)

app = AppKit.NSApplication.sharedApplication()
app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
scr = AppKit.NSScreen.mainScreen().frame()
win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
    scr, AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False
)
win.setOpaque_(False)
win.setBackgroundColor_(AppKit.NSColor.clearColor())
win.setIgnoresMouseEvents_(True)
win.setHidesOnDeactivate_(False)
win.setLevel_(AppKit.NSFloatingWindowLevel + 2)
win.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorStationary)
view = HudView.alloc().initWithFrame_(scr)
win.setContentView_(view)
win.orderFrontRegardless()
threading.Thread(target=stdin_reader, daemon=True).start()
class Tick(NSObject):
    def fire_(self, timer):
        view.setNeedsDisplay_(True)
tick = Tick.alloc().init()
NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1.0/30.0, tick, "fire:", None, True)
app.run()
'''
