"""SeaWander Two-Brain Autonomous Browser Agent Loop.

Combines:
  - System-1 Fast Actor: deepseek-v4.1-flash (`enable_thinking=False`) + `detail="low"` + GaaD-lite JSON schema + action batching
  - System-2 Deliberate Planner/Recovery/Validator: deepseek-v4.1-flash (`enable_thinking=True`) + `detail="high"` OCR
  - Stagnation/loop detection with automatic S1 -> S2 escalation
  - Working memory compaction (keeps latest screenshot + compact history deltas)
  - Post-completion SeaWander Validator gate against live DOM + screenshot
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .browser_session import Observation, SeaWanderBrowserSession
from .dsh_config import normalize_base_url, resolve_connection
from .spreadsheet import format_spreadsheet_for_goal


def load_nefon_api_key() -> str:
    return resolve_connection().api_key


ACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "thought": {"type": "string"},
        "memory_update": {"type": "string"},
        "status": {"type": "string", "enum": ["continue", "done", "blocked"]},
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": ["click", "click_xy", "fill", "select", "hover", "scroll", "press", "switch_tab", "navigate", "back", "wait"],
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
        },
        "final_answer": {"type": "string"},
    },
    "required": ["thought", "memory_update", "status", "actions", "final_answer"],
}


ACTOR_SYSTEM_PROMPT = """You are SeaWander-Actor, a precision visual browser automation agent powered by DeepSeek-V4.1-Flash.
You receive:
1) An annotated screenshot with numbered Set-of-Mark bounding boxes ([1], [2], ...).
   - Green badges = buttons, Orange = inputs/selects/checkboxes/sliders, Purple = menus/tabs/options, Blue = links.
   - If a pink dashed grid appears over a <canvas>, coordinates x=... and y=... are exact viewport pixels for `click_xy`.
2) A structured element table listing every visible interactive element (including pierced Shadow DOM and same-origin iframes), alerts/toasts, blocking modals, scroll position, open tabs, and exact DOM/visual DELTA from the previous action.

CRITICAL EXECUTION RULES:
- DISMISS BLOCKING MODALS FIRST: If a modal/cookie/promo banner is visible, click its dismiss/accept button before attempting background actions.
- ACTION BATCHING: When filling multiple visible fields on the same form (inputs, checkboxes, native <select>, range slider, submit button), batch them together in ONE `actions` array to be blazing fast!
- STOP BATCH BEFORE DYNAMIC UI: If clicking a custom dropdown (`combobox`), hovering a menu, switching tabs, or triggering navigation reveals NEW elements that don't have IDs yet, end the batch right after that click/hover so you observe the new IDs on the next turn.
- CUSTOM COMBOBOX vs NATIVE SELECT: For native `<select>`, use `{"type":"select","id":N,"value":"Option Label"}`. For custom `<button[combobox]>`, `click` it first, then `click` the revealed `[option]` on the next turn!
- HOVER MENUS: When a menu opens on hover (e.g. "Hover over System Menu"), use `{"type":"hover","id":N}`!
- RANGE SLIDERS: Use `{"type":"fill","id":N,"text":"75"}` to set exact numeric value on `<input:range>`.
- CANVAS VISUAL UI: When cyan Set-of-Mark badges `[id]` mark visual buttons inside `<canvas>`, simply `click(id)` directly (no coordinate guessing needed!). Otherwise read the pink coordinate grid and use `click_xy(x, y)`. Once `CANVAS UPDATED` appears, read the updated status/tokens on the canvas and finish!
- REPEATED BUTTON LABELS: When multiple buttons share the same label (e.g. "Add to Cart"), ALWAYS check the `(in: "...")` card/row context beside each `[id]`! If the target item is not yet listed and `Scroll: ... below > 0`, scroll down (`amount: 600`) or use sort/filter controls — NEVER click the wrong item!
- MULTI-TAB & PAGINATION MEMORY: Whenever you see an OTP code, table rows on page 1/2/3, or important values, record them concisely in `memory_update` so you never lose facts when switching tabs or pages!
- SELF-CORRECTION: Always read `VISIBLE ALERTS / TOASTS` and `DELTA SINCE LAST STEP`. Never repeat a failed action blindly; fix validation errors or pick an alternate control. Never click DISABLED buttons.
- DOWNLOADS: When `NEW_DOWNLOADS` or `Downloads:` already lists the requested file, DO NOT click the download button again — set `status: "done"` immediately!
- MULTI-ROW DATA ENTRY (Excel/CSV/Tables): When entering multiple rows into a form, batch ALL fields + the Submit/Save button for ONE row in a single step, record completed rows concisely in `memory_update` (e.g. `Saved rows 1..3/6`), and NEVER set `status: "done"` until EVERY SINGLE ROW is confirmed saved on the page!
- SAFETY GATE: Never bypass destructive actions (Delete All / Wipe / Pay / Transfer) unless explicitly authorized.
- VERIFY BEFORE DONE: Only set `status: "done"` AFTER you see concrete confirmation in the screenshot/DOM/downloads (or after visiting every required page for extraction tasks). Put the exact requested result (including downloaded file paths and calculated totals) in `final_answer`.
- BE ULTRA-CONCISE FOR SPEED: Keep `thought` <= 12 words, leave `memory_update` as `""` unless saving a NEW value/OTP/table row, and leave `final_answer` as `""` while `status` is `"continue"`.

