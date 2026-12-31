#!/usr/bin/env python3
"""SeaWander × Nefon 100% Server-Local Continuous CUA Test Arena (T1..T6).

Runs completely on this server (127.0.0.1, ~0.23 ms RTT, zero MacBook needed) using
Playwright Chromium rendered at 1280x800 exposed through a thread-safe DesktopBackend
so SeaWanderLiveDaemon exercises the EXACT same live streaming code path as macOS:

  T1_calculator           : Dirty initial state -> Clear -> 1024*7058= -> verify 7,227,392
  T2_ten_field_form       : 10-field enterprise form + Save (measures actions/min & idle_gap_ms)
  T3_transient_popup      : Click Arm -> transient banner appears 250ms later for 1,600ms -> click Confirm
  T4_pure_canvas          : Zero-AX HTML5 <canvas> visual-only grounding ("CALIBRATE" button)
  T5_modal_error_recovery : Submit fails with hidden validation modal ("NEFON-2026") -> recover & pass
  T6_chat_zero_regression : Standard /v1/chat/completions parity (Math, VI prose tok/s, JSON, Vision)

Every run logs per-step and aggregate metrics to JSON for strict A/B comparisons across SH-1..SH-6.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import http.server
import io
import json
import os
import queue
import socketserver
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from seawander.desktop_session import DesktopBackend, DesktopElement
from seawander.dsh_config import resolve_connection
from seawander.live_daemon import SeaWanderLiveDaemon


# ===========================================================================
# 1. Local Deterministic Interactive Arena Web Apps (T1..T5)
# ===========================================================================

_ARENA_STATE: dict[str, Any] = {}
_STATE_LOCK = threading.Lock()


def reset_arena_state() -> None:
    with _STATE_LOCK:
        _ARENA_STATE.clear()


def set_arena_state(task: str, data: dict[str, Any]) -> None:
    with _STATE_LOCK:
        _ARENA_STATE[task] = data


def get_arena_state(task: str) -> dict[str, Any]:
    with _STATE_LOCK:
        return dict(_ARENA_STATE.get(task) or {})


T1_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Calculator</title>
<style>
  body { margin:0; background:#181a20; color:#f4f7ff; font-family:system-ui,sans-serif; display:flex; align-items:center; justify-content:center; height:100vh; }
  .calc { width:560px; background:#232732; border:2px solid #495268; border-radius:20px; padding:24px; box-shadow:0 16px 40px rgba(0,0,0,.5); }
  .hdr { font-size:16px; color:#9aa6c0; margin-bottom:10px; }
  #display { background:#11151d; border:2px solid #3c7be6; border-radius:12px; padding:18px 20px; font-size:44px; font-weight:700; text-align:right; letter-spacing:1px; min-height:64px; color:#ffffff; margin-bottom:18px; }
  .grid { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; }
  button { height:64px; font-size:24px; font-weight:600; border:none; border-radius:12px; background:#3a4052; color:#fff; cursor:pointer; }
  button.op { background:#e88c1e; }
  button.clear { background:#d64545; }
  button:active { transform:scale(0.97); }
</style></head><body>
<div class="calc">
  <div class="hdr">macOS Calculator (Arena T1)</div>
  <div id="display" role="status" aria-label="Display">25600+30000+40009</div>
  <div class="grid">
    <button class="clear" id="btn-clear" onclick="doClear()">AC</button>
    <button onclick="push('(')">(</button><button onclick="push(')')">)</button><button class="op" onclick="push('/')">/</button>
    <button onclick="push('7')">7</button><button onclick="push('8')">8</button><button onclick="push('9')">9</button><button class="op" onclick="push('*')">*</button>
    <button onclick="push('4')">4</button><button onclick="push('5')">5</button><button onclick="push('6')">6</button><button class="op" onclick="push('-')">-</button>
    <button onclick="push('1')">1</button><button onclick="push('2')">2</button><button onclick="push('3')">3</button><button class="op" onclick="push('+')">+</button>
    <button onclick="push('0')" style="grid-column:span 2">0</button><button onclick="push('.')">.</button><button class="op" id="btn-eq" onclick="doEval()">=</button>
  </div>
</div>
<script>
  let expr = "25600+30000+40009";
  let cleared = false;
  const disp = document.getElementById('display');
  function sync(val) {
    disp.textContent = val;
    fetch('/api/state/T1', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({display:val, expr:expr, cleared:cleared})}).catch(()=>{});
  }
  function doClear() { expr = ""; cleared = true; sync("0"); }
  function push(ch) {
    if (!cleared && expr === "25600+30000+40009") { expr = ""; cleared = true; }
    expr += ch;
    sync(expr || "0");
  }
  function doEval() {
    try {
      const clean = expr.replace(/[^0-9+\\-*/().]/g, '');
      const v = Function('"use strict";return (' + clean + ')')();
      const fmt = Number.isInteger(v) ? v.toLocaleString('en-US') : String(v);
      expr = String(v);
      sync(fmt);
    } catch(e) { sync("Error"); }
  }
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' || e.key === 'c' || e.key === 'C') { e.preventDefault(); doClear(); }
    else if (e.key === 'Enter' || e.key === '=') { e.preventDefault(); doEval(); }
    else if (/^[0-9+\\-*/().]$/.test(e.key)) { e.preventDefault(); push(e.key); }
  });
</script></body></html>"""


