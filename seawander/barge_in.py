"""SeaWander LiveStream v1.0 — <10ms Hardware Safety Takeover (Skydive-style Barge-In).

Passive macOS Quartz CGEventTap listener that distinguishes physical human input from
synthetic SeaWander input (via `kCGEventSourceUserData == SEAWANDER_SYNTHETIC_TAG`):
  - Physical mouse move > 14 px  -> instant abort!
  - Physical mouse click         -> instant abort!
  - Double-Esc within 0.85s      -> instant abort!
Fires callback immediately (<10ms) to halt MPC action chunks & send `[0x02] CANCEL`
over the persistent WebSocket to Nefon. Safe no-op on non-macOS systems.
"""

from __future__ import annotations

import math
import platform
import threading
import time
from typing import Any, Callable


# Magic 64-bit user-data tag stamped on all SeaWander synthetic Quartz CGEvents
SEAWANDER_SYNTHETIC_TAG = 0x5EA117E0


def tag_synthetic_cgevent(quartz_mod: Any, ev: Any) -> Any:
    """Stamp a macOS CGEvent so the Barge-In tap never self-triggers on SeaWander's own clicks/keys."""
    try:
        quartz_mod.CGEventSetIntegerValueField(
            ev, quartz_mod.kCGEventSourceUserData, SEAWANDER_SYNTHETIC_TAG
        )
    except Exception:
        pass
    return ev


class HardwareBargeInGuard:
    """Passive hardware interrupt monitor (<10ms human takeover)."""

    def __init__(
        self,
        on_abort: Callable[[str], None] | None = None,
        mouse_move_threshold_px: float = 16.0,
        double_esc_window_s: float = 0.85,
    ) -> None:
        self.on_abort = on_abort
        self.mouse_move_threshold_px = mouse_move_threshold_px
        self.double_esc_window_s = double_esc_window_s

        self.abort_event = threading.Event()
        self.abort_reason: str = ""
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_esc_ts: float = 0.0
        self._last_mouse_xy: tuple[float, float] | None = None
        self._runloop_ref: Any = None

    def reset(self) -> None:
        self.abort_event.clear()
        self.abort_reason = ""
        self._last_esc_ts = 0.0
        self._last_mouse_xy = None

    def trigger(self, reason: str) -> None:
        if not self.abort_event.is_set():
            self.abort_reason = reason
            self.abort_event.set()
            if self.on_abort is not None:
                try:
                    self.on_abort(reason)
                except Exception:
                    pass

    def start(self) -> bool:
        if self._running:
            return True
        if platform.system() != "Darwin":
            return False
        try:
            import Quartz  # type: ignore  # noqa: F401
        except Exception:
            return False
        self.reset()
        self._running = True
        self._thread = threading.Thread(target=self._tap_loop, name="seawander-bargein", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._running = False
        if self._runloop_ref is not None:
            try:
                import Quartz  # type: ignore

                Quartz.CFRunLoopStop(self._runloop_ref)
            except Exception:
                pass
            self._runloop_ref = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _tap_loop(self) -> None:
        try:
            import Quartz  # type: ignore
        except Exception:
            return

        mask = (
            (1 << Quartz.kCGEventMouseMoved)
            | (1 << Quartz.kCGEventLeftMouseDown)
            | (1 << Quartz.kCGEventRightMouseDown)
            | (1 << Quartz.kCGEventKeyDown)
        )

        def _cb(proxy, ev_type, event, refcon):
            if not self._running:
                return event
            try:
                ud = int(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData))
                if ud == SEAWANDER_SYNTHETIC_TAG:
                    # Synthetic SeaWander action: update anchor mouse position and pass through
                    if ev_type == Quartz.kCGEventMouseMoved:
                        pt = Quartz.CGEventGetLocation(event)
                        self._last_mouse_xy = (float(pt.x), float(pt.y))
                    return event

                if ev_type in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown):
                    self.trigger("physical_mouse_click")
                elif ev_type == Quartz.kCGEventMouseMoved:
                    pt = Quartz.CGEventGetLocation(event)
                    cur = (float(pt.x), float(pt.y))
                    if self._last_mouse_xy is not None:
                        dist = math.hypot(cur[0] - self._last_mouse_xy[0], cur[1] - self._last_mouse_xy[1])
                        if dist >= self.mouse_move_threshold_px:
                            self.trigger("physical_mouse_move")
                    self._last_mouse_xy = cur
                elif ev_type == Quartz.kCGEventKeyDown:
                    kc = int(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode))
                    if kc == 53:  # Escape key
                        now = time.perf_counter()
                        if (now - self._last_esc_ts) <= self.double_esc_window_s:
                            self.trigger("double_escape")
                        self._last_esc_ts = now
            except Exception:
                pass
            return event

        tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionListenOnly,
            mask,
            _cb,
            None,
        )
        if tap is None:
            # Accessibility permission missing; degrade gracefully without crashing
            return
        src = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        rl = Quartz.CFRunLoopGetCurrent()
        self._runloop_ref = rl
        Quartz.CFRunLoopAddSource(rl, src, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap, True)
        Quartz.CFRunLoopRun()
