#!/usr/bin/env python3
"""SeaWander Direct Thin Client Relay v1.2 (`seawander-relay`) — Always-On 24 FPS Retina + Skydive Command Pill!

Connects your MacBook (or Linux desktop) directly to Nefon's built-in Direct Control Plane:
  - Web Dashboard: http://<nefon-host>/v1/seawander/ui
  - Binary WS #1 : Always-On 4-24 FPS Adaptive Retina -> [0x06] ClientIngest (SVB-24 Spatial Velocity Bank, 0 AI!)
  - Binary WS #2 : Instant Zero-ViT-Wait Action Stream -> [0x01] ClientFrame + [0x02] <10ms Barge-In Cancel
  - Global Hotkey: Cmd+Shift+Space Skydive Command Pill (macOS floating quick-task launcher!)

All vision, tracking, episodic memory, AAPT compilation, and continuous control live 100% on the Nefon
4x RTX 3090 server. This relay is purely a thin capture -> WS -> CGEvent + 60 FPS HUD + <10ms barge-in terminal.
"""

from __future__ import annotations

import argparse
import json
import platform
import queue
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

from .desktop_session import DesktopBackend, create_default_backend
from .dsh_config import resolve_connection
from .live_daemon import SeaWanderLiveDaemon
from .ws_client import SeaWanderStreamClient


def _http_json(
    url: str,
    api_key: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    headers = {"User-Agent": "seawander-relay/1.2"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


class AlwaysOnRetinaStreamer:
    """Phase 1: Dedicated background thread streaming live display -> GPU Server SVB-24 via WS [0x06] at 4-24 FPS."""

    def __init__(
        self,
        backend: DesktopBackend,
        base_url: str,
        api_key: str,
        session_id: str,
        active_fps: float = 20.0,
        idle_fps: float = 3.0,
    ) -> None:
        self.backend = backend
        self.base_url = base_url
        self.api_key = api_key
        self.session_id = session_id
        self.active_fps = max(4.0, min(30.0, active_fps))
        self.idle_fps = max(1.0, min(10.0, idle_fps))
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest_svb: dict[str, Any] = {}
        self._frames_sent = 0
        self._last_fps = 0.0
        self._connected = False
        self._thread: threading.Thread | None = None

    @property
    def has_live_frame(self) -> bool:
        with self._lock:
            return self._frames_sent > 0 and bool(self._latest_svb.get("valid"))

    def get_latest_tracks(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._latest_svb.get("tracks") or [])

    def status_summary(self) -> str:
        with self._lock:
            if not self._connected:
                return "SVB-24 connecting..."
            n_tr = len(self._latest_svb.get("tracks") or [])
            ring = self._latest_svb.get("ring_occupancy", 0)
            return f"SVB-24 LIVE ({self._last_fps:.1f} FPS | {n_tr} tracks | ring {ring}/32 | {self._frames_sent}f)"

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="seawander-retina-24fps", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        ws = SeaWanderStreamClient(self.base_url, self.api_key, timeout_s=15.0)
        seq = 0
        prev_bytes: bytes = b""
        t_last = time.perf_counter()
        while not self._stop.is_set():
            if not ws.connected:
                try:
                    ok = ws.connect()
                    with self._lock:
                        self._connected = ok
                    if not ok:
                        self._stop.wait(1.5)
                        continue
                except Exception:
                    self._stop.wait(1.5)
                    continue
            try:
                t0 = time.perf_counter()
                cap = self.backend.capture_screen(quality=75)
                jpg = cap.jpeg_bytes if hasattr(cap, "jpeg_bytes") else cap[0]
                dt_ms = max(16.0, (t0 - t_last) * 1000.0)
                t_last = t0
                # Adaptive FPS: full active_fps when frame changes, calm idle_fps when static
                changed = (len(jpg) != len(prev_bytes)) or (jpg[:4096] != prev_bytes[:4096]) or (seq % 10 == 0)
                prev_bytes = jpg
                if not changed and seq > 0:
                    self._stop.wait(1.0 / self.idle_fps)
                    continue

                resp = ws.ingest_frame(
                    {
                        "session_id": self.session_id,
                        "seq": seq,
                        "detail": "low",
                        "dt_ms": round(dt_ms, 2),
                        "halo_radius": 1,
                        "patch_diff_thresh": 4.0,
                    },
                    jpg,
                )
                seq += 1
                svb = resp.get("svb") or {}
                elapsed = max(0.001, time.perf_counter() - t0)
                with self._lock:
                    self._frames_sent = seq
                    self._latest_svb = svb
                    self._last_fps = min(self.active_fps, 1.0 / elapsed)
                target_period = 1.0 / (self.active_fps if float(resp.get("changed_ratio", 0.0)) > 0.002 else self.idle_fps)
                rem = target_period - elapsed
                if rem > 0.002:
                    self._stop.wait(rem)
            except Exception:
                with self._lock:
                    self._connected = False
                ws.close()
                self._stop.wait(1.0)
        ws.close()


class SkydiveCommandPillHotkey:
    """Phase 4: Global macOS Cmd+Shift+Space hotkey popping a native Skydive command input dialog."""

    def __init__(self, on_goal: Any, status_fn: Any) -> None:
        self.on_goal = on_goal
        self.status_fn = status_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._prompt_open = threading.Lock()

    def _open_native_pill(self) -> None:
        if not self._prompt_open.acquire(blocking=False):
            return
        try:
            st = str(self.status_fn() or "SeaWander Live")
            script = (
                'display dialog "SeaWander × Nefon Skydive (' + st.replace('"', "'") + ')\\n'
                'Nhập yêu cầu để AI nhìn màn hình & thao tác liên tục:" '
                'default answer "" with title "SeaWander Skydive (Cmd+Shift+Space)" '
                'buttons {"Hủy", "Chạy ngay"} default button "Chạy ngay"'
            )
            proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and "text returned:" in proc.stdout:
                goal = proc.stdout.split("text returned:", 1)[1].strip()
                if goal:
                    self.on_goal(goal)
        except Exception:
            pass
        finally:
            self._prompt_open.release()

    def start(self) -> None:
        if platform.system() != "Darwin":
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="seawander-pill-hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            import Quartz
        except Exception:
            return

        # kCGEventKeyDown = 10; Space keycode = 49; Cmd + Shift flags
        cmd_mask = Quartz.kCGEventFlagMaskCommand
        shift_mask = Quartz.kCGEventFlagMaskShift

        def _cb(proxy: Any, etype: int, event: Any, refcon: Any) -> Any:
            if etype == Quartz.kCGEventKeyDown:
                kc = int(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode))
                flags = int(Quartz.CGEventGetFlags(event))
                if kc == 49 and (flags & cmd_mask) and (flags & shift_mask):
                    threading.Thread(target=self._open_native_pill, daemon=True).start()
                    return None
            return event

        tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionDefault,
            Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown),
            _cb,
            None,
        )
        if tap is None:
            return
        src = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        rl = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(rl, src, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap, True)
        while not self._stop.is_set():
            Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.25, False)


