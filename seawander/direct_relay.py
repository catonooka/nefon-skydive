#!/usr/bin/env python3
"""SeaWander Direct Thin Client Relay (`seawander-relay`) — Zero AI, Zero dsh Middleware!

Connects your MacBook (or Linux desktop) directly to Nefon's built-in Direct Control Plane:
  - Web Dashboard: https://<your-nefon-host>/v1/seawander/ui
  - Binary WS    : wss://<your-nefon-host>/v1/seawander/stream
using the EXACT SAME single endpoint & NEFON_API_KEY!

All vision, planning, AAPT policy compilation, and continuous control live 100% on the Nefon
4x RTX 3090 server. This relay is purely a thin capture -> WS -> CGEvent + 60 FPS HUD + <10ms
hardware barge-in terminal.
"""

from __future__ import annotations

import argparse
import json
import platform
import socket
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from .desktop_session import DesktopBackend, create_default_backend
from .dsh_config import resolve_connection
from .live_daemon import SeaWanderLiveDaemon


def _http_json(
    url: str,
    api_key: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    headers = {"User-Agent": "seawander-relay/1.1"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


class SeaWanderDirectRelay:
    """Thin client daemon polling Nefon's built-in `/v1/seawander/tasks/poll` and streaming over Binary WS."""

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
        self._stop = threading.Event()

    def _screen_tag(self) -> str:
        try:
            lw, lh = self.backend.get_logical_screen_size()
            return f"{lw}x{lh}"
        except Exception:
            return "unknown"

    def poll_once(self) -> dict[str, Any] | None:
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
        daemon = SeaWanderLiveDaemon(
            backend=self.backend,
            base_url=self.base_url,
            api_key=self.api_key,
            target_fps=self.target_fps,
            enable_hud=self.enable_hud,
            enable_barge_in=self.enable_barge_in,
            enable_voice=self.enable_voice,
        )
        # Watch server EMERGENCY STOP in background while daemon runs
        stop_watch = threading.Event()

        def _watch_stop() -> None:
            while not stop_watch.is_set():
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
                session_id=tid,
            )
            payload = res.to_dict()
        finally:
            stop_watch.set()
            wt.join(timeout=1.5)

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
                    },
                },
            )
        except Exception:
            pass
        return payload

    def serve_forever(self, poll_interval_s: float = 0.5) -> None:
        print(f"[seawander-relay] Connected as '{self.client_id}' -> {self.base_url}")
        print(f"[seawander-relay] Direct Control UI : {self.base_url}/v1/seawander/ui")
        print(f"[seawander-relay] Waiting for live tasks (Ctrl+C to stop)...")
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SeaWander Direct Thin Client Relay (Zero AI, Zero dsh Middleware)")
    ap.add_argument("--base-url", default="", help="Optional Nefon base URL override (auto-reads from ~/.dsh)")
    ap.add_argument("--client-id", default="", help="Display name for this machine in /v1/seawander/ui")
    ap.add_argument("--fps", type=float, default=15.0, help="Local capture FPS (default 15.0)")
    ap.add_argument("--no-hud", action="store_true", help="Disable macOS 60 FPS Skydive HUD")
    ap.add_argument("--voice", action="store_true", help="Enable full-duplex voice steering")
    args = ap.parse_args(argv)

    relay = SeaWanderDirectRelay(
        base_url=args.base_url,
        client_id=args.client_id,
        enable_hud=not args.no_hud,
        enable_voice=args.voice,
        target_fps=args.fps,
    )
    relay.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