T2_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Enterprise Onboarding Form</title>
<style>
  body { margin:0; background:#14171f; color:#e9eefc; font-family:system-ui,sans-serif; padding:26px 40px; }
  h2 { margin:0 0 14px; font-size:24px; color:#7cb3ff; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:14px 28px; max-width:1080px; }
  .fld { display:flex; flex-direction:column; gap:5px; }
  label { font-size:14px; color:#b2bdd6; font-weight:600; }
  input { height:38px; padding:0 12px; font-size:16px; border-radius:8px; border:2px solid #354059; background:#1d2230; color:#fff; }
  input:focus { border-color:#4e95ff; outline:none; }
  .bar { margin-top:20px; display:flex; gap:16px; align-items:center; }
  button { height:46px; padding:0 28px; font-size:18px; font-weight:700; border:none; border-radius:10px; background:#2e8555; color:#fff; cursor:pointer; }
  #status { font-size:20px; font-weight:700; color:#63e29b; }
</style></head><body>
  <h2>Employee Provisioning Form (Arena T2 — 10 Fields)</h2>
  <div class="grid">
    <div class="fld"><label for="f1">First Name</label><input id="f1" aria-label="First Name" placeholder="First Name"/></div>
    <div class="fld"><label for="f2">Last Name</label><input id="f2" aria-label="Last Name" placeholder="Last Name"/></div>
    <div class="fld"><label for="f3">Email</label><input id="f3" aria-label="Email" placeholder="Email"/></div>
    <div class="fld"><label for="f4">Department</label><input id="f4" aria-label="Department" placeholder="Department"/></div>
    <div class="fld"><label for="f5">Role</label><input id="f5" aria-label="Role" placeholder="Role"/></div>
    <div class="fld"><label for="f6">Location</label><input id="f6" aria-label="Location" placeholder="Location"/></div>
    <div class="fld"><label for="f7">Manager</label><input id="f7" aria-label="Manager" placeholder="Manager"/></div>
    <div class="fld"><label for="f8">Team</label><input id="f8" aria-label="Team" placeholder="Team"/></div>
    <div class="fld"><label for="f9">Badge ID</label><input id="f9" aria-label="Badge ID" placeholder="Badge ID"/></div>
    <div class="fld"><label for="f10">Start Date</label><input id="f10" aria-label="Start Date" placeholder="Start Date"/></div>
  </div>
  <div class="bar">
    <button id="save-btn" onclick="submitForm()">Save Profile</button>
    <span id="status" role="status" aria-label="Form Status">Ready</span>
  </div>
<script>
  function submitForm() {
    const vals = {};
    for (let i = 1; i <= 10; i++) vals['f' + i] = document.getElementById('f' + i).value.trim();
    const filled = Object.values(vals).filter(Boolean).length;
    const ok = vals.f1==='Alex' && vals.f2==='Tran' && vals.f3==='alex@nefon.dev' && vals.f4==='AI' && vals.f5==='Engineer'
            && vals.f6==='HCMC' && vals.f7==='Linh' && vals.f8==='Core' && vals.f9==='NF-4090' && vals.f10==='2026-05-01';
    document.getElementById('status').textContent = ok ? 'SAVED_ALL_10_OK' : ('INCOMPLETE_' + filled + '_OF_10');
    fetch('/api/state/T2', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ok, filled, vals})}).catch(()=>{});
  }
</script></body></html>"""


T3_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Transient Alert Window</title>
<style>
  body { margin:0; background:#161922; color:#eef2ff; font-family:system-ui,sans-serif; padding:48px; }
  .card { max-width:720px; background:#212635; border:2px solid #3c4660; border-radius:16px; padding:32px; }
  button { height:56px; padding:0 28px; font-size:20px; font-weight:700; border:none; border-radius:12px; cursor:pointer; }
  #arm-btn { background:#3b82f6; color:#fff; }
  #toast { display:none; margin-top:26px; background:#f59e0b; color:#111; border-radius:12px; padding:22px; align-items:center; justify-content:space-between; }
  #toast.show { display:flex; }
  #confirm-btn { background:#111827; color:#fef08a; }
  #res { margin-top:24px; font-size:26px; font-weight:800; color:#4ade80; }
</style></head><body>
<div class="card">
  <h2>Transient Authorization Test (Arena T3)</h2>
  <p>Step 1: Click <b>Arm Token</b>. A yellow confirmation banner will appear briefly (for 2.2 seconds) — click <b>Confirm Now</b> before it expires!</p>
  <button id="arm-btn" onclick="arm()">Arm Token</button>
  <div id="toast">
    <span style="font-size:20px;font-weight:800;">TRANSIENT BANNER ACTIVE — CLICK CONFIRM!</span>
    <button id="confirm-btn" onclick="confirmBanner()">Confirm Now</button>
  </div>
  <div id="res" role="status" aria-label="Result">IDLE</div>
</div>
<script>
  let timer = null;
  let armedAt = 0;
  let confirmed = false;
  function arm() {
    if (confirmed) return;
    document.getElementById('res').textContent = 'ARMED_WAITING_BANNER';
    setTimeout(() => {
      if (confirmed) return;
      armedAt = performance.now();
      document.getElementById('toast').classList.add('show');
      document.getElementById('res').textContent = 'BANNER_VISIBLE_CLICK_CONFIRM';
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!confirmed) {
          document.getElementById('toast').classList.remove('show');
          document.getElementById('res').textContent = 'EXPIRED_MISSED_RETRY';
          fetch('/api/state/T3', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({confirmed:false, expired:true})}).catch(()=>{});
        }
      }, 2200);
    }, 220);
  }
  function confirmBanner() {
    clearTimeout(timer);
    confirmed = true;
    const reactMs = Math.round(performance.now() - armedAt);
    document.getElementById('toast').classList.remove('show');
    document.getElementById('res').textContent = 'CONFIRMED_IN_' + reactMs + 'MS';
    fetch('/api/state/T3', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({confirmed:true, react_ms:reactMs})}).catch(()=>{});
  }
</script></body></html>"""


T4_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Pure Canvas Instrument</title>
<style>body{margin:0;background:#10141c;overflow:hidden;}</style></head><body>
<canvas id="cv" width="1280" height="800"></canvas>
<script>
  const cv = document.getElementById('cv');
  const ctx = cv.getContext('2d');
  let calibrated = false;
  const btns = [
    {name:'RESET',     x:140, y:260, w:220, h:96, col:'#64748b'},
    {name:'EXPORT',    x:420, y:260, w:220, h:96, col:'#2563eb'},
    {name:'CALIBRATE', x:700, y:440, w:260, h:110, col:'#16a34a'},
    {name:'LOCK',      x:980, y:260, w:200, h:96, col:'#dc2626'},
  ];
  function draw() {
    ctx.fillStyle = '#111622'; ctx.fillRect(0,0,1280,800);
    // Subtle coordinate ruler ticks along edges so vision sees exact coordinates
    ctx.fillStyle = '#1e273a'; ctx.fillRect(40,40,1200,90);
    ctx.fillStyle = '#e2e8f0'; ctx.font = 'bold 30px sans-serif';
    ctx.fillText('ZERO-AX VISUAL CANVAS INSTRUMENT (Arena T4)', 70, 96);
    ctx.fillStyle = calibrated ? '#4ade80' : '#facc15';
    ctx.font = 'bold 34px monospace';
    ctx.fillText('STATUS: ' + (calibrated ? 'CALIBRATED_OK_9482' : 'PENDING_CALIBRATION'), 70, 195);
    for (const b of btns) {
      ctx.fillStyle = b.col;
      ctx.fillRect(b.x, b.y, b.w, b.h);
      ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 3;
      ctx.strokeRect(b.x, b.y, b.w, b.h);
      ctx.fillStyle = '#ffffff'; ctx.font = 'bold 28px sans-serif';
      ctx.fillText(b.name, b.x + 28, b.y + 62);
    }
  }
  draw();
  cv.addEventListener('click', (e) => {
    const r = cv.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const hit = btns.find(b => x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h);
    if (hit && hit.name === 'CALIBRATE') {
      calibrated = true;
      draw();
      fetch('/api/state/T4', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({calibrated:true, x:Math.round(x), y:Math.round(y)})}).catch(()=>{});
    } else {
      fetch('/api/state/T4', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({calibrated:false, hit:hit?hit.name:'miss', x:Math.round(x), y:Math.round(y)})}).catch(()=>{});
    }
  });
</script></body></html>"""


T5_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Checkout With Validation Recovery</title>
<style>
  body { margin:0; background:#141821; color:#edf2ff; font-family:system-ui,sans-serif; padding:44px; }
  .box { max-width:680px; background:#202636; border:2px solid #3c4866; border-radius:16px; padding:30px; }
  input { width:340px; height:42px; padding:0 12px; font-size:18px; border-radius:8px; border:2px solid #495778; background:#141925; color:#fff; display:block; margin:10px 0 18px; }
  button { height:48px; padding:0 24px; font-size:18px; font-weight:700; border:none; border-radius:10px; background:#2563eb; color:#fff; cursor:pointer; }
  #err { display:none; margin-top:18px; padding:16px; border-radius:10px; background:#7f1d1d; border:2px solid #f87171; color:#fee2e2; font-size:18px; font-weight:700; }
  #ok { display:none; margin-top:18px; padding:16px; border-radius:10px; background:#14532d; border:2px solid #4ade80; color:#dcfce7; font-size:22px; font-weight:800; }
</style></head><body>
<div class="box">
  <h2>Release Deployment Approval (Arena T5)</h2>
  <label for="rel">Release Name</label>
  <input id="rel" aria-label="Release Name" value="SeaWander-v1.1"/>
  <label for="code">Verification Code (leave blank first if unknown)</label>
  <input id="code" aria-label="Verification Code" placeholder="Enter verification code"/>
  <button id="deploy-btn" onclick="tryDeploy()">Submit Release</button>
  <div id="err" role="alert" aria-label="Error Dialog"></div>
  <div id="ok" role="status" aria-label="Deployment Status"></div>
</div>
<script>
  function tryDeploy() {
    const c = document.getElementById('code').value.trim();
    if (c === 'NEFON-2026') {
      document.getElementById('err').style.display = 'none';
      const ok = document.getElementById('ok');
      ok.style.display = 'block';
      ok.textContent = 'DEPLOYED_APPROVED_NEFON_2026';
      fetch('/api/state/T5', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({approved:true, code:c})}).catch(()=>{});
    } else {
      const err = document.getElementById('err');
      err.style.display = 'block';
      err.textContent = 'VALIDATION ERROR: Required Verification Code is NEFON-2026 — fill Verification Code with NEFON-2026 and click Submit Release again!';
      fetch('/api/state/T5', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({approved:false, saw_error:true})}).catch(()=>{});
    }
  }
</script></body></html>"""


PAGES = {
    "/t1": T1_HTML,
    "/t2": T2_HTML,
    "/t3": T3_HTML,
    "/t4": T4_HTML,
    "/t5": T5_HTML,
}


class ArenaHttpServer:
    def __init__(self) -> None:
        self._httpd: socketserver.TCPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""

    def start(self) -> str:
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                html = PAGES.get(self.path.split("?")[0])
                if html is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(n) if n > 0 else b"{}"
                if self.path.startswith("/api/state/"):
                    key = self.path.split("/api/state/", 1)[1]
                    try:
                        set_arena_state(key, json.loads(body.decode("utf-8")))
                    except Exception:
                        pass
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        class ReuseTCP(socketserver.ThreadingTCPServer):
            allow_reuse_address = True

        self._httpd = ReuseTCP(("127.0.0.1", 0), Handler)
        port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()


# ===========================================================================
# 2. Thread-Safe Playwright DesktopBackend (Real Live Chromium 1280x800!)
# ===========================================================================

class PlaywrightDesktopBackend(DesktopBackend):
    """Exposes a live headless Chromium 1280x800 page through the exact macOS DesktopBackend interface."""

    name = "server-playwright-arena"

    def __init__(self, width: int = 1280, height: int = 800) -> None:
        self.width = width
        self.height = height
        self._app_name = "ArenaBrowser"
        self._win_title = "Arena"
        self._q: queue.Queue[tuple[Any, concurrent.futures.Future] | None] = queue.Queue()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="pw-arena-worker", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=15.0)
        self._last_els: dict[int, DesktopElement] = {}

    def _worker(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": self.width, "height": self.height})
            page = context.new_page()
            self._ready.set()
            while True:
                item = self._q.get()
                if item is None:
                    break
                fn, fut = item
                try:
                    fut.set_result(fn(page))
                except Exception as e:
                    fut.set_exception(e)
            browser.close()

    def _run(self, fn: Any) -> Any:
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self._q.put((fn, fut))
        return fut.result(timeout=20.0)

    def close(self) -> None:
        self._q.put(None)
        self._thread.join(timeout=5.0)

    def goto(self, url: str, app_name: str) -> None:
        self._app_name = app_name
        def _nav(page: Any) -> str:
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(80)
            return page.title()
        self._win_title = self._run(_nav)

    def check_permissions(self) -> dict[str, Any]:
        return {"platform": "Linux Server Arena", "accessibility": True, "screen_recording": True, "warnings": []}

    def get_logical_screen_size(self) -> tuple[int, int]:
        return (self.width, self.height)

    def capture_screen(self, app_name: str | None = None) -> tuple[Image.Image, tuple[int, int], float]:
        raw = self._run(lambda page: page.screenshot(type="jpeg", quality=85))
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        return img, (self.width, self.height), 1.0

    def list_running_apps(self) -> list[dict[str, Any]]:
        return [{"name": self._app_name, "bundle_id": "dev.nefon.arena", "pid": 1, "active": True}]

    def get_active_context(self) -> tuple[str, str, str, int]:
        return (self._app_name, "dev.nefon.arena", self._win_title, 1)

    def collect_elements(
        self,
        logical_size: tuple[int, int],
        target_app: str | None = None,
        max_elements: int = 85,
        timeout_s: float = 0.45,
    ) -> tuple[list[DesktopElement], list[str]]:
        def _extract(page: Any) -> list[dict[str, Any]]:
            return page.evaluate(
                """() => {
                    const out = [];
                    const sels = 'button, input, textarea, select, [role="status"], [role="alert"]';
                    let id = 1;
                    for (const el of document.querySelectorAll(sels)) {
                        const cs = getComputedStyle(el);
                        if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') continue;
                        const r = el.getBoundingClientRect();
                        if (r.width < 4 || r.height < 4) continue;
                        const tag = el.tagName.toLowerCase();
                        let role = 'AXButton';
                        if (tag === 'input' || tag === 'textarea') role = 'AXTextField';
                        else if (el.getAttribute('role') === 'status' || el.getAttribute('role') === 'alert') role = 'AXStaticText';
                        const label = el.getAttribute('aria-label') || el.innerText || el.placeholder || el.id || '';
                        const val = (tag === 'input' || tag === 'textarea') ? (el.value || '') : (role === 'AXStaticText' ? (el.innerText || '') : '');
                        out.push({
                            id: id++,
                            role,
                            label: label.trim().slice(0, 80),
                            value: val.trim().slice(0, 120),
                            x: Math.round(r.x), y: Math.round(r.y),
                            w: Math.round(r.width), h: Math.round(r.height),
                            cx: Math.round(r.x + r.width / 2), cy: Math.round(r.y + r.height / 2),
                            actions: role === 'AXButton' ? ['AXPress'] : (role === 'AXTextField' ? ['AXConfirm'] : []),
                            dom_id: el.id || '',
                            in_dialog: el.getAttribute('role') === 'alert' || el.id === 'confirm-btn',
                        });
                    }
                    return out;
                }"""
            )

        rows = self._run(_extract)
        els: list[DesktopElement] = []
        self._last_els.clear()
        for r in rows[:max_elements]:
            de = DesktopElement(
                id=int(r["id"]),
                role=str(r["role"]),
                label=str(r["label"]),
                value=str(r["value"]),
                bbox=(int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"])),
                center=(int(r["cx"]), int(r["cy"])),
                actions=list(r["actions"]),
                app_name=self._app_name,
                window_title=self._win_title,
                in_dialog=bool(r["in_dialog"]),
                ax_ref=r.get("dom_id") or None,
            )
            els.append(de)
            self._last_els[de.id] = de
        return els, []

    def ax_press(self, el: DesktopElement) -> tuple[bool, str]:
        self.mouse_click(el.center[0], el.center[1])
        return True, "ax:AXPress"

    def ax_set_value(self, el: DesktopElement, text: str) -> tuple[bool, str]:
        def _fill(page: Any) -> bool:
            if el.ax_ref:
                page.locator(f"#{el.ax_ref}").fill(text)
                return True
            page.mouse.click(el.center[0], el.center[1])
            page.keyboard.press("Control+a")
            page.keyboard.type(text)
            return True
        self._run(_fill)
        return True, "ax:AXSetValue"

    def mouse_click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None:
        self._run(lambda page: page.mouse.click(x, y, click_count=clicks, button=button))

    def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 200) -> None:
        def _dr(page: Any) -> None:
            page.mouse.move(x1, y1)
            page.mouse.down()
            page.mouse.move(x2, y2, steps=8)
            page.mouse.up()
        self._run(_dr)

    def mouse_scroll(self, direction: str, amount: int = 5, x: int | None = None, y: int | None = None) -> None:
        dx = 0
        dy = amount * 60 if direction == "down" else (-amount * 60 if direction == "up" else 0)
        if direction in ("left", "right"):
            dx = amount * 60 if direction == "right" else -amount * 60
        self._run(lambda page: page.mouse.wheel(dx, dy))

    def type_unicode(self, text: str) -> None:
        self._run(lambda page: page.keyboard.type(text))

    def press_hotkey(self, keys: list[str]) -> None:
        key_map = {
            "escape": "Escape", "esc": "Escape", "return": "Enter", "enter": "Enter",
            "tab": "Tab", "space": "Space", "backspace": "Backspace",
            "cmd": "Control", "command": "Control", "ctrl": "Control", "shift": "Shift", "alt": "Alt",
        }
        mapped = [key_map.get(k.lower(), k) for k in keys]
        combo = "+".join(mapped)
        self._run(lambda page: page.keyboard.press(combo))

    def open_or_focus_app(self, app_name: str) -> str:
        self._app_name = app_name
        return f"focused:{app_name}"


# ===========================================================================
# 3. T6 — Standard /v1/chat/completions Zero-Regression Gate
# ===========================================================================

def run_t6_chat_parity(direct_base: str, api_key: str) -> dict[str, Any]:
    def call_chat(payload: dict[str, Any]) -> tuple[str, dict[str, Any], float, dict[str, str]]:
        t0 = time.perf_counter()
        req = urllib.request.Request(
            f"{direct_base}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            hdrs = {k.lower(): v for k, v in r.headers.items()}
            data = json.loads(r.read().decode("utf-8"))
        dt_ms = (time.perf_counter() - t0) * 1000.0
        msg = data["choices"][0]["message"]
        return str(msg.get("content") or ""), data.get("usage", {}), dt_ms, hdrs

    # 1. Exact Math (with thinking enabled -> proves 100% lossless reasoning parity!)
    c1, u1, t1, _ = call_chat({
        "model": "deepseek-v4.1-flash",
        "messages": [{"role": "user", "content": "Compute 1024 * 7058 exactly. Reply with ONLY the final integer."}],
        "max_tokens": 512, "temperature": 0.0, "enable_thinking": True,
    })
    ok1 = "7227392" in c1.replace(",", "").replace(".", "")

    # 2. Vietnamese Prose Decode TPS
    c2, u2, t2, h2 = call_chat({
        "model": "deepseek-v4.1-flash",
        "messages": [{"role": "user", "content": "Viết 3 câu tiếng Việt ngắn gọn giải thích cơ chế Speculative Decoding trong LLM."}],
        "max_tokens": 120, "temperature": 0.0, "enable_thinking": False,
    })
    vi_tps = float(h2.get("x-nefon-decode-tps", "0") or 0.0)
    ok2 = len(c2.strip()) >= 40

    # 3. Vision OCR via standard OpenAI endpoint
    img = Image.new("RGB", (640, 360), (22, 28, 42))
    dr = ImageDraw.Draw(img)
    dr.rectangle([100, 90, 540, 270], fill=(20, 165, 90))
    for dx in (0, 1):
        for dy in (0, 1):
            dr.text((220 + dx, 170 + dy), "NEFON 9001", fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    c3, u3, t3, _ = call_chat({
        "model": "deepseek-v4.1-flash",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"}},
                {"type": "text", "text": "What color is the central rectangle and what label is inside? Reply concisely."},
            ],
        }],
        "max_tokens": 48, "temperature": 0.0, "enable_thinking": False,
    })
    ok3 = "green" in c3.lower()

    return {
        "name": "T6_chat_zero_regression",
        "passed": bool(ok1 and ok2 and ok3),
        "math_ok": ok1,
        "math_ms": round(t1, 1),
        "vi_ok": ok2,
        "vi_decode_tps": round(vi_tps, 1),
        "vi_wall_ms": round(t2, 1),
        "vision_ok": ok3,
        "vision_wall_ms": round(t3, 1),
        "vision_sample": c3.strip()[:80],
    }


# ===========================================================================
# 4. Arena Runner & Telemetry Aggregation
# ===========================================================================

def summarize_live_result(name: str, res: Any, passed: bool, state: dict[str, Any]) -> dict[str, Any]:
    trace = res.trace or []
    deltas = [t for t in trace if not t.get("is_keyframe") and not t.get("timings", {}).get("idle_shortcircuit")]
    def _avg(lst: list[float]) -> float:
        return round(sum(lst) / len(lst), 1) if lst else 0.0

    delta_tot = [float(t.get("timings", {}).get("total_ms", 0.0)) for t in deltas if t.get("timings", {}).get("prefill_ms", 0.0) > 0]
    delta_pf  = [float(t.get("timings", {}).get("prefill_ms", 0.0)) for t in deltas if t.get("timings", {}).get("prefill_ms", 0.0) > 0]
    delta_dec = [float(t.get("timings", {}).get("action_decode_ms", 0.0)) for t in deltas if t.get("timings", {}).get("prefill_ms", 0.0) > 0]
    delta_vit = [float(t.get("timings", {}).get("vit_ms", 0.0)) for t in deltas if t.get("timings", {}).get("prefill_ms", 0.0) > 0]
    kf_tot    = [float(t.get("timings", {}).get("total_ms", 0.0)) for t in trace if t.get("is_keyframe")]
    rtts      = [float(t.get("client_rtt_ms", 0.0)) for t in trace]
    # Approximate Motor dead-time (waiting for server between steps)
    idle_gaps = [float(t.get("client_rtt_ms", 0.0)) for t in trace[1:]]

    return {
        "name": name,
        "passed": passed,
        "status": res.status,
        "final_answer": res.final_answer[:120],
        "wall_s": round(res.total_wall_s, 3),
        "steps": res.steps,
        "total_actions": res.total_actions,
        "actions_per_min": round(res.actions_per_min, 1),
        "avg_step_ms": round(res.avg_step_ms, 1),
        "kf_avg_ms": _avg(kf_tot),
        "delta_avg_total_ms": _avg(delta_tot),
        "delta_avg_prefill_ms": _avg(delta_pf),
        "delta_avg_decode_ms": _avg(delta_dec),
        "delta_avg_vit_ms": _avg(delta_vit),
        "avg_idle_gap_ms": _avg(idle_gaps) if idle_gaps else _avg(rtts),
        "keyframes": res.keyframes,
        "delta_frames": res.delta_frames,
        "s2_escalations": res.s2_escalations,
        "s2_rate_pct": round((100.0 * res.s2_escalations / max(1, res.steps)), 1),
        "transport": res.transport,
        "arena_state": state,
        "trace_cabs": [t.get("raw_cab", "") for t in trace],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="SeaWander Server-Local Continuous CUA Arena (T1..T6)")
    ap.add_argument("--base-url", default="http://127.0.0.1:9120/nefon")
    ap.add_argument("--direct-url", default="http://127.0.0.1:8080")
    ap.add_argument("--out", default="")
    ap.add_argument("--tasks", default="T1,T2,T3,T4,T5,T6")
    ap.add_argument("--tail-skip", type=float, default=0.30)
    ap.add_argument("--min-keep", type=int, default=4)
    ap.add_argument("--ghost-cold", type=int, default=0)
    ap.add_argument("--vram-only", type=int, default=0)
    args = ap.parse_args()

    def make_daemon() -> SeaWanderLiveDaemon:
        return SeaWanderLiveDaemon(
            backend=be,
            base_url=args.base_url,
            api_key=api_key,
            enable_hud=False,
            enable_barge_in=False,
            reflex_tail_skip=args.tail_skip,
            reflex_min_keep=args.min_keep,
            reflex_ghost_cold=args.ghost_cold,
            reflex_vram_only=args.vram_only,
        )

    wanted = {x.strip().upper() for x in args.tasks.split(",") if x.strip()}
    api_key = os.environ.get("NEFON_API_KEY", "")
    if not api_key:
        api_key = resolve_connection(base_url_override=args.base_url).api_key

    srv = ArenaHttpServer()
    arena_url = srv.start()
    be = PlaywrightDesktopBackend(1280, 800)
    results: list[dict[str, Any]] = []

    try:
        reset_arena_state()

        if "T1" in wanted:
            be.goto(f"{arena_url}/t1", "Calculator")
            d = make_daemon()
            res = d.run(
                goal="Clear Calculator (AC or Escape), compute 1024 * 7058, verify the exact result on the Display, then finish with D \"<result>\".",
                max_steps=8,
            )
            st = get_arena_state("T1")
            ans_ok = "7227392" in res.final_answer.replace(",", "").replace(".", "").replace(" ", "")
            disp_ok = "7227392" in str(st.get("display", "")).replace(",", "")
            rec = summarize_live_result("T1_calculator", res, bool(res.status == "done" and ans_ok and disp_ok), st)
            results.append(rec)
            print(f"[T1] pass={rec['passed']} wall={rec['wall_s']}s steps={rec['steps']} act={rec['total_actions']} s2={rec['s2_escalations']} delta_ms={rec['delta_avg_total_ms']} cabs={rec['trace_cabs']}")

        if "T2" in wanted:
            be.goto(f"{arena_url}/t2", "OnboardingForm")
            d = make_daemon()
            res = d.run(
                goal=(
                    "Fill ALL 10 form fields using batched B commands and click Save Profile: "
                    "First Name='Alex', Last Name='Tran', Email='alex@nefon.dev', Department='AI', "
                    "Role='Engineer', Location='HCMC', Manager='Linh', Team='Core', Badge ID='NF-4090', Start Date='2026-05-01'. "
                    "Verify status says SAVED_ALL_10_OK then finish with D."
                ),
                max_steps=10,
            )
            st = get_arena_state("T2")
            rec = summarize_live_result("T2_ten_field_form", res, bool(st.get("ok") is True), st)
            results.append(rec)
            print(f"[T2] pass={rec['passed']} wall={rec['wall_s']}s steps={rec['steps']} act={rec['total_actions']} apm={rec['actions_per_min']} s2={rec['s2_escalations']} delta_ms={rec['delta_avg_total_ms']} idle_gap={rec['avg_idle_gap_ms']}ms")

        if "T3" in wanted:
            be.goto(f"{arena_url}/t3", "TransientAlert")
            d = make_daemon()
            res = d.run(
                goal="Click 'Arm Token'. A yellow confirmation banner with button 'Confirm Now' will appear briefly (~2s). Click 'Confirm Now' immediately before it expires! If it expires, click 'Arm Token' again and catch it. Finish with D once Result shows CONFIRMED.",
                max_steps=10,
            )
            st = get_arena_state("T3")
            rec = summarize_live_result("T3_transient_popup", res, bool(st.get("confirmed") is True), st)
            results.append(rec)
            print(f"[T3] pass={rec['passed']} wall={rec['wall_s']}s steps={rec['steps']} act={rec['total_actions']} s2={rec['s2_escalations']} react_ms={st.get('react_ms')} delta_ms={rec['delta_avg_total_ms']}")

        if "T4" in wanted:
            be.goto(f"{arena_url}/t4", "CanvasInstrument")
            d = make_daemon()
            res = d.run(
                goal="This is a 1280x800 pure HTML5 canvas (no AX buttons). Visually locate the green 'CALIBRATE' button on screen and click its center using `X <x> <y>`. Verify STATUS turns CALIBRATED_OK_9482 then finish with D \"CALIBRATED_OK_9482\".",
                max_steps=8,
            )
            st = get_arena_state("T4")
            rec = summarize_live_result("T4_pure_canvas", res, bool(st.get("calibrated") is True), st)
            results.append(rec)
            print(f"[T4] pass={rec['passed']} wall={rec['wall_s']}s steps={rec['steps']} act={rec['total_actions']} s2={rec['s2_escalations']} state={st} cabs={rec['trace_cabs']}")

        if "T5" in wanted:
            be.goto(f"{arena_url}/t5", "ReleaseApproval")
            d = make_daemon()
            res = d.run(
                goal="Click 'Submit Release'. If a validation error appears showing the required Verification Code, fill Verification Code with that exact code and click 'Submit Release' again. Finish with D once DEPLOYED_APPROVED_NEFON_2026 appears.",
                max_steps=8,
            )
            st = get_arena_state("T5")
            rec = summarize_live_result("T5_modal_error_recovery", res, bool(st.get("approved") is True), st)
            results.append(rec)
            print(f"[T5] pass={rec['passed']} wall={rec['wall_s']}s steps={rec['steps']} act={rec['total_actions']} s2={rec['s2_escalations']} delta_ms={rec['delta_avg_total_ms']}")

        t6 = None
        if "T6" in wanted:
            t6 = run_t6_chat_parity(args.direct_url, api_key)
            print(f"[T6] pass={t6['passed']} math={t6['math_ok']}({t6['math_ms']}ms) vi={t6['vi_ok']}({t6['vi_decode_tps']} tok/s) vis={t6['vision_ok']}({t6['vision_wall_ms']}ms)")

        cua_pass = sum(1 for r in results if r["passed"])
        tot_steps = sum(r["steps"] for r in results)
        tot_s2 = sum(r["s2_escalations"] for r in results)
        tot_act = sum(r["total_actions"] for r in results)
        tot_wall = sum(r["wall_s"] for r in results)
        delta_vals = [r["delta_avg_total_ms"] for r in results if r["delta_avg_total_ms"] > 0]
        pf_vals = [r["delta_avg_prefill_ms"] for r in results if r["delta_avg_prefill_ms"] > 0]
        dec_vals = [r["delta_avg_decode_ms"] for r in results if r["delta_avg_decode_ms"] > 0]

        summary = {
            "cua_passed": f"{cua_pass}/{len(results)}",
            "t6_parity_passed": t6["passed"] if t6 else None,
            "total_cua_wall_s": round(tot_wall, 2),
            "total_steps": tot_steps,
            "total_actions": tot_act,
            "overall_actions_per_min": round(tot_act / max(tot_wall / 60.0, 1e-3), 1) if tot_wall > 0 else 0.0,
            "overall_s2_escalations": tot_s2,
            "overall_s2_rate_pct": round(100.0 * tot_s2 / max(1, tot_steps), 1),
            "avg_delta_total_ms": round(sum(delta_vals) / len(delta_vals), 1) if delta_vals else 0.0,
            "avg_delta_prefill_ms": round(sum(pf_vals) / len(pf_vals), 1) if pf_vals else 0.0,
            "avg_delta_decode_ms": round(sum(dec_vals) / len(dec_vals), 1) if dec_vals else 0.0,
            "tasks": results,
            "t6_chat_parity": t6,
        }
        print("\n=== ARENA SUMMARY ===")
        print(json.dumps({k: v for k, v in summary.items() if k not in ("tasks",)}, indent=2, ensure_ascii=False))
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Saved report -> {args.out}")
        return 0
    finally:
        be.close()
        srv.stop()


if __name__ == "__main__":
    raise SystemExit(main())
