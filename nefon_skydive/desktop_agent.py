"""Two-Brain Autonomous macOS Desktop CUA Loop (OpenAI Skydive + Freefall + Skyvern 2.0).

Uses the same high-speed Two-Brain engine proven on our 16/16 Web benchmark:
  - System-1 Fast Actor: deepseek-v4.1-flash (`enable_thinking=False`) + `detail="low"` (~409 ms WMMA ViT) + strict JSON schema
  - System-2 Deliberate Planner / Recovery / Validator: deepseek-v4.1-flash (`enable_thinking=True`) + `detail="high"` Max-OCR
  - Automatic Safety Gate pause (status="needs_confirmation") on destructive UI actions
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .agent_loop import AgentConfig, _extract_json_obj
from .desktop_session import DesktopObservation, SkydiveDesktopSession
from .dsh_config import resolve_connection


DESKTOP_ACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "thought": {"type": "string"},
        "memory_update": {"type": "string"},
        "status": {"type": "string", "enum": ["continue", "done", "blocked", "needs_confirmation"]},
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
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
                    "ms": {"type": "integer"},
                },
                "required": ["type"],
            },
        },
        "final_answer": {"type": "string"},
    },
    "required": ["thought", "memory_update", "status", "actions", "final_answer"],
}

DESKTOP_ACTOR_PROMPT = """You are Skydive-Desktop, a precision macOS Computer-Use Agent powered by DeepSeek-V4.1-Flash.
You receive:
1) An annotated screenshot of the user's macOS screen with numbered Set-of-Mark badges ([1], [2], ...).
   - Green = buttons, Orange = text fields/checkboxes/sliders/dropdowns, Purple = menus/tabs, Blue = links/rows.
   - If a pink coordinate grid is overlaid, numbers on the edges are exact macOS logical coordinates for `click_xy(x, y)`.
2) Active app, window title, open apps, active dialogs/sheets, Accessibility UI element list, and exact DELTA from the previous action.

CRITICAL EXECUTION RULES:
- USE NATIVE MACOS SHORTCUTS & OPEN_APP: To switch or open an app (Safari, Google Chrome, Finder, Notes, Terminal, Slack, Visual Studio Code, System Settings...), call `{"type":"open_app","app":"App Name"}`! Use macOS hotkeys like `["cmd","l"]` (address bar), `["cmd","t"]` (new tab), `["cmd","f"]` (find), `["cmd","space"]` (Spotlight), `["cmd","s"]` (save), `["escape"]` (dismiss) whenever faster and cleaner than clicking.
- PREFER ELEMENT [id] OVER RAW COORDINATES: `click(id)` automatically uses Freefall Background Mode (`AXPress`) when `[bg-ok]` is shown so it doesn't hijack the user's mouse, and falls back to Quartz mouse click automatically. Use `click_xy(x, y)` only when no [id] exists on the target.
- HANDLE DIALOGS FIRST: If an active dialog/sheet is visible, respond to it before clicking background windows.
- STOP BATCH BEFORE APP/WINDOW CHANGES: After `open_app`, clicking a menu, or opening a dialog, stop the batch so you observe the new UI elements on the next turn.
- SAFETY FIRST: If an action is blocked by the Safety Gate (delete/purchase/payment/system shutdown), immediately set `status: "needs_confirmation"` and explain in `final_answer` what confirmation is needed from the user!
- VERIFY BEFORE DONE: Only set `status: "done"` once the screenshot/Accessibility tree confirms the goal is complete, and put the concise result in `final_answer`.
- BE ULTRA-CONCISE: Keep `thought` <= 14 words; leave `memory_update` and `final_answer` as `""` when not needed.

