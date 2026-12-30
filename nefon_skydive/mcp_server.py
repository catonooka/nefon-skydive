#!/usr/bin/env python3
"""Zero-dependency MCP stdio server for nefon-skydive (Dual-Mode Desktop + Web CUA).

Plugs directly into DeepSeek Harness (`dsh` via @deepseek-ai/dsh-mcp-client), Claude Code, Cursor, etc.

Exposes TWO tightly integrated CUA capabilities powered by your local/remote Nefon DeepSeek-V4.1-Flash:
  1) Native macOS Desktop Control (OpenAI Skydive / Freefall / OpenSky style):
     - `desktop_apps`      — list open macOS apps & check Accessibility / Screen Recording permissions
     - `desktop_observe`   — Retina-accurate screen capture + native AXUIElement Set-of-Mark screenshot
     - `desktop_act`       — batched Freefall background AXPress + Quartz CGEvent click/type/hotkey/scroll/drag
     - `desktop_run_task`  — autonomous Two-Brain S1/S2 macOS desktop agent with Safety Gate
  2) Skyvern 2.0 Web Browser Engine (16/16 = 100%, Shadow DOM + Iframe + Canvas + Multi-Tab):
     - `navigate`, `observe`, `act`, `extract`, `run_task`, `close`
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any

# Ensure package import works whether launched via script path or module
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nefon_skydive.agent_loop import AgentConfig, SkydiveAgent
from nefon_skydive.browser_session import Observation, SkydiveBrowserSession
from nefon_skydive.desktop_agent import SkydiveDesktopAgent
from nefon_skydive.desktop_session import DesktopBackend, DesktopObservation, SkydiveDesktopSession


SERVER_INFO = {"name": "nefon-skydive", "version": "0.2.0"}
PROTOCOL_VERSION = "2025-03-26"

SERVER_INSTRUCTIONS = (
    "You have access to `skydive` — a dual-mode Computer-Use Agent (CUA) plugin combining:\n"
    "1) **macOS Desktop Control (OpenAI Skydive / Freefall style):**\n"
    "   - `desktop_apps` to inspect running macOS apps & permissions.\n"
    "   - `desktop_observe` to capture the live macOS screen with numbered Set-of-Mark badges `[1], [2]...` "
    "from the native Accessibility Tree (or pink logical coordinate grid when needed).\n"
    "   - `desktop_act` to execute 1..8 batched desktop actions (`open_app`, `focus_app`, `click`, `click_xy`, "
    "`fill`, `type`, `hotkey`, `scroll`, `drag`, `wait`). Uses zero-mouse-hijack Background `AXPress` when "
    "supported and enforces a Safety Gate on destructive actions (delete/pay/format).\n"
    "   - `desktop_run_task` to delegate a multi-step macOS desktop workflow to the fast Two-Brain S1/S2 loop.\n"
    "2) **Skyvern 2.0 Web Browser Automation (Playwright, Shadow DOM + Iframe + Canvas + Multi-Tab):**\n"
    "   - `navigate`, `observe`, `act`, `extract`, `close` for step-by-step web control.\n"
    "   - `run_task` for autonomous multi-step web workflows (forms, pagination, modals, Shadow DOM, iframes, canvas).\n"
    "Choose Desktop tools when operating native macOS apps (Finder, Chrome, Safari, Slack, VS Code, Notes, Settings, "
    "Terminal) or when the user asks to control their computer screen; choose Web tools when a clean isolated/CDP "
    "browser session is faster or when running on Linux."
)


TOOLS = [
    # ---- Native macOS Desktop (OpenAI Skydive / Freefall / OpenSky) ----
    {
        "name": "desktop_apps",
        "description": "List open GUI applications on macOS (marking the active frontmost app) and check macOS Accessibility & Screen Recording permissions.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "desktop_observe",
        "description": (
            "Capture the current macOS desktop screen with Retina-accurate numbered Set-of-Mark badges [1], [2]... "
            "extracted from the native Accessibility Tree (AXUIElement), plus active app/window/dialog info. "
            "Automatically overlays a logical coordinate grid if an app exposes sparse Accessibility elements."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_app": {"type": "string", "description": "Optional app name to inspect its Accessibility tree (defaults to frontmost app)."},
                "show_marks": {"type": "boolean", "description": "Draw Set-of-Mark badges (default true)."},
                "force_grid": {"type": "boolean", "description": "Always overlay the pink logical coordinate grid (default false)."},
            },
        },
    },
    {
        "name": "desktop_act",
        "description": (
            "Execute 1 to 8 batched macOS desktop actions with Freefall Background Mode (AXPress/AXSetValue without "
            "hijacking the mouse where supported), Quartz CGEvent self-healing fallback, Unicode/Vietnamese typing, "
            "and OpenSky Safety Gate. Supported actions: open_app(app), focus_app(app), click(id, clicks?, button?, mode?), "
            "click_xy(x, y, clicks?, button?), fill(id, text, press_enter?, clear_first?), type(text, press_enter?), "
            "hotkey(keys), scroll(direction, amount?, x?, y?), drag(x1, y1, x2, y2, duration_ms?), wait(ms)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "actions": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 8,
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {
                                "type": "string",
                                "enum": [
                                    "click", "click_xy", "fill", "type", "hotkey",
                                    "scroll", "drag", "open_app", "focus_app", "wait",
                                ],
                            },
                            "id": {"type": "integer"},
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "x1": {"type": "number"},
                            "y1": {"type": "number"},
                            "x2": {"type": "number"},
                            "y2": {"type": "number"},
                            "clicks": {"type": "integer"},
                            "button": {"type": "string", "enum": ["left", "right"]},
                            "mode": {"type": "string", "enum": ["auto", "ax", "mouse"]},
                            "text": {"type": "string"},
                            "clear_first": {"type": "boolean"},
                            "press_enter": {"type": "boolean"},
                            "keys": {"type": "array", "items": {"type": "string"}},
                            "direction": {"type": "string", "enum": ["down", "up", "left", "right"]},
                            "amount": {"type": "integer"},
                            "app": {"type": "string"},
                            "duration_ms": {"type": "integer"},
                            "ms": {"type": "integer"},
                        },
                        "required": ["type"],
                    },
                },
                "allow_destructive": {
                    "type": "boolean",
                    "description": "Explicitly bypass Safety Gate for destructive buttons after user confirmation (default false).",
                },
            },
            "required": ["actions"],
        },
    },
    {
        "name": "desktop_run_task",
        "description": (
            "Run an autonomous OpenAI-Skydive-style Two-Brain macOS Desktop workflow using Nefon DeepSeek-V4.1-Flash "
            "(S1 Fast Actor ~409ms vision + S2 Deliberate Planner/Recovery/Validator) with Safety Gate protection."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Detailed desktop task objective."},
                "target_app": {"type": "string", "description": "Optional macOS app name to focus/open before starting (e.g. 'Safari', 'Notes', 'Finder', 'Google Chrome')."},
                "max_steps": {"type": "integer", "description": "Maximum steps (default 14)."},
                "allow_destructive": {"type": "boolean", "description": "Allow destructive clicks without pausing (default false)."},
            },
            "required": ["goal"],
        },
    },
    # ---- Skyvern 2.0 Web Browser Engine (Playwright) ----
    {
        "name": "navigate",
        "description": "Open a URL in the Skydive Playwright browser and return an annotated Set-of-Mark screenshot + compact interactive DOM tree (piercing Shadow DOM & same-origin iframes).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "HTTP(S) URL to navigate to."},
            },
            "required": ["url"],
        },
    },
    {
        "name": "observe",
        "description": "Re-capture the current browser page with Set-of-Mark bounding boxes (or clean screenshot when show_marks=false for fine OCR).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "show_marks": {"type": "boolean", "description": "Draw Set-of-Mark badges (default true)."},
            },
        },
    },
    {
        "name": "act",
        "description": (
            "Execute 1 to 8 sequential browser actions in a single batched call with 4-stage self-healing dispatch "
            "and dynamic settle wait. Returns exact DOM/pixel delta + updated Set-of-Mark screenshot. "
            "Supported action types: click(id), click_xy(x,y), fill(id,text,press_enter?), select(id,value), "
            "hover(id), scroll(direction,amount?), press(key), switch_tab(tab_index), navigate(url), back(), wait(ms)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "actions": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 8,
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {
                                "type": "string",
                                "enum": [
                                    "click", "click_xy", "fill", "select", "hover",
                                    "scroll", "press", "switch_tab", "navigate", "back", "wait",
                                ],
                            },
                            "id": {"type": "integer"},
                            "text": {"type": "string"},
                            "value": {"type": "string"},
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "direction": {"type": "string", "enum": ["down", "up", "left", "right"]},
                            "amount": {"type": "integer"},
                            "key": {"type": "string"},
                            "tab_index": {"type": "integer"},
                            "url": {"type": "string"},
                            "press_enter": {"type": "boolean"},
                            "ms": {"type": "integer"},
                        },
                        "required": ["type"],
                    },
                }
            },
            "required": ["actions"],
        },
    },
    {
        "name": "extract",
        "description": "Extract full readable text from the current browser page (including open Shadow DOM and same-origin iframes).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_chars": {"type": "integer", "description": "Character cap (default 8000)."},
            },
        },
    },
    {
        "name": "run_task",
        "description": "Run an autonomous Skyvern 2.0 + Skydive Two-Brain web browser workflow from url to achieve goal, with automatic modal handling, Shadow/Iframe/Canvas grounding, loop recovery, and Validator verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Starting URL."},
                "goal": {"type": "string", "description": "Detailed task objective and expected output."},
                "max_steps": {"type": "integer", "description": "Maximum steps (default 14)."},
            },
            "required": ["url", "goal"],
        },
    },
    {
        "name": "close",
        "description": "Close the active Skydive Playwright browser session and free resources.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off")


class SkydiveMcpServer:
    def __init__(self, desktop_backend: DesktopBackend | None = None) -> None:
        art_dir = os.environ.get("SKYDIVE_ARTIFACT_DIR") or None
        self.session = SkydiveBrowserSession(
            viewport=(1280, 800),
            headless=_env_flag("SKYDIVE_HEADLESS", True),
            artifact_dir=art_dir,
        )
        self.desktop = SkydiveDesktopSession(
            backend=desktop_backend,
            artifact_dir=art_dir,
            background_mode=_env_flag("SKYDIVE_BACKGROUND_MODE", True),
            safe_mode=_env_flag("SKYDIVE_SAFE_MODE", True),
        )

    def _obs_blocks(self, obs: Observation, prefix: str = "") -> list[dict[str, Any]]:
        txt = (prefix + "\n\n" if prefix else "") + obs.format_prompt_text()
        txt += f"\n\n[clocks: {json.dumps(obs.clocks.to_dict())}]"
        blocks: list[dict[str, Any]] = [
            {"type": "text", "text": txt},
            {"type": "image", "data": obs.screenshot_b64, "mimeType": obs.screenshot_mime},
        ]
        if obs.canvas_crop_b64:
            blocks.append({"type": "image", "data": obs.canvas_crop_b64, "mimeType": "image/png"})
        return blocks

    def _desktop_blocks(self, obs: DesktopObservation, prefix: str = "") -> list[dict[str, Any]]:
        txt = (prefix + "\n\n" if prefix else "") + obs.format_prompt_text()
        txt += f"\n\n[clocks: {json.dumps(obs.clocks.to_dict())}]"
        return [
            {"type": "text", "text": txt},
            {"type": "image", "data": obs.screenshot_b64, "mimeType": obs.screenshot_mime},
        ]

    def call_tool(self, name: str, args: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        try:
            # ---- Desktop tools ----
            if name == "desktop_apps":
                payload = {
                    "permissions": self.desktop.check_permissions(),
                    "running_apps": self.desktop.list_apps(),
                }
                return [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}], False

            if name == "desktop_observe":
                obs = self.desktop.observe(
                    show_marks=bool(args.get("show_marks", True)),
                    target_app=args.get("target_app") or None,
                    force_grid=bool(args.get("force_grid", False)),
                )
                return self._desktop_blocks(obs), False

            if name == "desktop_act":
                actions = args.get("actions") or []
                if not isinstance(actions, list) or not actions:
                    return [{"type": "text", "text": "Error: actions must be a non-empty array"}], True
                res, obs = self.desktop.act_batch(
                    actions,
                    allow_destructive=bool(args.get("allow_destructive", False)),
                )
                prefix = "DESKTOP ACTION RESULTS: " + json.dumps(res, ensure_ascii=False)
                is_blocked = any(r.get("blocked_by_safety_gate") for r in res)
                return self._desktop_blocks(obs, prefix=prefix), is_blocked

            if name == "desktop_run_task":
                cfg = AgentConfig(
                    base_url=os.environ.get("NEFON_BASE_URL", "http://127.0.0.1:8080"),
                    max_steps=int(args.get("max_steps") or 14),
                )
                agent = SkydiveDesktopAgent(self.desktop, cfg)
                res = agent.run(
                    goal=str(args["goal"]),
                    target_app=args.get("target_app") or None,
                    allow_destructive=bool(args.get("allow_destructive", False)),
                )
                blocks: list[dict[str, Any]] = [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "status": res.status,
                                "final_answer": res.final_answer,
                                "steps": res.steps,
                                "total_wall_s": round(res.total_wall_s, 2),
                                "s1_calls": res.s1_calls,
                                "s2_calls": res.s2_calls,
                                "validator_calls": res.validator_calls,
                                "active_app": res.active_app,
                                "active_window": res.active_window,
                                "memory": res.memory,
                                "error": res.error,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                    }
                ]
                if self.desktop._last_obs is not None:
                    blocks.append(
                        {
                            "type": "image",
                            "data": self.desktop._last_obs.screenshot_b64,
                            "mimeType": self.desktop._last_obs.screenshot_mime,
                        }
                    )
                return blocks, res.status == "error"

            # ---- Web Browser tools ----
            if name == "navigate":
                obs = self.session.navigate(str(args["url"]))
                return self._obs_blocks(obs), False

            if name == "observe":
                obs = self.session.observe(show_marks=bool(args.get("show_marks", True)))
                return self._obs_blocks(obs), False

            if name == "act":
                actions = args.get("actions") or []
                if not isinstance(actions, list) or not actions:
                    return [{"type": "text", "text": "Error: actions must be a non-empty array"}], True
                res, obs = self.session.act_batch(actions)
                prefix = "ACTION RESULTS: " + json.dumps(res, ensure_ascii=False)
                return self._obs_blocks(obs, prefix=prefix), False

            if name == "extract":
                self.session.start()
                cap = int(args.get("max_chars") or 8000)
                obs = self.session.observe(show_marks=False)
                full_txt = self.session.page.evaluate(
                    """() => {
                        const out = [];
                        const walk = (root) => {
                            const b = root.body || root;
                            if (b && b.innerText) out.push(b.innerText);
                            for (const el of root.querySelectorAll('*')) {
                                if (el.shadowRoot) out.push('[ShadowDOM]\\n' + (el.shadowRoot.textContent || ''));
                                if (el.tagName === 'IFRAME') {
                                    try { if (el.contentDocument && el.contentDocument.body) out.push('[Iframe]\\n' + el.contentDocument.body.innerText); } catch(_) {}
                                }
                            }
                        };
                        walk(document);
                        return out.join('\\n---\\n');
                    }"""
                )
                return [{"type": "text", "text": f"URL: {obs.url}\nTitle: {obs.title}\n\n{str(full_txt)[:cap]}"}], False

            if name == "run_task":
                cfg = AgentConfig(
                    base_url=os.environ.get("NEFON_BASE_URL", "http://127.0.0.1:8080"),
                    max_steps=int(args.get("max_steps") or 14),
                )
                agent = SkydiveAgent(self.session, cfg)
                res = agent.run(str(args["url"]), str(args["goal"]))
                blocks = [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "status": res.status,
                                "final_answer": res.final_answer,
                                "steps": res.steps,
                                "total_wall_s": round(res.total_wall_s, 2),
                                "s1_calls": res.s1_calls,
                                "s2_calls": res.s2_calls,
                                "validator_calls": res.validator_calls,
                                "downloads": res.downloads,
                                "memory": res.memory,
                                "final_url": res.url,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                    }
                ]
                if self.session._last_obs is not None:
                    blocks.append(
                        {
                            "type": "image",
                            "data": self.session._last_obs.screenshot_b64,
                            "mimeType": self.session._last_obs.screenshot_mime,
                        }
                    )
                return blocks, res.status == "error"

            if name == "close":
                self.session.close()
                return [{"type": "text", "text": "Skydive browser session closed."}], False

            return [{"type": "text", "text": f"Unknown tool: {name}"}], True
        except Exception as e:
            return [{"type": "text", "text": f"Tool error ({name}): {e}\n{traceback.format_exc()[-600:]}"}], True

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        mid = msg.get("id")
        params = msg.get("params") or {}

        if method == "initialize":
            req_ver = params.get("protocolVersion") or PROTOCOL_VERSION
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "protocolVersion": req_ver,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                    "instructions": SERVER_INSTRUCTIONS,
                },
            }

        if method in ("notifications/initialized", "notifications/cancelled"):
            return None

        if method == "ping":
            return {"jsonrpc": "2.0", "id": mid, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}

        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            content, is_err = self.call_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {"content": content, "isError": is_err},
            }

        if mid is not None:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return None

    def serve_stdio(self) -> None:
        try:
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                resp = self.handle_message(msg)
                if resp is not None:
                    sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                    sys.stdout.flush()
        finally:
            self.session.close()


def main() -> None:
    SkydiveMcpServer().serve_stdio()


if __name__ == "__main__":
    main()
