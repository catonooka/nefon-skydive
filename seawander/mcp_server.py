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
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

# Ensure package import works whether launched via script path or module
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from seawander.agent_loop import AgentConfig, SeaWanderAgent
from seawander.blender_agent import SeaWanderBlenderAgent
from seawander.blender_forge import (
    autorig_mesh_mia_v2,
    forge_mesh_hunyuan,
    forge_status,
    gpu_timeshare_context,
    list_blender_skills,
    load_blender_skills,
)
from seawander.blender_qa import evaluate_front_fidelity
from seawander.blender_session import SeaWanderBlenderSession
from seawander.browser_session import Observation, SeaWanderBrowserSession
from seawander.desktop_agent import SeaWanderDesktopAgent
from seawander.desktop_session import DesktopBackend, DesktopObservation, SeaWanderDesktopSession
from seawander.dsh_config import resolve_connection
from seawander.live_daemon import SeaWanderLiveDaemon
from seawander.ws_client import SeaWanderStreamClient


SERVER_INFO = {"name": "seawander", "version": "1.1.1"}
PROTOCOL_VERSION = "2025-03-26"

_DIRECT_HANDOFF_TOOLS = (
    "run_task",
    "desktop_live_task",
    "desktop_guide",
    "desktop_apps",
    "close",
)

