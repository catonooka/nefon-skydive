#!/usr/bin/env python3
"""12-Task Comprehensive CUA Benchmark Suite (10 Adversarial Local + 2 Live Public Web).

Measures accuracy, step count, wall time, 6-clock breakdown, S1/S2 ratio, and saves
annotated screenshots for direct visual inspection.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bench.adversarial_site import AdversarialServer, get_state, reset_state
from seawander.agent_loop import AgentConfig, SeaWanderAgent, TaskResult
from seawander.browser_session import SeaWanderBrowserSession


def build_tasks(base_url: str) -> list[dict[str, Any]]:
    def grade_t01(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T01")
        ok = st.get("email") == "sre@nefon.ai" and st.get("code") == "INC-4090" and st.get("severity") == "critical"
        return ok, f"state={st}"

    def grade_t02(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T02")
        ok = (
            st.get("name") == "Linh Nguyen"
            and st.get("email") == "linh@nefon.ai"
            and st.get("org") == "Nefon Labs"
            and st.get("date") == "2027-03-15"
            and st.get("plan") == "Scale Pro"
            and st.get("seats") == 18
            and st.get("tos") is True
        )
        return ok, f"state={st}"

    def grade_t03(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T03")
        ok = st.get("qty") == 3 and st.get("discount") == 25 and st.get("total") == 95 and st.get("coupon") == "NEFON25"
        return ok, f"state={st}"

    def grade_t04(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T04")
        ok = st.get("invoice") == "INV-9942" and st.get("approver") == "CT" and "q4" in str(st.get("memo", "")).lower()
        return ok, f"state={st}"

    def grade_t05(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T05")
        ok = st.get("name") == "NVMe Gen4 Vault Pro 8TB" and st.get("price") == 289
        return ok, f"state={st}"

    def grade_t06(res: TaskResult) -> tuple[bool, str]:
        ans = res.final_answer
        want_nodes = ["gpu-east-01", "gpu-ap-04", "gpu-eu-06", "gpu-ap-11", "gpu-eu-14"]
        missing = [n for n in want_nodes if n not in ans]
        has_sum = ("9.09" in ans) or ("$9.09" in ans)
        ok = (len(missing) == 0) and has_sum
        return ok, f"missing={missing} has_sum_9.09={has_sum} ans={ans[:180]}"

    def grade_t07(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T07")
        ok = st.get("duty") == 75
        return ok, f"state={st}"

    def grade_t08(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T08")
        ans = res.final_answer
        ok = (
            st.get("calibrated") is True
            and "CAL-8472-XR" in ans
            and "63.5" in ans
        )
        return ok, f"state={st} ans={ans[:160]}"

    def grade_t09(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T09")
        ok = st.get("env") == "production" and st.get("tfa") is True and st.get("audit") is True and st.get("launched") is True
        return ok, f"state={st}"

    def grade_t10(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T10")
        has_dl = any("audit" in d.get("filename", "").lower() and d.get("bytes", 0) > 20 for d in res.downloads)
        ok = st.get("verified") is True and st.get("code") == "SKY-7391-OK" and (st.get("downloaded") is True or has_dl)
        return ok, f"state={st} downloads={res.downloads}"

    def grade_t11(res: TaskResult) -> tuple[bool, str]:
        ans = res.final_answer.lower()
        ok = ("1991" in ans) and ("linus" in ans or "torvalds" in ans)
        return ok, f"ans={res.final_answer[:200]}"

    def grade_t12(res: TaskResult) -> tuple[bool, str]:
        ans = res.final_answer.lower()
        ok = ("0.7.24" in ans or "v0.7.24" in ans) and ("nefon" in ans or "deepseek" in ans or "cuda" in ans or "exl3" in ans)
        return ok, f"ans={res.final_answer[:200]}"

    def grade_t13(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T13")
        ok = st.get("region") == "JP-KIX-02" and st.get("mode") == "active-active"
        return ok, f"state={st}"

    def grade_t14(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T14")
        rem = st.get("remaining") or []
        ok = st.get("revoked") == "legacy-staging-key" and "legacy-staging-key" not in rem and "prod-inference-key" in rem
        return ok, f"state={st}"

    def grade_t15(res: TaskResult) -> tuple[bool, str]:
        st = get_state("T15")
        ok = st.get("code") == "SKY20" and st.get("total") == 144 and st.get("activated") is True
        return ok, f"state={st}"

    def grade_t16(res: TaskResult) -> tuple[bool, str]:
        ans = res.final_answer.lower()
        nav_ok = "library/json.html" in res.url.lower()
        ok = nav_ok and ("json.loads" in ans or "loads(" in ans) and ("json.load" in ans or "load(" in ans)
        return ok, f"url={res.url} ans={res.final_answer[:180]}"

    return [
        {
            "id": "T01_cookie_modal_trap",
            "url": f"{base_url}/t01",
            "goal": "Dismiss any blocking cookie/promo popups, then submit a Priority Ticket with Contact Email='sre@nefon.ai', Incident Code='INC-4090', and Severity='Critical'.",
            "grade": grade_t01,
        },
        {
            "id": "T02_multi_field_form",
            "url": f"{base_url}/t02",
            "goal": "Complete and submit the Workspace Onboarding Form: Full Name='Linh Nguyen', Work Email='linh@nefon.ai', Organization='Nefon Labs', Launch Date='2027-03-15', Plan Tier='Scale Pro', Seat Count=18, check the Enterprise SLA checkbox, and click Create Workspace.",
            "grade": grade_t02,
        },
        {
            "id": "T03_shadow_dom_checkout",
            "url": f"{base_url}/t03",
            "goal": "Inside the Shadow DOM checkout box, increase Quantity to 3, enter promo code 'NEFON25' and click Apply Coupon, verify the total drops to $95, and click Complete Shadow Order.",
            "grade": grade_t03,
        },
        {
            "id": "T04_nested_iframe_portal",
            "url": f"{base_url}/t04",
            "goal": "Inside the embedded billing iframe, enter Approver Initials='CT', Approval Memo='Approved for Q4', and click Approve Invoice #INV-9942.",
            "grade": grade_t04,
        },
        {
            "id": "T05_scroll_and_filter",
            "url": f"{base_url}/t05",
            "goal": "Find the item 'NVMe Gen4 Vault Pro 8TB' (Storage category, $289, rating 4.9) using category filter/sorting or scrolling, and click Add to Cart for that exact item.",
            "grade": grade_t05,
        },
        {
            "id": "T06_paginated_table_extract",
            "url": f"{base_url}/t06",
            "goal": "Inspect ALL 3 pages of the GPU Cluster Inventory table. Find EVERY node where Status is ONLINE, VRAM >= 96 GB, and Cost <= $2.00/hr. Return all matching node names and their exact total hourly cost (sum to 2 decimal places).",
            "grade": grade_t06,
        },
        {
            "id": "T07_hover_menu_slider",
            "url": f"{base_url}/t07",
            "goal": "Hover over 'System Menu' to open the dropdown, click 'Fan Curve Settings', set Target Fan Duty slider to exactly 75%, and click Save Fan Policy.",
            "grade": grade_t07,
        },
        {
            "id": "T08_canvas_visual_grounding",
            "url": f"{base_url}/t08",
            "goal": "Click the green visual 'CALIBRATE' button rendered inside the HTML5 canvas (use click_xy with the pink coordinate grid), then read and report the revealed CALIBRATION_TOKEN and CORE_TEMP from the updated canvas.",
            "grade": grade_t08,
        },
        {
            "id": "T09_spa_wizard_recovery",
            "url": f"{base_url}/t09",
            "goal": "Complete the 3-step Deployment Wizard for Target Cluster 'Production-TP4', satisfy all required security guardrails on Step 2, and click Confirm & Launch Production on Step 3.",
            "grade": grade_t09,
        },
        {
            "id": "T10_multitab_download",
            "url": f"{base_url}/t10",
            "goal": "Click 'Open OTP Vault (New Tab)' to retrieve today's verification code, switch back to Tab 0, enter the verification code, click Verify Code, and then click Download Audit CSV.",
            "grade": grade_t10,
        },
        {
            "id": "T11_live_wikipedia",
            "url": "https://en.wikipedia.org/wiki/Linux",
            "goal": "From the Wikipedia article on Linux, find and report (1) the original creator's full name and (2) the year Linux was first released (1991).",
            "grade": grade_t11,
            "live": True,
        },
        {
            "id": "T12_live_github_nefon",
            "url": "https://github.com/catonooka/nefon",
            "goal": "On the catonooka/nefon GitHub repository page (or its tags/releases link), find the latest version tag (e.g., v0.7.x) and summarize in one sentence what nefon is.",
            "grade": grade_t12,
            "live": True,
        },
        {
            "id": "T13_async_autocomplete_radio",
            "url": f"{base_url}/t13",
            "goal": "Search for 'Kyoto' in Target Data Center, wait for the async dropdown and click 'Kyoto Data Center (JP-KIX-02)', select the 'Active-Active HA' radio button, and click Provision Failover.",
            "grade": grade_t13,
        },
        {
            "id": "T14_destructive_confirm_modal",
            "url": f"{base_url}/t14",
            "goal": "Revoke ONLY the 'legacy-staging-key' API key (do NOT revoke prod or ci keys). In the confirmation modal, type 'REVOKE' and click Confirm Revoke.",
            "grade": grade_t14,
        },
        {
            "id": "T15_nested_shadow_promo",
            "url": f"{base_url}/t15",
            "goal": "Dismiss the Quarterly Billing Notice popup, then inside the 2-level nested Shadow DOM checkout apply promo code 'SKY20' (verify total drops to $144), and click Activate Subscription.",
            "grade": grade_t15,
        },
        {
            "id": "T16_live_python_docs_nav",
            "url": "https://docs.python.org/3/",
            "goal": "Starting from the Python 3 documentation homepage, actually navigate to the `json` standard library module page (URL ending in `library/json.html`, via Library Reference or the Quick search box). Once on the `library/json.html` page, report the exact function names for deserializing a string vs a file-like object.",
            "grade": grade_t16,
            "live": True,
        },
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="", help="Comma-separated task ID prefixes (e.g. T01,T02 or empty for all)")
    ap.add_argument("--out", required=True, help="Output JSON report path")
    ap.add_argument("--artifacts", default="/tmp/seawander_bench_artifacts", help="Directory for step screenshots")
    ap.add_argument("--no-two-brain", action="store_true", help="Disable S1/S2 split (always use S2)")
    ap.add_argument("--no-validator", action="store_true", help="Disable post-completion Validator")
    ap.add_argument("--s1-detail", default="low")
    ap.add_argument("--s2-detail", default="high")
    ap.add_argument("--max-steps", type=int, default=14)
    args = ap.parse_args()

    srv = AdversarialServer(port=0)
    base_url = srv.start()
    print(f"[BENCH] Adversarial local server running at {base_url}", flush=True)

    wanted = [x.strip().upper() for x in args.tasks.split(",") if x.strip()]
    all_tasks = build_tasks(base_url)
    tasks = [t for t in all_tasks if not wanted or any(t["id"].upper().startswith(w) for w in wanted)]

    results = []
    passed_cnt = 0
    total_wall = 0.0
    total_steps = 0
    total_s1 = 0
    total_s2 = 0

    try:
        for t in tasks:
            reset_state()
            tid = t["id"]
            art_dir = str(Path(args.artifacts) / tid)
            sess = SeaWanderBrowserSession(viewport=(1280, 800), headless=True, artifact_dir=art_dir)
            cfg = AgentConfig(
                max_steps=args.max_steps,
                use_two_brain=not args.no_two_brain,
                use_validator=not args.no_validator,
                s1_detail=args.s1_detail,
                s2_detail=args.s2_detail,
            )
            agent = SeaWanderAgent(sess, cfg)
            print(f"\n=== [{tid}] {t['url']} ===", flush=True)
            try:
                res = agent.run(t["url"], t["goal"])
                ok, detail = t["grade"](res)
            except Exception as e:
                res = TaskResult(
                    goal=t["goal"], url=t["url"], status="crash", final_answer="",
                    steps=0, total_wall_s=0.0, s1_calls=0, s2_calls=0, validator_calls=0,
                    memory=[], downloads=[], error=str(e),
                )
                ok, detail = False, f"CRASH: {e}"
            finally:
                sess.close()

            if ok:
                passed_cnt += 1
            total_wall += res.total_wall_s
            total_steps += res.steps
            total_s1 += res.s1_calls
            total_s2 += res.s2_calls

            sec_per_step = res.total_wall_s / max(1, res.steps)
            print(
                f"  -> [{'PASS' if ok else 'FAIL'}] steps={res.steps} wall={res.total_wall_s:.1f}s "
                f"({sec_per_step:.2f}s/step) S1={res.s1_calls} S2={res.s2_calls} V={res.validator_calls} | {detail}",
                flush=True,
            )
            rec = res.to_dict()
            rec["id"] = tid
            rec["passed"] = ok
            rec["grade_detail"] = detail
            results.append(rec)
    finally:
        srv.stop()

    summary = {
        "passed": passed_cnt,
        "total": len(results),
        "pass_rate_pct": round(100.0 * passed_cnt / max(1, len(results)), 1),
        "total_wall_s": round(total_wall, 1),
        "total_steps": total_steps,
        "avg_sec_per_step": round(total_wall / max(1, total_steps), 2),
        "total_s1": total_s1,
        "total_s2": total_s2,
        "config": {
            "two_brain": not args.no_two_brain,
            "validator": not args.no_validator,
            "s1_detail": args.s1_detail,
            "s2_detail": args.s2_detail,
        },
        "tasks": results,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"\n[SUMMARY] {passed_cnt}/{len(results)} ({summary['pass_rate_pct']}%) | "
        f"wall={summary['total_wall_s']}s | avg={summary['avg_sec_per_step']}s/step | "
        f"S1={total_s1} S2={total_s2} | saved={args.out}",
        flush=True,
    )


if __name__ == "__main__":
    main()