Respond ONLY with valid JSON matching the schema."""

DESKTOP_VALIDATOR_PROMPT = """You are Skydive-Desktop-Validator.
Given the user's desktop goal, proposed `final_answer`, memory, action trace, and the CURRENT live macOS screenshot + Accessibility elements:
Verify whether the goal was genuinely completed on screen.
Return ONLY valid JSON: {"passed": boolean, "reason": string, "corrected_answer": string}."""

DESKTOP_VALIDATOR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "passed": {"type": "boolean"},
        "reason": {"type": "string"},
        "corrected_answer": {"type": "string"},
    },
    "required": ["passed", "reason", "corrected_answer"],
}


@dataclass
class DesktopTaskResult:
    goal: str
    status: str
    final_answer: str
    steps: int
    total_wall_s: float
    s1_calls: int
    s2_calls: int
    validator_calls: int
    active_app: str
    active_window: str
    memory: list[str]
    trace: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "status": self.status,
            "final_answer": self.final_answer,
            "steps": self.steps,
            "total_wall_s": round(self.total_wall_s, 2),
            "s1_calls": self.s1_calls,
            "s2_calls": self.s2_calls,
            "validator_calls": self.validator_calls,
            "active_app": self.active_app,
            "active_window": self.active_window,
            "memory": self.memory,
            "trace": self.trace,
            "error": self.error,
        }


class SkydiveDesktopAgent:
    """Two-Brain autonomous macOS desktop agent powered by Nefon DeepSeek-V4.1-Flash."""

    def __init__(self, session: SkydiveDesktopSession, cfg: AgentConfig | None = None) -> None:
        self.session = session
        self.cfg = cfg or AgentConfig()
        conn = resolve_connection(
            base_url_override=self.cfg.base_url,
            api_key_override=self.cfg.api_key,
        )
        self.cfg.base_url = conn.base_url
        self.cfg.api_key = conn.api_key
        if not self.cfg.s1_model:
            self.cfg.s1_model = conn.s1_model
        if not self.cfg.s2_model:
            self.cfg.s2_model = conn.s2_model

    def _call_llm(
        self,
        messages: list[dict[str, Any]],
        model: str,
        schema: dict[str, Any],
        schema_name: str,
        enable_thinking: bool,
        effort: str | None = None,
        max_tokens: int = 1024,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": max_tokens,
            "enable_thinking": enable_thinking,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            },
        }
        if effort and enable_thinking:
            payload["reasoning_effort"] = effort
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "nefon-skydive/0.4",
        }
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"

        req = urllib.request.Request(
            f"{self.cfg.base_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
            vision_ms_hdr = resp.headers.get("x-nefon-vision-ms")
        llm_ms = (time.perf_counter() - t0) * 1000.0
        msg = raw["choices"][0]["message"]
        content = msg.get("content") or ""
        usage = raw.get("usage") or {}
        ptd = usage.get("prompt_tokens_details") or {}
        meta = {
            "llm_ms": round(llm_ms, 1),
            "vision_ms_hdr": float(vision_ms_hdr) if vision_ms_hdr else None,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "cached_tokens": ptd.get("cached_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "model": model,
        }
        return _extract_json_obj(content), meta

    def _build_user_content(
        self,
        goal: str,
        obs: DesktopObservation,
        step: int,
        memory: list[str],
        history: list[str],
        nudge: str,
        detail: str,
    ) -> list[dict[str, Any]]:
        mem_txt = "\n".join(f"- {m}" for m in memory) if memory else "(none yet)"
        hist_txt = "\n".join(history[-8:]) if history else "(first step)"
        prompt = (
            f"GOAL: {goal}\n"
            f"STEP: {step}/{self.cfg.max_steps}\n\n"
            f"WORKING MEMORY:\n{mem_txt}\n\n"
            f"RECENT ACTIONS:\n{hist_txt}\n\n"
            f"{obs.format_prompt_text()}"
        )
        if nudge:
            prompt += f"\n\nRECOVERY GUIDANCE: {nudge}"
        return [
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{obs.screenshot_mime};base64,{obs.screenshot_b64}",
                    "detail": detail,
                },
            },
            {"type": "text", "text": prompt},
        ]

    def run(
        self,
        goal: str,
        target_app: str | None = None,
        allow_destructive: bool = False,
    ) -> DesktopTaskResult:
        t_start = time.perf_counter()
        memory: list[str] = []
        history: list[str] = []
        trace: list[dict[str, Any]] = []
        s1_calls = 0
        s2_calls = 0
        val_calls = 0
        stagnant_streak = 0
        last_action_sig = ""
        nudge = ""

        if target_app:
            try:
                self.session.backend.open_or_focus_app(target_app)
            except Exception as e:
                history.append(f"open_app({target_app}) warning: {e}")

        obs = self.session.observe(target_app=target_app)

        for step in range(1, self.cfg.max_steps + 1):
            use_s2 = False
            if self.cfg.use_two_brain:
                if stagnant_streak >= 1 or obs.grid_overlay or bool(nudge):
                    use_s2 = True

            if use_s2:
                model = self.cfg.s2_model
                detail = self.cfg.s2_detail
                enable_thinking = True
                effort = self.cfg.s2_effort
                max_tokens = 2400
                s2_calls += 1
            else:
                model = self.cfg.s1_model
                detail = self.cfg.s1_detail
                enable_thinking = False
                effort = None
                max_tokens = 420
                s1_calls += 1

            messages = [
                {"role": "system", "content": DESKTOP_ACTOR_PROMPT},
                {
                    "role": "user",
                    "content": self._build_user_content(goal, obs, step, memory, history, nudge, detail),
                },
            ]
            nudge = ""

            try:
                plan, meta = self._call_llm(
                    messages=messages,
                    model=model,
                    schema=DESKTOP_ACTION_SCHEMA,
                    schema_name="skydive_desktop_action",
                    enable_thinking=enable_thinking,
                    effort=effort,
                    max_tokens=max_tokens,
                )
            except Exception as e:
                return DesktopTaskResult(
                    goal=goal,
                    status="error",
                    final_answer="",
                    steps=step,
                    total_wall_s=time.perf_counter() - t_start,
                    s1_calls=s1_calls,
                    s2_calls=s2_calls,
                    validator_calls=val_calls,
                    active_app=obs.active_app,
                    active_window=obs.active_window,
                    memory=memory,
                    trace=trace,
                    error=f"LLM error at step {step}: {e}",
                )

            mem_up = (plan.get("memory_update") or "").strip()
            if mem_up and mem_up not in memory:
                memory.append(mem_up)
            status = str(plan.get("status") or "continue")
            actions = plan.get("actions") or []
            final_answer = (plan.get("final_answer") or "").strip()

            step_rec: dict[str, Any] = {
                "step": step,
                "brain": "S2" if use_s2 else "S1",
                "app": obs.active_app,
                "window": obs.active_window,
                "thought": plan.get("thought", ""),
                "status": status,
                "actions": actions,
                "meta": meta,
                "clocks": obs.clocks.to_dict(),
            }

            if status in ("blocked", "needs_confirmation"):
                trace.append(step_rec)
                return DesktopTaskResult(
                    goal=goal,
                    status=status,
                    final_answer=final_answer or plan.get("thought", ""),
                    steps=step,
                    total_wall_s=time.perf_counter() - t_start,
                    s1_calls=s1_calls,
                    s2_calls=s2_calls,
                    validator_calls=val_calls,
                    active_app=obs.active_app,
                    active_window=obs.active_window,
                    memory=memory,
                    trace=trace,
                )

            if status == "done":
                if self.cfg.use_validator and step < self.cfg.max_steps:
                    val_calls += 1
                    v_msg = [
                        {"role": "system", "content": DESKTOP_VALIDATOR_PROMPT},
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": f"data:{obs.screenshot_mime};base64,{obs.screenshot_b64}",
                                        "detail": self.cfg.s2_detail,
                                    },
                                },
                                {
                                    "type": "text",
                                    "text": (
                                        f"GOAL: {goal}\nPROPOSED FINAL ANSWER: {final_answer}\n"
                                        f"MEMORY: {json.dumps(memory, ensure_ascii=False)}\n"
                                        f"RECENT ACTIONS: {json.dumps(history[-6:], ensure_ascii=False)}\n\n"
                                        f"{obs.format_prompt_text()}"
                                    ),
                                },
                            ],
                        },
                    ]
                    try:
                        v_res, v_meta = self._call_llm(
                            messages=v_msg,
                            model=self.cfg.s2_model,
                            schema=DESKTOP_VALIDATOR_SCHEMA,
                            schema_name="skydive_desktop_validator",
                            enable_thinking=True,
                            effort="low",
                            max_tokens=1200,
                        )
                        step_rec["validator"] = {"result": v_res, "meta": v_meta}
                        if not v_res.get("passed", False):
                            nudge = f"Validator rejected completion: {v_res.get('reason', '')}. Fix and verify!"
                            trace.append(step_rec)
                            history.append(f"Step {step}: validator rejected ({v_res.get('reason', '')})")
                            continue
                        if v_res.get("corrected_answer"):
                            final_answer = str(v_res["corrected_answer"]).strip()
                    except Exception as e:
                        step_rec["validator_error"] = str(e)

                trace.append(step_rec)
                return DesktopTaskResult(
                    goal=goal,
                    status="done",
                    final_answer=final_answer,
                    steps=step,
                    total_wall_s=time.perf_counter() - t_start,
                    s1_calls=s1_calls,
                    s2_calls=s2_calls,
                    validator_calls=val_calls,
                    active_app=obs.active_app,
                    active_window=obs.active_window,
                    memory=memory,
                    trace=trace,
                )

            if not actions:
                stagnant_streak += 1
                nudge = "You returned status='continue' with empty actions. Execute an action or set status='done'."
                trace.append(step_rec)
                continue

            act_sig = json.dumps(actions, sort_keys=True)
            res_list, obs = self.session.act_batch(
                actions, allow_destructive=allow_destructive, target_app=None
            )
            step_rec["action_results"] = res_list
            step_rec["diff"] = obs.diff
            trace.append(step_rec)

            # Check if Safety Gate halted a destructive click
            blocked_res = [r for r in res_list if r.get("blocked_by_safety_gate")]
            if blocked_res:
                return DesktopTaskResult(
                    goal=goal,
                    status="needs_confirmation",
                    final_answer=blocked_res[0].get("error", "Blocked by safety gate"),
                    steps=step,
                    total_wall_s=time.perf_counter() - t_start,
                    s1_calls=s1_calls,
                    s2_calls=s2_calls,
                    validator_calls=val_calls,
                    active_app=obs.active_app,
                    active_window=obs.active_window,
                    memory=memory,
                    trace=trace,
                )

            summary = "; ".join(
                f"{r.get('type')}({r.get('id', r.get('app', r.get('keys', '')))})={'ok' if r.get('ok') else r.get('error', 'err')}"
                for r in res_list
            )
            history.append(f"Step {step} [{obs.active_app}]: {summary}")

            if obs.diff.get("no_effect") or act_sig == last_action_sig or any(not r.get("ok") for r in res_list):
                stagnant_streak += 1
                nudge = "Previous action had no effect or failed. Inspect the updated screen carefully and try a different control, click_xy, or macOS hotkey."
            else:
                stagnant_streak = 0
            last_action_sig = act_sig

        return DesktopTaskResult(
            goal=goal,
            status="max_steps",
            final_answer=memory[-1] if memory else "",
            steps=self.cfg.max_steps,
            total_wall_s=time.perf_counter() - t_start,
            s1_calls=s1_calls,
            s2_calls=s2_calls,
            validator_calls=val_calls,
            active_app=obs.active_app,
            active_window=obs.active_window,
            memory=memory,
            trace=trace,
        )
