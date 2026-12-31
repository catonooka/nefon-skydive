#!/usr/bin/env python3
"""Zero-dependency MCP stdio server for SeaWander (Dual-Mode macOS Desktop + Web Browser CUA).

Plugs directly into DeepSeek Harness (`dsh` via @deepseek-ai/dsh-mcp-manager/server & dsh-mcp-client), Claude Code, Cursor, etc.

Exposes TWO tightly integrated CUA capabilities powered by your local/remote Nefon DeepSeek-V4.1-Flash:
  1) Native macOS Desktop Control:
     - `desktop_apps`      — list open macOS apps & check Accessibility / Screen Recording permissions
     - `desktop_observe`   — Retina-accurate screen capture + native AXUIElement Set-of-Mark screenshot
     - `desktop_act`       — batched Background AXPress + Quartz CGEvent click/type/hotkey/scroll/drag
     - `desktop_run_task`  — autonomous Two-Brain S1/S2 macOS desktop agent with Safety Gate
  2) Web Browser Engine (16/16 = 100%, Shadow DOM + Iframe + Canvas + Multi-Tab):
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

from seawander.agent_loop import AgentConfig, SeaWanderAgent
from seawander.blender_agent import SeaWanderBlenderAgent
from seawander.blender_session import SeaWanderBlenderSession
from seawander.browser_session import Observation, SeaWanderBrowserSession
from seawander.desktop_agent import SeaWanderDesktopAgent
from seawander.desktop_session import DesktopBackend, DesktopObservation, SeaWanderDesktopSession


SERVER_INFO = {"name": "seawander", "version": "0.6.0"}
PROTOCOL_VERSION = "2025-03-26"

SERVER_INSTRUCTIONS = (
    "You have access to `seawander` — a high-speed tri-mode Computer-Use Agent (CUA) engine combining:\n"
    "1) **Native macOS Desktop Control:**\n"
    "   - **`desktop_run_task` (PREFERRED for any 2+ step macOS workflow!):** Delegates the entire UI workflow "
    "(open app, click, type, verify) in ONE tool call to SeaWander's ultra-fast internal Two-Brain S1/S2 vision loop "
    "(3–5x faster than calling observe/act turn-by-turn, even when your main chat is on High/Max effort!).\n"
    "   - `desktop_apps`, `desktop_observe`, `desktop_act`: Low-level single-step tools with Retina Set-of-Mark "
    "badges `[1], [2]...`, Background `AXPress` (no mouse hijack), and Safety Gate on destructive actions.\n"
    "2) **Web Browser Automation (Playwright, Shadow DOM + Iframe + Canvas + Multi-Tab):**\n"
    "   - **`run_task` (PREFERRED for any multi-step web task!):** Delegates navigation, clicking, form-filling, "
    "pagination, Shadow DOM, iframes, canvas clicks, multi-tab flows, and completion validation in ONE fast tool call.\n"
    "   - `navigate`, `observe`, `act`, `extract`, `close`: Low-level single-step browser controls when you only need a single page read.\n"
    "3) **Blender 3D Modeling, Rigging & Animation (`blender_run_task`, `blender_exec`, `blender_render_views`, `blender_status`):**\n"
    "   - **`blender_run_task` (PREFERRED for image-to-3D character modeling + rigging + animation!):** Runs SeaWander's "
    "closed-loop visual self-critique workflow in real Blender 4.2+ (builds 3D mesh, toon shaders, outlines, armature rig, "
    "keyframes animation, renders 4-angle comparison plates against the reference image, iteratively fixes visual defects, "
    "and compiles an animated H.264 MP4 + `.blend` file!).\n"
    "   - Works both headlessly on CPU Cycles (zero GPU VRAM impact) and live inside macOS/Linux Blender GUI via the SeaWander Live Bridge add-on.\n"
    "PERFORMANCE RULE: Whenever a user asks to operate an app, browse across 2+ UI steps, or model/animate in Blender, ALWAYS "
    "prefer ONE `desktop_run_task`, ONE `run_task`, or ONE `blender_run_task` call instead of chaining slow turn-by-turn calls."
)


TOOLS = [
    # ---- Native macOS Desktop ----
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
            "Execute 1 to 8 batched macOS desktop actions with Background Mode (AXPress/AXSetValue without "
            "hijacking the mouse where supported), Quartz CGEvent self-healing fallback, Unicode/Vietnamese typing, "
            "and Safety Gate. Supported actions: open_app(app), focus_app(app), click(id, clicks?, button?, mode?), "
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
            "Run an autonomous SeaWander Two-Brain macOS Desktop workflow using Nefon DeepSeek-V4.1-Flash "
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
    # ---- Web Browser Engine (Playwright) ----
    {
        "name": "navigate",
        "description": "Open a URL in the SeaWander Playwright browser and return an annotated Set-of-Mark screenshot + compact interactive DOM tree (piercing Shadow DOM & same-origin iframes).",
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
        "description": "Run an autonomous SeaWander Two-Brain web browser workflow from url to achieve goal, with automatic modal handling, Shadow/Iframe/Canvas grounding, loop recovery, and Validator verification.",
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
        "description": "Close the active SeaWander Playwright browser session and free resources.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    # ---- Blender 3D Modeling, Rigging & Animation Engine ----
    {
        "name": "blender_status",
        "description": "Inspect installed Blender version, CPU render threads, ffmpeg availability, live GUI bridge status, and active .blend scene.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "blender_exec",
        "description": "Execute a Blender 4.x Python (`bpy`) script in the active `.blend` workspace (or live Blender GUI bridge) and return structured scene geometry/rig/animation telemetry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Blender Python (`bpy`) source code to execute."},
                "reset_scene": {"type": "boolean", "description": "Start from a fresh empty scene before running (default false)."},
                "reference_image": {"type": "string", "description": "Optional path to a 2D reference image to embed as a Blender reference plane."},
                "work_dir": {"type": "string", "description": "Optional output directory for scene.blend and renders."},
            },
            "required": ["code"],
        },
    },
    {
        "name": "blender_render_views",
        "description": "Render a 4-angle studio diagnostic plate (Front + optional Reference Image side-by-side, 3/4 Hero, Side, Back) via CPU Cycles and return the composite image block + geometry summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference_image": {"type": "string", "description": "Optional path to target reference image placed beside 3D views."},
                "tag": {"type": "string", "description": "Label tag for saved render plate (default 'check')."},
                "resolution": {"type": "integer", "description": "Per-view render resolution (default 512)."},
                "samples": {"type": "integer", "description": "CPU Cycles samples (default 16)."},
                "frame": {"type": "integer", "description": "Optional animation frame number to render."},
                "work_dir": {"type": "string", "description": "Optional Blender workspace directory."},
            },
        },
    },
    {
        "name": "blender_run_task",
        "description": (
            "Run SeaWander's autonomous Image-to-3D + Rigging + Animation + Multi-Round Visual Self-Critique loop in real Blender 4.2+. "
            "Analyzes the reference image with Vision, models & toon-shades the character, rigs an Armature, animates it, "
            "audits multi-angle renders iteratively to fix defects, and outputs scene.blend + diagnostic plates + animated MP4!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference_image": {"type": "string", "description": "Absolute path to the 2D anime/character reference image."},
                "goal": {"type": "string", "description": "Natural-language 3D modeling, rigging, and animation instructions."},
                "work_dir": {"type": "string", "description": "Output directory for scene.blend, plates, and MP4."},
                "max_rounds": {"type": "integer", "description": "Max visual self-critique rounds (default 3)."},
                "render_mp4": {"type": "boolean", "description": "Render final H.264 MP4 animation (default true)."},
                "mp4_frames": {"type": "integer", "description": "Number of animation frames for MP4 (default 72)."},
            },
            "required": ["reference_image"],
        },
    },
]


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off")


class SeaWanderMcpServer:
    def __init__(self, desktop_backend: DesktopBackend | None = None) -> None:
        art_dir = os.environ.get("SEAWANDER_ARTIFACT_DIR") or os.environ.get("SKYDIVE_ARTIFACT_DIR") or None
        self.session = SeaWanderBrowserSession(
            viewport=(1280, 800),
            headless=_env_flag("SEAWANDER_HEADLESS", _env_flag("SKYDIVE_HEADLESS", True)),
            artifact_dir=art_dir,
        )
        self.desktop = SeaWanderDesktopSession(
            backend=desktop_backend,
            artifact_dir=art_dir,
            background_mode=_env_flag("SEAWANDER_BACKGROUND_MODE", _env_flag("SKYDIVE_BACKGROUND_MODE", True)),
            safe_mode=_env_flag("SEAWANDER_SAFE_MODE", _env_flag("SKYDIVE_SAFE_MODE", True)),
        )
        self.blender = SeaWanderBlenderSession(
            work_dir=os.environ.get("SEAWANDER_BLENDER_DIR") or str(Path.home() / ".seawander" / "blender"),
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
                # Dynamically resolves single endpoint & key straight from ~/.dsh on every call!
                cfg = AgentConfig(max_steps=int(args.get("max_steps") or 14))
                agent = SeaWanderDesktopAgent(self.desktop, cfg)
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
                # Dynamically resolves single endpoint & key straight from ~/.dsh on every call!
                cfg = AgentConfig(max_steps=int(args.get("max_steps") or 14))
                agent = SeaWanderAgent(self.session, cfg)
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
                return [{"type": "text", "text": "SeaWander browser session closed."}], False

            # ---- Blender 3D Engine tools ----
            if name == "blender_status":
                return [{"type": "text", "text": json.dumps(self.blender.check_status(), ensure_ascii=False, indent=2)}], False

            if name == "blender_exec":
                sess = SeaWanderBlenderSession(work_dir=args["work_dir"]) if args.get("work_dir") else self.blender
                res_b = sess.exec_script(
                    str(args["code"]),
                    reset_scene=bool(args.get("reset_scene", False)),
                    reference_image=args.get("reference_image") or None,
                )
                return [{"type": "text", "text": json.dumps(res_b.__dict__, ensure_ascii=False, indent=2)}], not res_b.ok

            if name == "blender_render_views":
                sess = SeaWanderBlenderSession(work_dir=args["work_dir"]) if args.get("work_dir") else self.blender
                rend = sess.render_views(
                    tag=str(args.get("tag") or "check"),
                    reference_image=args.get("reference_image") or None,
                    resolution=int(args.get("resolution") or 512),
                    samples=int(args.get("samples") or 16),
                    frame=int(args["frame"]) if args.get("frame") is not None else None,
                )
                if not rend.ok:
                    return [{"type": "text", "text": f"Render error: {rend.error}"}], True
                return [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "ok": True,
                                "wall_s": rend.wall_s,
                                "composite_path": rend.composite_path,
                                "views": rend.view_paths,
                                "summary": rend.summary,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                    },
                    {"type": "image", "data": rend.composite_b64, "mimeType": rend.composite_mime},
                ], False

            if name == "blender_run_task":
                sess = SeaWanderBlenderSession(work_dir=args["work_dir"]) if args.get("work_dir") else self.blender
                agent_b = SeaWanderBlenderAgent(sess)
                res_bt = agent_b.run(
                    reference_image=str(args["reference_image"]),
                    goal=str(args.get("goal") or "Model, toon-shade, rig, and animate this anime character faithfully in Blender 4.2."),
                    max_rounds=int(args.get("max_rounds") or 3),
                    render_mp4=bool(args.get("render_mp4", True)),
                    mp4_frames=int(args.get("mp4_frames") or 72),
                    verbose=False,
                )
                blocks_b: list[dict[str, Any]] = [
                    {"type": "text", "text": json.dumps(res_bt.to_dict(), ensure_ascii=False, indent=2)}
                ]
                if res_bt.final_plate_path and Path(res_bt.final_plate_path).exists():
                    import base64 as _b64
                    blocks_b.append(
                        {
                            "type": "image",
                            "data": _b64.b64encode(Path(res_bt.final_plate_path).read_bytes()).decode("ascii"),
                            "mimeType": "image/jpeg",
                        }
                    )
                return blocks_b, not res_bt.ok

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
    SeaWanderMcpServer().serve_stdio()


if __name__ == "__main__":
    main()