class SeaWanderDirectRelay:
    """Thin client daemon polling Nefon's built-in `/v1/seawander/tasks/poll`, streaming 24 FPS Retina, & Pill hotkey."""

    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        client_id: str = "",
        backend: DesktopBackend | None = None,
        enable_hud: bool = True,
        enable_barge_in: bool = True,
        enable_voice: bool = False,
        target_fps: float = 15.0,
        always_on_fps: float = 0.0,
        enable_pill: bool = False,
    ) -> None:
        conn = resolve_connection(base_url_override=base_url, api_key_override=api_key)
        self.base_url = conn.base_url.rstrip("/")
        self.api_key = conn.api_key
        self.client_id = client_id or socket.gethostname()
        self.backend = backend or create_default_backend()
        self.enable_hud = enable_hud
        self.enable_barge_in = enable_barge_in
        self.enable_voice = enable_voice
        self.target_fps = target_fps
        self.always_on_fps = always_on_fps
        self.enable_pill = enable_pill
        self._stop = threading.Event()
        self._local_tasks: queue.Queue[dict[str, Any]] = queue.Queue()
        self.retina_session_id = f"retina_{self.client_id}"
        self.retina: AlwaysOnRetinaStreamer | None = (
            AlwaysOnRetinaStreamer(
                backend=self.backend,
                base_url=self.base_url,
                api_key=self.api_key,
                session_id=self.retina_session_id,
                active_fps=always_on_fps,
            )
            if always_on_fps > 0.0 else None
        )
        self.pill: SkydiveCommandPillHotkey | None = (
            SkydiveCommandPillHotkey(
                on_goal=lambda g: self._local_tasks.put({
                    "task_id": f"pill_{uuid.uuid4().hex[:8]}",
                    "goal": g,
                    "max_steps": 24,
                    "local_pill": True,
                }),
                status_fn=lambda: (self.retina.status_summary() if self.retina else f"LAN Ready ({self.client_id})"),
            )
            if enable_pill else None
        )

    def _screen_tag(self) -> str:
        try:
            lw, lh = self.backend.get_logical_screen_size()
            return f"{lw}x{lh}"
        except Exception:
            return "unknown"

    def poll_once(self) -> dict[str, Any] | None:
        try:
            return self._local_tasks.get_nowait()
        except queue.Empty:
            pass
        qs = urllib.parse.urlencode({
            "client_id": self.client_id,
            "platform": f"{platform.system()}-{platform.machine()}",
            "screen": self._screen_tag(),
        })
        res = _http_json(f"{self.base_url}/v1/seawander/tasks/poll?{qs}", self.api_key)
        task = res.get("task")
        return task if isinstance(task, dict) else None

    def run_task_object(self, task: dict[str, Any]) -> dict[str, Any]:
        tid = str(task["task_id"])
        is_local = bool(task.get("local_pill", False))
        # Phase 1: If Always-On 24 FPS Retina already has live frames on GPU server, hand off with 0.0ms ViT!
        has_live = bool(self.retina is not None and self.retina.has_live_frame)
        eff_sid = self.retina_session_id if has_live else tid
        daemon = SeaWanderLiveDaemon(
            backend=self.backend,
            base_url=self.base_url,
            api_key=self.api_key,
            target_fps=self.target_fps,
            enable_hud=self.enable_hud,
            enable_barge_in=self.enable_barge_in,
            enable_voice=self.enable_voice,
            enable_svb=has_live,
            use_live_svb=has_live,
            svb_track_provider=(self.retina.get_latest_tracks if self.retina else None),
        )
        stop_watch = threading.Event()

        def _watch_stop() -> None:
            while not stop_watch.is_set() and not is_local:
                try:
                    st = _http_json(
                        f"{self.base_url}/v1/seawander/tasks/report",
                        self.api_key,
                        method="POST",
                        body={"task_id": tid, "status": "running"},
                        timeout_s=4.0,
                    )
                    if st.get("stop_requested"):
                        daemon.barge_in.trigger("server_emergency_stop")
                        break
                except Exception:
                    pass
                stop_watch.wait(0.6)

        wt = threading.Thread(target=_watch_stop, daemon=True)
        wt.start()
        try:
            res = daemon.run(
                goal=str(task["goal"]),
                target_app=str(task.get("target_app") or "") or None,
                max_steps=int(task.get("max_steps") or 20),
                guidance_only=bool(task.get("guidance_only", False)),
                session_id=eff_sid,
            )
            payload = res.to_dict()
        finally:
            stop_watch.set()
            wt.join(timeout=1.5)

        if not is_local:
            try:
                _http_json(
                    f"{self.base_url}/v1/seawander/tasks/report",
                    self.api_key,
                    method="POST",
                    body={
                        "task_id": tid,
                        "status": payload.get("status", "done"),
                        "final_answer": payload.get("final_answer", ""),
                        "report": {
                            "steps": payload.get("steps"),
                            "total_actions": payload.get("total_actions"),
                            "total_wall_s": payload.get("total_wall_s"),
                            "actions_per_min": payload.get("actions_per_min"),
                            "s2_escalations": payload.get("s2_escalations"),
                            "transport": payload.get("transport"),
                            "used_live_svb": has_live,
                        },
                    },
                )
            except Exception:
                pass
        return payload

    def serve_forever(self, poll_interval_s: float = 0.4) -> None:
        print(f"[seawander-relay] Connected as '{self.client_id}' -> {self.base_url}")
        print(f"[seawander-relay] Direct Control UI : {self.base_url}/v1/seawander/ui")
        if self.retina is not None:
            self.retina.start()
            print(f"[seawander-relay] Always-On Retina  : ARMED ({self.always_on_fps:.0f} FPS adaptive -> SVB-24 session='{self.retina_session_id}')")
        if self.pill is not None:
            self.pill.start()
            print("[seawander-relay] Skydive Command   : ARMED (Press Cmd+Shift+Space anywhere on macOS!)")
        print("[seawander-relay] Waiting for live tasks (Ctrl+C to stop)...")
        try:
            while not self._stop.is_set():
                try:
                    task = self.poll_once()
                    if task is not None:
                        print(f"[seawander-relay] Claimed task {task['task_id']}: {task['goal']}")
                        out = self.run_task_object(task)
                        print(
                            f"[seawander-relay] Finished {task['task_id']}: status={out.get('status')} "
                            f"wall={out.get('total_wall_s')}s steps={out.get('steps')} "
                            f"actions={out.get('total_actions')} ({out.get('actions_per_min')} apm) "
                            f"ans={out.get('final_answer')!r}"
                        )
                        continue
                except KeyboardInterrupt:
                    break
                except Exception as e:
                    print(f"[seawander-relay] poll warning: {e}")
                    time.sleep(2.0)
                    continue
                time.sleep(poll_interval_s)
        finally:
            if self.retina is not None:
                self.retina.stop()
            if self.pill is not None:
                self.pill.stop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SeaWander v1.2 Always-On Thin Client Relay (Zero AI, Zero dsh Middleware)")
    ap.add_argument("--base-url", default="", help="Optional Nefon base URL override (auto-reads from ~/.dsh)")
    ap.add_argument("--client-id", default="", help="Display name for this machine in /v1/seawander/ui")
    ap.add_argument("--fps", type=float, default=15.0, help="Local capture FPS during active tasks (default 15.0)")
    ap.add_argument("--always-on-fps", type=float, default=20.0, help="Always-On background SVB-24 Retina FPS (0 to disable, default 20.0)")
    ap.add_argument("--pill", action="store_true", help="Enable global Cmd+Shift+Space macOS Skydive Command Pill")
    ap.add_argument("--no-hud", action="store_true", help="Disable macOS 60 FPS Skydive HUD")
    ap.add_argument("--voice", action="store_true", help="Enable full-duplex voice steering")
    args = ap.parse_args(argv)

    relay = SeaWanderDirectRelay(
        base_url=args.base_url,
        client_id=args.client_id,
        enable_hud=not args.no_hud,
        enable_voice=args.voice,
        target_fps=args.fps,
        always_on_fps=args.always_on_fps,
        enable_pill=args.pill,
    )
    relay.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