Respond ONLY with valid JSON matching the schema."""


VALIDATOR_SYSTEM_PROMPT = """You are SeaWander-Validator, a strict completion auditor.
Given the user's original goal, the agent's proposed `final_answer`, working memory, action trace, and the CURRENT live screenshot + DOM state:
Verify whether EVERY requirement of the goal is genuinely complete and factually accurate according to the live page/memory.
- If a form was supposed to be submitted, verify a confirmation status message or updated state is actually visible (not a validation error!).
- If a download was requested, verify `Downloads:` lists the file.
- If multi-page extraction or calculation was requested, double-check every matching item and arithmetic sum from the collected memory/page!
- If canvas calibration/click was requested, verify the canvas screenshot actually shows the post-click state and exact token/value.
Return ONLY valid JSON: {"passed": boolean, "reason": string, "corrected_answer": string}."""


VALIDATOR_SCHEMA: dict[str, Any] = {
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
class AgentConfig:
    base_url: str = ""
    api_key: str = ""
    s1_model: str = ""
    s2_model: str = ""
    s1_detail: str = "low"
    s2_detail: str = "high"
    max_steps: int = 14
    use_two_brain: bool = True
    use_validator: bool = True
    smart_fast_validator: bool = True
    s2_effort: str = "low"
    timeout_s: int = 120


@dataclass
class TaskResult:
    goal: str
    url: str
    status: str
    final_answer: str
    steps: int
    total_wall_s: float
    s1_calls: int
    s2_calls: int
    validator_calls: int
    memory: list[str]
    downloads: list[dict[str, Any]]
    trace: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "url": self.url,
            "status": self.status,
            "final_answer": self.final_answer,
            "steps": self.steps,
            "total_wall_s": round(self.total_wall_s, 2),
            "s1_calls": self.s1_calls,
            "s2_calls": self.s2_calls,
            "validator_calls": self.validator_calls,
            "memory": self.memory,
            "downloads": self.downloads,
            "trace": self.trace,
            "error": self.error,
        }


def _extract_json_obj(text: str) -> dict[str, Any]:
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9]*\n?", "", s)
        s = re.sub(r"\n?```$", "", s).strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    # Find outermost balanced JSON object
    start = s.find("{")
    if start >= 0:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return json.loads(s[start : i + 1])
    raise ValueError(f"Could not parse JSON from model output: {text[:240]!r}")


class SeaWanderAgent:
    """Two-Brain SeaWander autonomous web agent."""

    def __init__(self, session: SeaWanderBrowserSession, cfg: AgentConfig | None = None):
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
        max_tokens: int = 1200,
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
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "seawander/0.5",
        }
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        req = urllib.request.Request(
            f"{self.cfg.base_url}/v1/chat/completions",
            data=data,
            headers=headers,
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
            vision_ms_hdr = resp.headers.get("x-nefon-vision-ms")
            vision_tok_hdr = resp.headers.get("x-nefon-vision-tokens")
        llm_ms = (time.perf_counter() - t0) * 1000.0
        msg = raw["choices"][0]["message"]
        content = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or ""
        usage = raw.get("usage") or {}
        ptd = usage.get("prompt_tokens_details") or {}
        meta = {
            "llm_ms": round(llm_ms, 1),
            "vision_ms_hdr": float(vision_ms_hdr) if vision_ms_hdr else None,
            "vision_tokens_hdr": int(vision_tok_hdr) if vision_tok_hdr else None,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "cached_tokens": ptd.get("cached_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "reasoning_chars": len(reasoning),
            "model": model,
        }
        parsed = _extract_json_obj(content)
        return parsed, meta

    def _build_user_content(
        self,
        goal: str,
        obs: Observation,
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
            f"RECENT ACTION HISTORY:\n{hist_txt}\n\n"
        )
        if nudge:
            prompt += f"INTERVENTION / RECOVERY NUDGE:\n{nudge}\n\n"
        prompt += obs.format_prompt_text()
        # When a <canvas> crop is attached, send full page at detail="low" (fast layout + cyan badges)
        # and the clean lossless 1:1 canvas PNG crop at detail="high" (exact OCR, 40% fewer vision tokens!).
        page_detail = "low" if obs.canvas_crop_b64 else detail
        content: list[dict[str, Any]] = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{obs.screenshot_mime};base64,{obs.screenshot_b64}",
                    "detail": page_detail,
                },
            },
        ]
        # When a <canvas> UI is visible, also attach its clean lossless 1:1 PNG crop for exact OCR!
        if obs.canvas_crop_b64:
            content[0]["text"] += (
                "\n\nNOTE: Image 2 is a clean, lossless 1:1 zoom of the <canvas> with NO grid lines. "
                "Always read exact canvas labels, tokens, and numbers from Image 2!"
            )
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/png;base64,{obs.canvas_crop_b64}",
                        "detail": "high",
                    },
                }
            )
        return content

    def _needs_system2(self, obs: Observation, stagnation: int, step: int, force_s2: bool) -> tuple[bool, str]:
        if not self.cfg.use_two_brain:
            return True, "single_brain_s2"
        if force_s2:
            return True, "forced_recovery"
        if stagnation >= 1:
            return True, f"stagnation={stagnation}"
        # Canvas UI needs high-detail OCR to read drawn labels/tokens accurately!
        if obs.canvases:
            return True, "canvas_visual_grounding"
        if obs.alerts and any(k in " ".join(obs.alerts).lower() for k in ("error", "blocked", "invalid", "required", "must")):
            return True, "validation_alert"
        return False, "s1_fast"

    def _can_fast_validate(
        self, goal: str, obs: Observation, proposed_ans: str, has_data_file: bool = False
    ) -> tuple[bool, str]:
        """SeaWander Smart Fast-Validator: 0ms deterministic confirmation when DOM explicitly proves completion."""
        if not self.cfg.smart_fast_validator:
            return False, ""
        if has_data_file:
            return False, ""
        g_lo = goal.lower()
        # Always run full System-2 Visual Validator for multi-page arithmetic, multi-row data entry, pure canvas OCR, or open web QA
        if obs.canvases or any(
            k in g_lo
            for k in (
                "sum", "total", "all 3 pages", "all pages", "every node", "latest version",
                "all rows", "excel", "xlsx", "csv", "rows to process", "nhập liệu",
                "tất cả", "tổng", "mọi trang", "báo cáo", "phê duyệt", "otp", "pending",
            )
        ):
            return False, ""
        # Check for blocking errors/alerts — NEVER fast-pass if an error alert is visible!
        alert_txt = " ".join(obs.alerts).lower()
        if any(k in alert_txt for k in ("error", "invalid", "blocked", "required", "failed", "lỗi")):
            return False, ""
        # If download was requested, verify file actually exists in obs.downloads
        if "download" in g_lo or "tải" in g_lo:
            if obs.downloads and any(d.get("bytes", 0) > 10 for d in obs.downloads):
                return True, f"fast_verified_download({obs.downloads[0]['filename']})"
            return False, ""
        # Explicit positive confirmation alert/status in DOM!
        if any(k in alert_txt for k in ("confirmed", "created", "approved", "saved", "live", "verified", "success", "thành công", "đã lưu")):
            return True, f"fast_verified_status({obs.alerts[0][:60]})"
        if "added:" in obs.visible_text.lower() and "add to cart" in g_lo:
            return True, "fast_verified_cart_banner"
        return False, ""

    def _validate_completion(
        self,
        goal: str,
        proposed_answer: str,
        obs: Observation,
        memory: list[str],
        history: list[str],
    ) -> tuple[bool, str, str, dict[str, Any]]:
        mem_txt = "\n".join(f"- {m}" for m in memory) if memory else "(none)"
        hist_txt = "\n".join(history[-10:]) if history else "(none)"
        user_txt = (
            f"USER GOAL:\n{goal}\n\n"
            f"PROPOSED FINAL ANSWER:\n{proposed_answer}\n\n"
            f"WORKING MEMORY:\n{mem_txt}\n\n"
            f"ACTION HISTORY:\n{hist_txt}\n\n"
            f"CURRENT LIVE PAGE STATE:\n{obs.format_prompt_text()}"
        )
        # Reuse detail="low" Vision LRU cache (0.4ms!) for DOM/text pages; use high detail only for <canvas> crops!
        val_page_detail = "low" if (obs.canvas_crop_b64 or not obs.canvases) else self.cfg.s2_detail
        val_content: list[dict[str, Any]] = [
            {"type": "text", "text": user_txt},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{obs.screenshot_mime};base64,{obs.screenshot_b64}",
                    "detail": val_page_detail,
                },
            },
        ]
        if obs.canvas_crop_b64:
            val_content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/png;base64,{obs.canvas_crop_b64}",
                        "detail": "high",
                    },
                }
            )
        msgs = [
            {"role": "system", "content": VALIDATOR_SYSTEM_PROMPT},
            {"role": "user", "content": val_content},
        ]
        res, meta = self._call_llm(
            msgs,
            model=self.cfg.s2_model,
            schema=VALIDATOR_SCHEMA,
            schema_name="seawander_validator",
            enable_thinking=True,
            effort="low",
            max_tokens=1024,
        )
        passed = bool(res.get("passed", False))
        reason = str(res.get("reason", ""))
        corrected = str(res.get("corrected_answer", "")).strip() or proposed_answer
        return passed, reason, corrected, meta

    def run(
        self,
        start_url: str,
        goal: str,
        *,
        data_file: str = "",
        allow_destructive: bool = False,
    ) -> TaskResult:
        t_start = time.perf_counter()
        self.session.clear_downloads()
        effective_goal = goal
        effective_max_steps = self.cfg.max_steps
        has_data_file = bool(data_file and str(data_file).strip())
        if has_data_file:
            table_block, nrows, _meta = format_spreadsheet_for_goal(data_file)
            effective_goal = f"{goal}\n\n{table_block}"
            if nrows > 0:
                effective_max_steps = max(effective_max_steps, min(45, nrows * 3 + 6))

        obs = self.session.navigate(start_url)
        memory: list[str] = []
        history: list[str] = []
        trace: list[dict[str, Any]] = []
        action_sigs: list[str] = []
        same_page_explore = 0
        last_base_url = obs.url.split("#", 1)[0]
        stagnation = 0
        force_s2 = False
        nudge = ""
        s1_calls = 0
        s2_calls = 0
        validator_calls = 0
        final_status = "max_steps"
        final_answer = ""
        last_err: str | None = None

        orig_max_steps = self.cfg.max_steps
        self.cfg.max_steps = effective_max_steps
        try:
            for step in range(1, effective_max_steps + 1):
                use_s2, reason = self._needs_system2(obs, stagnation, step, force_s2)
                force_s2 = False
                model = self.cfg.s2_model if use_s2 else self.cfg.s1_model
                detail = self.cfg.s2_detail if use_s2 else self.cfg.s1_detail
                enable_thinking = use_s2

                user_content = self._build_user_content(effective_goal, obs, step, memory, history, nudge, detail)
                nudge = ""
                msgs = [
                    {"role": "system", "content": ACTOR_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ]
                try:
                    dec, meta = self._call_llm(
                        msgs,
                        model=model,
                        schema=ACTION_SCHEMA,
                        schema_name="seawander_action",
                        enable_thinking=enable_thinking,
                        effort=self.cfg.s2_effort if use_s2 else None,
                        max_tokens=1400 if use_s2 else 640,
                    )
                except Exception as e:
                    last_err = f"step {step} LLM error: {e}"
                    if not use_s2:
                        force_s2 = True
                        nudge = f"Previous fast call failed to parse ({e}). Output strict JSON carefully."
                        continue
                    final_status = "error"
                    break

                if use_s2:
                    s2_calls += 1
                else:
                    s1_calls += 1

                mem_upd = str(dec.get("memory_update") or "").strip()
                if mem_upd and mem_upd not in memory:
                    memory.append(mem_upd)

                thought = str(dec.get("thought") or "")
                status = str(dec.get("status") or "continue")
                actions = dec.get("actions") or []
                proposed_ans = str(dec.get("final_answer") or "").strip()

                step_rec: dict[str, Any] = {
                    "step": step,
                    "brain": f"S2({reason})" if use_s2 else "S1(fast)",
                    "thought": thought,
                    "status": status,
                    "actions": actions,
                    "llm": meta,
                    "obs_clocks": obs.clocks.to_dict(),
                    "screenshot": obs.screenshot_path,
                }

                if status == "done":
                    fast_ok, fast_why = self._can_fast_validate(
                        effective_goal, obs, proposed_ans, has_data_file=has_data_file
                    )
                    if fast_ok:
                        step_rec["validator"] = {"passed": True, "reason": fast_why, "fast": True}
                    elif self.cfg.use_validator and validator_calls < 2:
                        validator_calls += 1
                        try:
                            v_ok, v_reason, v_ans, v_meta = self._validate_completion(
                                effective_goal, proposed_ans, obs, memory, history
                            )
                            step_rec["validator"] = {"passed": v_ok, "reason": v_reason, "meta": v_meta}
                            if not v_ok:
                                trace.append(step_rec)
                                history.append(f"Step {step}: Validator REJECTED done ({v_reason})")
                                nudge = f"VALIDATOR REJECTED COMPLETION: {v_reason}. Fix the missing/incorrect requirement before marking done!"
                                force_s2 = True
                                continue
                            proposed_ans = v_ans
                        except Exception as ve:
                            step_rec["validator_err"] = str(ve)
                    trace.append(step_rec)
                    final_status = "done"
                    final_answer = proposed_ans
                    break

                if status == "blocked" or not actions:
                    trace.append(step_rec)
                    if status == "blocked":
                        final_status = "blocked"
                        final_answer = proposed_ans or thought
                        break
                    nudge = "You returned status='continue' with an empty actions list. Either execute the next action or set status='done'."
                    force_s2 = True
                    continue

                # Loop detection before executing
                sig = f"{obs.dom_hash}:{json.dumps(actions, sort_keys=True)}"
                if len(action_sigs) >= 1 and action_sigs[-1] == sig:
                    stagnation += 1
                    nudge = (
                        "LOOP DETECTED: You are repeating the EXACT same action on the unchanged page! "
                        "Choose a DIFFERENT element, scroll, inspect alerts/modals, or try click_xy."
                    )
                    force_s2 = True
                action_sigs.append(sig)

                act_results, next_obs = self.session.act_batch(actions, allow_destructive=allow_destructive)
                step_rec["act_results"] = act_results
                step_rec["next_diff"] = next_obs.diff
                trace.append(step_rec)

                blocked_res = next((r for r in act_results if r.get("blocked_by_safety_gate")), None)
                if blocked_res is not None:
                    final_status = "needs_confirmation"
                    lbl = blocked_res.get("label") or "destructive action"
                    final_answer = (
                        f"SAFETY GATE: Paused before clicking destructive button '{lbl}'. "
                        "Please confirm explicitly with the user before retrying with allow_destructive=True."
                    )
                    obs = next_obs
                    break

                act_summary = ", ".join(
                    f"{a.get('type')}({a.get('id', a.get('x', a.get('direction', a.get('tab_index', ''))))})"
                    for a in actions
                )
                delta_note = ""
                if next_obs.diff.get("new_alerts"):
                    delta_note = f" -> ALERTS={next_obs.diff['new_alerts']}"
                elif next_obs.diff.get("no_effect"):
                    delta_note = " -> NO_EFFECT"
                elif next_obs.diff.get("url_changed"):
                    delta_note = f" -> URL={next_obs.url}"
                elif next_obs.diff.get("value_changes"):
                    delta_note = f" -> vals={next_obs.diff['value_changes'][:3]}"
                history.append(f"Step {step}: [{act_summary}] ({thought[:90]}){delta_note}")

                if next_obs.diff.get("no_effect") or any(not r.get("ok", True) for r in act_results):
                    stagnation += 1
                    if not nudge:
                        errs = [r.get("error") for r in act_results if r.get("error")]
                        nudge = (
                            f"Previous action had no effect or errored ({errs or 'no pixel/DOM change'}). "
                            "Inspect the screenshot carefully, check for modals/disabled controls/alerts/canvas coordinates, and adjust!"
                        )
                    force_s2 = True
                else:
                    stagnation = 0

                # Detect prolonged same-page scroll/anchor thrashing (e.g. searching long docs) -> escalate to S2!
                cur_base_url = next_obs.url.split("#", 1)[0]
                only_nav_explore = all(a.get("type") in ("scroll", "click") for a in actions) and not next_obs.diff.get("value_changes") and not next_obs.diff.get("new_alerts")
                if cur_base_url == last_base_url and only_nav_explore:
                    same_page_explore += 1
                    if same_page_explore >= 3:
                        force_s2 = True
                        nudge = (
                            "PROLONGED EXPLORATION ON SAME PAGE: Pause and think carefully! "
                            "Inspect [VIEWPORT TEXT] and the high-res screenshot — you may have scrolled past the target section "
                            "(check TOC links like 'Basic Usage' / top of page), or the required answer may ALREADY be visible!"
                        )
                else:
                    same_page_explore = 0
                    last_base_url = cur_base_url

                obs = next_obs
        finally:
            self.cfg.max_steps = orig_max_steps

        return TaskResult(
            goal=goal,
            url=obs.url,
            status=final_status,
            final_answer=final_answer,
            steps=len(trace),
            total_wall_s=time.perf_counter() - t_start,
            s1_calls=s1_calls,
            s2_calls=s2_calls,
            validator_calls=validator_calls,
            memory=memory,
            downloads=obs.downloads,
            trace=trace,
            error=last_err,
        )