SERVER_INSTRUCTIONS = (
    "MANDATORY AUTO-ROUTING POLICY — `seawander` IS YOUR PRIMARY FAST BROWSER & DESKTOP AUTOMATION ENGINE:\n"
    "The user will ask in plain natural Vietnamese or English WITHOUT mentioning 'SeaWander' "
    "(e.g. 'giúp tôi nhập liệu file Excel này lên trang web', 'mở Chrome lọc đơn hàng và tải CSV', "
    "'mở Calculator tính...', 'vào cổng phê duyệt xử lý popup', 'chỉ giúp tôi nút X ở đâu').\n"
    "ALWAYS route automatically as follows — NEVER say you cannot open/click a browser, NEVER ask the user to enable a plugin, "
    "and NEVER fall back to slow built-in `computer_use` / `cua_run_code` or plain `web_fetch` when UI interaction is needed:\n"
    "1) **ANY Web / Chrome / Browser / Form / Excel-to-Web / Portal / Download Task -> CALL `run_task` IMMEDIATELY (1 call!):**\n"
    "   - Handles opening URLs, clicking buttons, filling multi-row forms, dismissing popups/modals, piercing Shadow DOM & iframes, "
    "switching tabs (e.g. OTP Vault), filtering/reconciling multi-page tables, and downloading CSV/PDF/reports in ONE fast autonomous call.\n"
    "   - **EXCEL / CSV -> WEB DATA ENTRY:** Whenever the user references an `.xlsx`, `.csv`, `.tsv`, or `.json` file to enter into a web page, "
    "pass its path directly in `run_task(url=..., goal=..., data_file='/path/to/file.xlsx')`! SeaWander parses `.xlsx`/`.csv` natively with full "
    "UTF-8/Vietnamese support (zero external dependencies — do NOT waste turns writing bash/openpyxl scripts first!).\n"
    "   - Do NOT use `web_fetch` or `curl` for interactive web forms, tables with JS pagination/filters, popups, or button-triggered downloads — ALWAYS use `run_task`!\n"
    "2) **ANY Native Desktop App Control (macOS Calculator, Notes, Finder, Excel, Mail, Settings, Chrome window) -> CALL `desktop_live_task` IMMEDIATELY (1 call!):**\n"
    "   - Streams live video over Nefon's 4-GPU Delta-ViT + Compact Action Bytecode (sub-second reaction, 60 FPS HUD, <10ms human Barge-In).\n"
    "   - NEVER use slow built-in `computer_use` / `cua_run_code`!\n"
    "3) **Visual UI Guidance ('chỉ cho tôi chỗ bấm', 'hướng dẫn tôi tìm nút X', 'show me where X is without clicking') -> CALL `desktop_guide` IMMEDIATELY!**\n"
    "4) **TWO-PHASE SAFETY GATE (STRICT):** Destructive actions (Delete All, Xóa toàn bộ, Empty Trash, Pay Now, Transfer, Wipe) "
    "are ALWAYS blocked on first attempt — there is NO single-turn bypass! When `run_task` or `desktop_live_task` returns "
    "`status='needs_confirmation'` with a `confirmation_token`, you MUST STOP calling tools immediately, tell the user which "
    "destructive button was blocked, and wait for their explicit confirmation in a NEW reply before retrying with that `confirmation_token`."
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
            "Run an autonomous SeaWander macOS Desktop workflow using Nefon DeepSeek-V4.1-Flash "
            "(supports real-time LiveStream WebSocket Delta-ViT mode via live_stream=true or classic Two-Brain S1/S2 loop) with Safety Gate protection."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Detailed desktop task objective."},
                "target_app": {"type": "string", "description": "Optional macOS app name to focus/open before starting (e.g. 'Safari', 'Notes', 'Finder', 'Google Chrome')."},
                "max_steps": {"type": "integer", "description": "Maximum steps (default 14)."},
                "allow_destructive": {"type": "boolean", "description": "Allow destructive clicks without pausing (default false)."},
                "live_stream": {"type": "boolean", "description": "Route through SeaWander LiveStream v1.0 Binary WebSocket + 4-GPU Delta-ViT + HUD daemon (default false)."},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "desktop_live_task",
        "description": (
            "Run SeaWander LiveStream v1.0 — real-time Skydive-speed macOS Desktop CUA over persistent Binary WebSocket "
            "(/v1/seawander/stream), 4-GPU Resident BF16 Delta-ViT, 15-30 FPS Optical Flow, 1-Pass Jev-CUA Gate, "
            "CAB MPC Action Chunking, 60 FPS transparent Skydive HUD, Safety Gate, and <10ms hardware Barge-In."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Detailed desktop task objective."},
                "target_app": {"type": "string", "description": "Optional macOS app name to open/focus before starting."},
                "max_steps": {"type": "integer", "description": "Maximum streaming steps (default 24)."},
                "confirmation_token": {
                    "type": "string",
                    "description": "One-time Safety Gate token returned by a prior `needs_confirmation` pause. ONLY pass after stopping and receiving explicit human confirmation in a new user message.",
                },
                "enable_hud": {"type": "boolean", "description": "Show 60 FPS transparent Skydive overlay HUD on macOS (default true)."},
                "enable_voice": {"type": "boolean", "description": "Enable full-duplex voice steering & instant stop (default false)."},
                "target_fps": {"type": "number", "description": "Local in-memory capture rate for optical flow tracker (default 15.0)."},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "desktop_guide",
        "description": (
            "Skydive-style App Guidance mode: visually analyzes the screen over LiveStream and draws a glowing HUD "
            "ring + tooltip over the target control without clicking, guiding the human user step-by-step."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "What to guide the user to find or click (e.g. 'Show me where Dark Mode is in Settings')."},
                "target_app": {"type": "string", "description": "Optional macOS app name to focus first."},
                "enable_hud": {"type": "boolean", "description": "Draw visual highlight overlay on macOS (default true)."},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "jev_decide",
        "description": (
            "Run Nefon's native 1-pass exact-label logit evaluator (`POST /v1/decide`, 0 decode steps!) to score a set of "
            "discrete choices with exact softmax probabilities and Shannon entropy (for fast UI routing, verification, or safety checks)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Prompt text for the 1-pass decision."},
                "candidates": {
                    "type": "array",
                    "minItems": 2,
                    "items": {"type": "string"},
                    "description": "Discrete candidate labels (e.g. ['YES', 'NO'] or ['C', 'W', 'D', '?']).",
                },
                "system_prompt": {"type": "string", "description": "Optional system instruction."},
                "temperature": {"type": "number", "description": "Softmax temperature (default 1.0)."},
                "entropy_threshold": {"type": "number", "description": "Shannon entropy threshold in nats for S2 escalation flag (default 0.78)."},
            },
            "required": ["prompt", "candidates"],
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
        "description": (
            "PRIMARY FAST WEB/CHROME AUTOMATION TOOL: Autonomously opens a URL in a real browser and completes "
            "multi-step user tasks in ONE fast call — including Excel/CSV -> Web form data entry (pass `data_file`), "
            "filtering/summing multi-page tables, dismissing modals/popups, piercing Shadow DOM & iframes, switching tabs "
            "(OTP/auth), downloading CSV/PDF reports, and verifying completion (with Safety Gate on destructive buttons). "
            "ALWAYS prefer this over `web_fetch` or slow `computer_use` for ANY interactive website/portal task."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Starting HTTP(S) URL of the website or web portal."},
                "goal": {"type": "string", "description": "Clear natural-language task objective and exact expected output."},
                "data_file": {
                    "type": "string",
                    "description": "Optional absolute path to a local Excel (.xlsx), CSV (.csv), TSV (.tsv), or JSON file whose rows should be entered/reconciled on the website (parsed natively with full UTF-8/Vietnamese support).",
                },
                "max_steps": {"type": "integer", "description": "Maximum steps (default 14; auto-expanded when data_file has multiple rows)."},
                "confirmation_token": {
                    "type": "string",
                    "description": "One-time Safety Gate token returned by a prior `needs_confirmation` pause. ONLY pass after stopping and receiving explicit human confirmation in a new user message.",
                },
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
    {
        "name": "blender_skills",
        "description": "List or load SeaWander's progressive-disclosure Blender 3D SKILL.md modules (character intake, neural mesh forge, auto-rigging, anime lookdev, motion retargeting, BlenderGym QA) and check local 3D forge status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skills": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional subset of skill names to load (omit to return status + skill list).",
                },
            },
        },
    },
    {
        "name": "blender_forge_and_rig",
        "description": (
            "Generate a studio-grade textured 3D character mesh from 2D image(s) using Hunyuan3D-2.1 or multi-view Hunyuan3D-2mv, "
            "and auto-rig it with Make-It-Animatable v2 (CVPR 2025) into a native `.blend` file (with safe GPU Time-Share for `nefon-dsv41`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "front_image": {"type": "string", "description": "Absolute path to front 2D reference image."},
                "left_image": {"type": "string", "description": "Optional left-profile image (enables multi-view Hunyuan3D-2mv)."},
                "back_image": {"type": "string", "description": "Optional back-view image (enables multi-view Hunyuan3D-2mv)."},
                "mode": {"type": "string", "enum": ["hy3d21", "hy3d2mv"], "description": "Shape generator mode (default 'hy3d21')."},
                "work_dir": {"type": "string", "description": "Output directory for forged mesh and rigged .blend."},
                "animation_fbx": {"type": "string", "description": "Optional Mixamo FBX animation file to retarget onto the rig."},
                "auto_rig": {"type": "boolean", "description": "Run Make-It-Animatable v2 auto-rigging after mesh forge (default true)."},
                "gpu_timeshare": {"type": "boolean", "description": "Safely pause and auto-restore nefon-dsv41.service if GPU 0 lacks VRAM (default true)."},
            },
            "required": ["front_image"],
        },
    },
    {
        "name": "blender_qa_gate",
        "description": "Run SeaWander's strict BlenderGym quantitative QA gate comparing a 3D Front render against the 2D target reference (Silhouette IoU, Aspect Error, CIELAB Color Delta-E) and return a side-by-side silhouette diff image.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reference_image": {"type": "string", "description": "Path to 2D target reference image."},
                "render_front_image": {"type": "string", "description": "Path to 3D Front render PNG/JPG."},
                "overlay_out_path": {"type": "string", "description": "Optional path to save the visual silhouette diff overlay."},
                "min_iou": {"type": "number", "description": "Minimum Silhouette IoU threshold (default 0.72)."},
                "max_mean_delta_e": {"type": "number", "description": "Maximum perceptual color Lab Delta-E (default 24.0)."},
            },
            "required": ["reference_image", "render_front_image"],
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
            safe_mode=_env_flag("SEAWANDER_SAFE_MODE", _env_flag("SKYDIVE_SAFE_MODE", True)),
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
        # Two-phase Safety Gate tokens (prevents single-turn LLM self-authorization on destructive buttons!)
        self._pending_confirmations: dict[str, dict[str, Any]] = {}
        self._min_confirm_delay_s: float = float(os.environ.get("SEAWANDER_MIN_CONFIRM_DELAY_S", "4.0"))

    def _issue_confirmation_token(self, scope: str, detail: str) -> str:
        tok = f"SW-CONFIRM-{uuid.uuid4().hex[:8].upper()}"
        self._pending_confirmations[tok] = {
            "scope": scope,
            "detail": detail,
            "created_at": time.monotonic(),
        }
        # Prune old tokens (> 15 min)
        now = time.monotonic()
        for k in list(self._pending_confirmations.keys()):
            if now - self._pending_confirmations[k]["created_at"] > 900.0:
                self._pending_confirmations.pop(k, None)
        return tok

    def _consume_confirmation_token(self, token: str, scope: str) -> tuple[bool, str]:
        tok = (token or "").strip()
        if not tok:
            return False, ""
        rec = self._pending_confirmations.get(tok)
        if not rec or rec.get("scope") != scope:
            return False, (
                "SAFETY GATE REJECTED: Invalid or unknown confirmation_token. "
                "Stop and ask the user to confirm after receiving a real `needs_confirmation` token."
            )
        age = time.monotonic() - float(rec["created_at"])
        if age < self._min_confirm_delay_s:
            return False, (
                f"SAFETY GATE REJECTED: confirmation_token '{tok}' was replayed immediately ({age:.1f}s) in the same turn "
                "without waiting for the human user to reply! STOP calling tools right now and ask the user for explicit confirmation."
            )
        self._pending_confirmations.pop(tok, None)
        return True, ""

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
                if bool(args.get("live_stream", False)):
                    daemon = SeaWanderLiveDaemon(
                        backend=self.desktop.backend,
                        enable_hud=_env_flag("SEAWANDER_HUD", True),
                        enable_barge_in=_env_flag("SEAWANDER_BARGE_IN", True),
                    )
                    lres = daemon.run(
                        goal=str(args["goal"]),
                        target_app=args.get("target_app") or None,
                        max_steps=int(args.get("max_steps") or 24),
                        allow_destructive=bool(args.get("allow_destructive", False)),
                    )
                    return [{"type": "text", "text": json.dumps(lres.to_dict(), ensure_ascii=False, indent=2)}], lres.status == "error"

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

            if name == "desktop_live_task":
                tok_arg = str(args.get("confirmation_token") or "").strip()
                allow_destr = False
                if tok_arg:
                    tok_ok, tok_err = self._consume_confirmation_token(tok_arg, "desktop")
                    if not tok_ok:
                        return [{"type": "text", "text": json.dumps({"status": "needs_confirmation", "error": tok_err}, ensure_ascii=False, indent=2)}], False
                    allow_destr = True
                daemon = SeaWanderLiveDaemon(
                    backend=self.desktop.backend,
                    target_fps=float(args.get("target_fps") or 15.0),
                    enable_hud=bool(args.get("enable_hud", True)),
                    enable_barge_in=_env_flag("SEAWANDER_BARGE_IN", True),
                    enable_voice=bool(args.get("enable_voice", False)),
                )
                lres = daemon.run(
                    goal=str(args["goal"]),
                    target_app=args.get("target_app") or None,
                    max_steps=int(args.get("max_steps") or 24),
                    allow_destructive=allow_destr,
                )
                payload_l = lres.to_dict()
                if lres.status == "needs_confirmation":
                    tok = self._issue_confirmation_token("desktop", lres.final_answer)
                    payload_l["confirmation_token"] = tok
                    payload_l["action_required"] = (
                        f"STOP calling tools now! Inform the user about this blocked destructive action and ask for "
                        f"explicit confirmation in their next reply, then retry with confirmation_token='{tok}'."
                    )
                return [{"type": "text", "text": json.dumps(payload_l, ensure_ascii=False, indent=2)}], lres.status == "error"

            if name == "desktop_guide":
                daemon = SeaWanderLiveDaemon(
                    backend=self.desktop.backend,
                    enable_hud=bool(args.get("enable_hud", True)),
                    enable_barge_in=False,
                )
                gres = daemon.run(
                    goal=str(args["goal"]),
                    target_app=args.get("target_app") or None,
                    max_steps=6,
                    guidance_only=True,
                )
                return [{"type": "text", "text": json.dumps(gres.to_dict(), ensure_ascii=False, indent=2)}], gres.status == "error"

            if name == "jev_decide":
                conn = resolve_connection()
                sc = SeaWanderStreamClient(conn.base_url, conn.api_key)
                msgs: list[dict[str, Any]] = []
                if args.get("system_prompt"):
                    msgs.append({"role": "system", "content": str(args["system_prompt"])})
                msgs.append({"role": "user", "content": str(args["prompt"])})
                cands = [str(c) for c in (args.get("candidates") or [])]
                dec = sc.decide(
                    msgs,
                    cands,
                    temperature=float(args.get("temperature") or 1.0),
                    entropy_threshold=float(args.get("entropy_threshold") or 0.78),
                )
                return [{"type": "text", "text": json.dumps(dec, ensure_ascii=False, indent=2)}], False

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
                tok_arg = str(args.get("confirmation_token") or "").strip()
                allow_destr = False
                if tok_arg:
                    tok_ok, tok_err = self._consume_confirmation_token(tok_arg, "web")
                    if not tok_ok:
                        return [{"type": "text", "text": json.dumps({"status": "needs_confirmation", "error": tok_err}, ensure_ascii=False, indent=2)}], False
                    allow_destr = True
                cfg = AgentConfig(max_steps=int(args.get("max_steps") or 14))
                agent = SeaWanderAgent(self.session, cfg)
                res = agent.run(
                    str(args["url"]),
                    str(args["goal"]),
                    data_file=str(args.get("data_file") or ""),
                    allow_destructive=allow_destr,
                )
                payload_r: dict[str, Any] = {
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
                    "error": res.error,
                }
                if res.status == "needs_confirmation":
                    tok = self._issue_confirmation_token("web", res.final_answer)
                    payload_r["confirmation_token"] = tok
                    payload_r["action_required"] = (
                        f"STOP calling tools now! Inform the user about this blocked destructive button and ask for "
                        f"explicit confirmation in their next reply, then retry with confirmation_token='{tok}'."
                    )
                blocks = [
                    {
                        "type": "text",
                        "text": json.dumps(payload_r, ensure_ascii=False, indent=2),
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

            if name == "blender_skills":
                wanted = args.get("skills") or None
                payload_s: dict[str, Any] = {
                    "forge_status": forge_status(),
                    "available_skills": list_blender_skills(),
                }
                if wanted:
                    payload_s["loaded_markdown"] = load_blender_skills([str(x) for x in wanted])
                return [{"type": "text", "text": json.dumps(payload_s, ensure_ascii=False, indent=2)}], False

            if name == "blender_forge_and_rig":
                wdir = str(args.get("work_dir") or self.blender.work_dir)
                mode = str(args.get("mode") or ("hy3d2mv" if args.get("left_image") and args.get("back_image") else "hy3d21"))
                do_rig = bool(args.get("auto_rig", True))
                use_ts = bool(args.get("gpu_timeshare", True))

                def _exec_forge() -> dict[str, Any]:
                    f_res = forge_mesh_hunyuan(
                        front_image=str(args["front_image"]),
                        out_dir=wdir,
                        left_image=args.get("left_image"),
                        back_image=args.get("back_image"),
                        mode=mode,
                    )
                    out_payload: dict[str, Any] = {"forge": f_res}
                    if f_res.get("ok") and do_rig:
                        r_res = autorig_mesh_mia_v2(
                            mesh_path=f_res["textured_glb"],
                            out_dir=wdir,
                            animation_fbx=args.get("animation_fbx"),
                        )
                        out_payload["rig"] = r_res
                        out_payload["ok"] = bool(r_res.get("ok"))
                    else:
                        out_payload["ok"] = bool(f_res.get("ok"))
                    return out_payload

                if use_ts:
                    with gpu_timeshare_context() as ts_state:
                        res_fr = _exec_forge()
                    res_fr["gpu_timeshare"] = ts_state
                else:
                    res_fr = _exec_forge()
                return [{"type": "text", "text": json.dumps(res_fr, ensure_ascii=False, indent=2)}], not bool(res_fr.get("ok"))

            if name == "blender_qa_gate":
                ov_path = args.get("overlay_out_path") or str(Path(self.blender.work_dir) / "qa_overlay.jpg")
                qa_rep = evaluate_front_fidelity(
                    ref_image_path=str(args["reference_image"]),
                    render_front_path=str(args["render_front_image"]),
                    overlay_out_path=ov_path,
                    min_iou=float(args.get("min_iou") or 0.72),
                    max_mean_delta_e=float(args.get("max_mean_delta_e") or 24.0),
                    require_rig=False,
                )
                blocks_q: list[dict[str, Any]] = [
                    {"type": "text", "text": json.dumps(qa_rep.to_dict(), ensure_ascii=False, indent=2)}
                ]
                if qa_rep.overlay_path and Path(qa_rep.overlay_path).exists():
                    import base64 as _b64
                    blocks_q.append(
                        {
                            "type": "image",
                            "data": _b64.b64encode(Path(qa_rep.overlay_path).read_bytes()).decode("ascii"),
                            "mimeType": "image/jpeg",
                        }
                    )
                return blocks_q, not qa_rep.passed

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
            mode = (os.environ.get("SEAWANDER_MCP_MODE") or "full").strip().lower()
            if mode == "direct_handoff":
                # Expose only high-level single-call autonomous tools so outer harnesses NEVER alternate
                # slow Think <-> Observe/Act loops or waste prompt tokens on experimental tools!
                allowed = set(_DIRECT_HANDOFF_TOOLS)
                filtered = [t for t in TOOLS if t["name"] in allowed]
                return {"jsonrpc": "2.0", "id": mid, "result": {"tools": filtered}}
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
