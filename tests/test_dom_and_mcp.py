#!/usr/bin/env python3
"""Offline unit tests for SeaWander Web DOM engine, macOS Desktop Retina/AX/SafetyGate engine, and Unified MCP JSON-RPC."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench.adversarial_site import AdversarialServer, get_state, reset_state
from seawander.agent_loop import normalize_base_url
from seawander.browser_session import SeaWanderBrowserSession
from seawander.desktop_session import DesktopBackend, DesktopElement, SeaWanderDesktopSession
from seawander.dsh_config import resolve_connection
from seawander.dsh_setup import (
    configure_profile,
    get_seawander_profile_status,
    set_seawander_enabled,
    write_dsh_credential,
)
from seawander.mcp_server import SeaWanderMcpServer


class MockRetinaMacBackend(DesktopBackend):
    """Deterministic 2x Retina macOS mock backend for CI & Linux verification."""

    name = "macOS-mock"

    def __init__(self, sparse: bool = False) -> None:
        self.sparse = sparse
        self.active_app = "Finder"
        self.active_window = "Documents"
        self.events: list[tuple[str, Any]] = []
        self.screen_phase = 0
        self.fail_ax_press = False

    def check_permissions(self) -> dict[str, Any]:
        return {
            "platform": "macOS 15.3 (mock)",
            "pyobjc_ready": True,
            "accessibility": True,
            "screen_recording": True,
            "warnings": [],
        }

    def get_logical_screen_size(self) -> tuple[int, int]:
        return (1512, 982)  # MacBook Pro 14" logical size

    def capture_screen(self, app_name: str | None = None) -> tuple[Image.Image, tuple[int, int], float]:
        # 2x Retina physical capture = 3024x1964
        bg = (240, 242, 248) if self.screen_phase == 0 else (28, 34, 48)
        img = Image.new("RGB", (3024, 1964), bg)
        draw = ImageDraw.Draw(img)
        draw.rectangle([120, 120, 760, 260], fill=(40, 130, 240))
        return img, (1512, 982), 2.0

    def list_running_apps(self) -> list[dict[str, Any]]:
        return [
            {"name": self.active_app, "bundle_id": "com.apple.finder", "pid": 101, "active": True},
            {"name": "Notes", "bundle_id": "com.apple.Notes", "pid": 202, "active": False},
        ]

    def get_active_context(self) -> tuple[str, str, str, int]:
        return (self.active_app, "com.apple.finder", self.active_window, 101)

    def collect_elements(
        self,
        logical_size: tuple[int, int],
        target_app: str | None = None,
        max_elements: int = 85,
        timeout_s: float = 0.45,
    ) -> tuple[list[DesktopElement], list[str]]:
        if self.sparse:
            return [], []
        els = [
            DesktopElement(
                id=1, role="AXButton", label="New Folder", bbox=(80, 70, 120, 32), center=(140, 86),
                actions=["AXPress"], app_name=self.active_app, window_title=self.active_window, ax_ref="ref-1",
            ),
            DesktopElement(
                id=2, role="AXTextField", label="Search", bbox=(900, 70, 240, 30), center=(1020, 85),
                actions=["AXConfirm"], app_name=self.active_app, window_title=self.active_window, ax_ref="ref-2",
            ),
            DesktopElement(
                id=3, role="AXButton", label="Empty Trash", bbox=(1200, 70, 140, 32), center=(1270, 86),
                actions=["AXPress"], app_name=self.active_app, window_title=self.active_window, ax_ref="ref-3",
            ),
            DesktopElement(
                id=4, role="AXMenuButton", label="View Options", bbox=(300, 70, 110, 32), center=(355, 86),
                actions=["AXPress"], app_name=self.active_app, window_title=self.active_window, ax_ref="ref-4",
            ),
            DesktopElement(
                id=5, role="AXLink", label="iCloud Drive", bbox=(40, 180, 140, 26), center=(110, 193),
                actions=["AXPress"], app_name=self.active_app, window_title=self.active_window, ax_ref="ref-5",
            ),
        ]
        return els, []

    def ax_press(self, el: DesktopElement) -> tuple[bool, str]:
        if self.fail_ax_press:
            return False, "ax_press_failed"
        self.events.append(("ax_press", el.label))
        self.screen_phase = 1
        return True, "ax:AXPress"

    def ax_set_value(self, el: DesktopElement, text: str) -> tuple[bool, str]:
        self.events.append(("ax_set_value", (el.label, text)))
        self.screen_phase = 1
        return True, "ax:AXSetValue"

    def mouse_click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None:
        self.events.append(("mouse_click", (x, y, clicks, button)))
        self.screen_phase = 1

    def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        self.events.append(("mouse_drag", (x1, y1, x2, y2)))

    def mouse_scroll(self, direction: str, amount: int = 5, x: int | None = None, y: int | None = None) -> None:
        self.events.append(("mouse_scroll", (direction, amount, x, y)))

    def type_unicode(self, text: str) -> None:
        self.events.append(("type_unicode", text))

    def press_hotkey(self, keys: list[str]) -> None:
        self.events.append(("hotkey", keys))

    def open_or_focus_app(self, app_name: str) -> str:
        self.active_app = app_name
        self.active_window = f"{app_name} Main"
        self.screen_phase = 1
        self.events.append(("open_app", app_name))
        return f"focused:{app_name}"


def test_desktop_engine() -> None:
    # 1. URL normalization
    assert normalize_base_url("https://nefon.example.com/v1/") == "https://nefon.example.com"
    assert normalize_base_url("http://127.0.0.1:8080/") == "http://127.0.0.1:8080"

    # 2. Retina 2x logical mapping + SoM badges + Background AXPress
    be = MockRetinaMacBackend(sparse=False)
    ds = SeaWanderDesktopSession(backend=be, artifact_dir="/tmp/seawander_unit_shots", background_mode=True, safe_mode=True)
    obs = ds.observe()
    assert obs.screen_logical == (1512, 982)
    assert obs.retina_scale == 2.0
    assert obs.image_size[0] == 1440  # downsampled cleanly for fast VLM encode
    assert not obs.grid_overlay
    assert len(obs.elements) == 5
    assert "[bg-ok]" in obs.format_prompt_text()

    # Background AXPress does NOT invoke mouse_click!
    res, obs2 = ds.act_batch([{"type": "click", "id": 1}])
    assert res[0]["ok"] and res[0]["method"] == "ax:AXPress"
    assert ("ax_press", "New Folder") in be.events
    assert not any(ev[0] == "mouse_click" for ev in be.events), f"Background mode should not move mouse: {be.events}"
    assert obs2.diff.get("pixel_diff_pct", 0) > 50.0
    print("[OK] Desktop Retina 2x + SoM + Background AXPress (zero mouse hijack)")

    # 3. Self-healing fallback to mouse_click when AXPress fails
    be.fail_ax_press = True
    res, _ = ds.act_batch([{"type": "click", "id": 4}])
    assert res[0]["ok"] and res[0]["method"] == "mouse:leftx1"
    assert ("mouse_click", (355, 86, 1, "left")) in be.events
    print("[OK] Desktop AXPress -> Quartz mouse_click self-healing fallback at exact logical coords")

    # 4. Safety Gate blocks destructive "Empty Trash" unless allow_destructive=True
    be.fail_ax_press = False
    res_blk, _ = ds.act_batch([{"type": "click", "id": 3}], allow_destructive=False)
    assert not res_blk[0]["ok"] and res_blk[0].get("blocked_by_safety_gate") is True
    res_ok, _ = ds.act_batch([{"type": "click", "id": 3}], allow_destructive=True)
    assert res_ok[0]["ok"] and res_ok[0]["label"] == "Empty Trash"
    print("[OK] Desktop Safety Gate blocks destructive click & respects allow_destructive=True")

    # 5. Sparse AX automatically activates logical coordinate grid + MCP desktop tool calls
    be_sparse = MockRetinaMacBackend(sparse=True)
    mcp = SeaWanderMcpServer(desktop_backend=be_sparse)
    blocks, is_err = mcp.call_tool("desktop_observe", {})
    assert not is_err and blocks[0]["type"] == "text" and "COORDINATE GRID ACTIVE" in blocks[0]["text"]
    assert blocks[1]["type"] == "image" and blocks[1]["mimeType"] == "image/jpeg"
    blocks_apps, is_err = mcp.call_tool("desktop_apps", {})
    assert not is_err and "Finder" in blocks_apps[0]["text"]
    print("[OK] Desktop sparse-AX auto-grid + MCP desktop_observe/desktop_apps verified")


def test_dom_engine() -> None:
    srv = AdversarialServer(port=0)
    base = srv.start()
    sess = SeaWanderBrowserSession(viewport=(1280, 800), headless=True, artifact_dir="/tmp/seawander_unit_shots")
    try:
        # 1. T01 Occlusion culling: cookie modal blocks background submit button!
        obs = sess.navigate(f"{base}/t01")
        assert obs.modals, "T01 must detect blocking modal"
        labels = [e["label"] for e in obs.elements]
        assert any("Accept Essential" in l for l in labels), f"Missing modal button: {labels}"
        assert not any("Submit Priority Ticket" in l for l in labels), f"Occluded submit button leaked through modal: {labels}"
        print("[OK] T01 modal detection & occlusion culling")

        # 2. T03 Shadow DOM piercing!
        obs = sess.navigate(f"{base}/t03")
        shadow_els = [e for e in obs.elements if e.get("inShadow")]
        assert len(shadow_els) >= 5, f"Expected >=5 shadow DOM elements, got {len(shadow_els)}: {obs.elements}"
        print(f"[OK] T03 Shadow DOM pierced ({len(shadow_els)} controls)")

        # 3. T04 Nested same-origin iframe piercing!
        obs = sess.navigate(f"{base}/t04")
        iframe_els = [e for e in obs.elements if e.get("framePath")]
        assert len(iframe_els) >= 3, f"Expected >=3 iframe elements, got {len(iframe_els)}: {obs.elements}"
        print(f"[OK] T04 Iframe pierced ({len(iframe_els)} controls)")

        # 4. T07 Hover menu actuation + range slider fill!
        obs = sess.navigate(f"{base}/t07")
        menu = next(e for e in obs.elements if "System Menu" in e["label"])
        _, obs = sess.act_batch([{"type": "hover", "id": menu["id"]}])
        fan_opt = next((e for e in obs.elements if "Fan Curve" in e["label"]), None)
        assert fan_opt is not None, f"Hover failed to reveal Fan Curve Settings: {[e['label'] for e in obs.elements]}"
        _, obs = sess.act_batch([{"type": "click", "id": fan_opt["id"]}])
        slider = next(e for e in obs.elements if e.get("type") == "range")
        save_btn = next(e for e in obs.elements if "Save Fan" in e["label"])
        _, obs = sess.act_batch([
            {"type": "fill", "id": slider["id"], "text": "75"},
            {"type": "click", "id": save_btn["id"]},
        ])
        assert get_state("T07").get("duty") == 75, f"T07 slider failed: {get_state('T07')}"
        print("[OK] T07 hover menu + range slider exact fill=75")

        # 5. T08 Canvas UI detection + click_xy!
        obs = sess.navigate(f"{base}/t08")
        assert len(obs.canvases) == 1, f"T08 must detect canvas: {obs.canvases}"
        cv = obs.canvases[0]
        _, obs = sess.act_batch([{"type": "click_xy", "x": cv["x"] + 467, "y": cv["y"] + 262}])
        assert get_state("T08").get("calibrated") is True, f"T08 canvas click failed: {get_state('T08')}"
        assert obs.diff.get("pixel_diff_pct", 0) > 0.1, f"T08 pixel diff expected > 0.1%: {obs.diff}"
        print(f"[OK] T08 Canvas visual detection + click_xy + pixel_diff={obs.diff['pixel_diff_pct']:.2f}%")

        # 6. T10 Multi-tab + CSV download!
        reset_state()
        obs = sess.navigate(f"{base}/t10")
        vault_link = next(e for e in obs.elements if "Open OTP Vault" in e["label"])
        _, obs = sess.act_batch([{"type": "click", "id": vault_link["id"]}])
        assert len(obs.tabs) == 2 and obs.active_tab == 1, f"New tab auto-focus failed: tabs={obs.tabs} active={obs.active_tab}"
        assert "SKY-7391-OK" in obs.visible_text, "Vault OTP not visible in Tab 1"
        _, obs = sess.act_batch([{"type": "switch_tab", "tab_index": 0}])
        otp_in = next(e for e in obs.elements if e["tag"] == "input")
        ver_btn = next(e for e in obs.elements if "Verify Code" in e["label"])
        _, obs = sess.act_batch([
            {"type": "fill", "id": otp_in["id"], "text": "SKY-7391-OK"},
            {"type": "click", "id": ver_btn["id"]},
        ])
        dl_btn = next(e for e in obs.elements if "Download Audit CSV" in e["label"])
        _, obs = sess.act_batch([{"type": "click", "id": dl_btn["id"]}, {"type": "wait", "ms": 300}])
        assert len(obs.downloads) >= 1 and obs.downloads[0]["bytes"] > 20, f"CSV download failed: {obs.downloads}"
        print(f"[OK] T10 Multi-tab auto-switch + CSV download ({obs.downloads[0]['filename']}, {obs.downloads[0]['bytes']}B)")
    finally:
        sess.close()
        srv.stop()


def test_mcp_protocol() -> None:
    srv = AdversarialServer(port=0)
    base = srv.start()
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "seawander/mcp_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin and proc.stdout
    try:
        def rpc(obj: dict) -> dict:
            proc.stdin.write(json.dumps(obj) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            return json.loads(line)

        r1 = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
        assert r1["result"]["serverInfo"]["name"] == "seawander"
        assert r1["result"]["serverInfo"]["version"] == "1.1.1"
        assert "MANDATORY AUTO-ROUTING POLICY" in r1["result"]["instructions"]
        r2 = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tnames = [t["name"] for t in r2["result"]["tools"]]
        expected_tools = {
            "desktop_apps", "desktop_observe", "desktop_act", "desktop_run_task",
            "desktop_live_task", "desktop_guide", "jev_decide",
            "navigate", "observe", "act", "extract", "run_task", "close",
            "blender_status", "blender_exec", "blender_render_views", "blender_run_task",
            "blender_skills", "blender_forge_and_rig", "blender_qa_gate",
        }
        assert expected_tools.issubset(set(tnames)), tnames
        r_sk = rpc({"jsonrpc": "2.0", "id": 21, "method": "tools/call", "params": {"name": "blender_skills", "arguments": {"skills": ["06_blendergym_qa_gate"]}}})
        assert not r_sk["result"]["isError"] and "Silhouette IoU" in r_sk["result"]["content"][0]["text"]
        r3 = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "navigate", "arguments": {"url": f"{base}/t03"}}})
        blocks = r3["result"]["content"]
        assert blocks[0]["type"] == "text" and "(shadow)" in blocks[0]["text"]
        assert blocks[1]["type"] == "image" and blocks[1]["mimeType"] == "image/jpeg" and len(blocks[1]["data"]) > 2000
        r4 = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "desktop_apps", "arguments": {}}})
        assert not r4["result"]["isError"] and "permissions" in r4["result"]["content"][0]["text"]
        rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "close", "arguments": {}}})
        print(f"[OK] Unified MCP JSON-RPC stdio server verified ({len(tnames)} tools, native image block={len(blocks[1]['data'])} b64 chars)")

        # Verify SEAWANDER_MCP_MODE=direct_handoff exposes ONLY the 5 focused autonomous tools!
        import os as _os
        _os.environ["SEAWANDER_MCP_MODE"] = "direct_handoff"
        try:
            direct_srv = SeaWanderMcpServer(desktop_backend=MockRetinaMacBackend())
            d_list = direct_srv.handle_message({"jsonrpc": "2.0", "id": 99, "method": "tools/list"})
            d_names = {t["name"] for t in d_list["result"]["tools"]}
            assert d_names == {"run_task", "desktop_live_task", "desktop_guide", "desktop_apps", "close"}, d_names
            print(f"[OK] SEAWANDER_MCP_MODE=direct_handoff verified ({len(d_names)} focused autonomous tools, zero single-step/3D noise)")
        finally:
            _os.environ.pop("SEAWANDER_MCP_MODE", None)
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        srv.stop()


def test_single_endpoint_and_toggle() -> None:
    import os
    import tempfile
    from seawander.dsh_config import load_yaml_safe

    with tempfile.TemporaryDirectory() as td:
        dsh_home = Path(td) / ".dsh"
        # Seed:
        #   1) an existing custom MCP server (`other-mcp`)
        #   2) another existing pi-ai provider (`openai`)
        #   3) a stale v0.3 `llm-deepseek` override pointing to Nefon (must be cleaned up automatically!)
        #   4) an existing official `DEEPSEEK_API_KEY` in .credentials.yaml (must NEVER collide with NEFON_API_KEY!)
        (dsh_home / "profiles" / "web").mkdir(parents=True)
        (dsh_home / "profiles" / "web" / "cordis.patch.yml").write_text(
            "- id: llm-deepseek\n"
            "  config:\n"
            "    baseURL: https://nefon.example.com\n"
            "    models:\n"
            "      - id: deepseek-v4.1-flash\n"
            "- id: llm-pi-ai\n"
            "  config:\n"
            "    providers:\n"
            "      openai:\n"
            "        apiKeyEnv: OPENAI_API_KEY\n"
            "- id: mcp-manager\n"
            "  config:\n"
            "    servers:\n"
            "      other-mcp:\n"
            "        transport: stdio\n"
            "        command: echo\n"
            "        enabled: true\n"
            "- insert:\n"
            "    - id: mcp-server-skydive\n"
            "      name: '@deepseek-ai/dsh-mcp-manager/server'\n"
            "      config:\n"
            "        serverName: skydive\n",
            encoding="utf-8",
        )
        write_dsh_credential("cloud-deepseek-secret", key_name="DEEPSEEK_API_KEY", dsh_home=dsh_home)
        write_dsh_credential("test-nefon-key-123", key_name="NEFON_API_KEY", dsh_home=dsh_home)
        configure_profile("web", dsh_home=dsh_home, base_url="https://nefon.example.com/v1", enabled=True)
        configure_profile("headless", dsh_home=dsh_home, base_url="https://nefon.example.com", enabled=True)

        # Verify dedicated `Nefon` provider + NEFON_API_KEY auto-discovery (zero collision with DEEPSEEK_API_KEY!)
        old_env = {k: os.environ.pop(k, None) for k in ("DEEPSEEK_BASE_URL", "NEFON_BASE_URL", "DEEPSEEK_API_KEY", "NEFON_API_KEY", "OPENAI_API_KEY")}
        try:
            os.environ["DEEPSEEK_API_KEY"] = "cloud-env-must-be-ignored"
            conn = resolve_connection(profile="web", dsh_home=dsh_home)
            assert conn.provider_id == "nefon", conn
            assert conn.base_url == "https://nefon.example.com", conn
            assert conn.api_key == "test-nefon-key-123", conn
            assert conn.api_key_env == "NEFON_API_KEY", conn
            assert conn.s1_model == "deepseek-v4.1-flash" and conn.s2_model == "deepseek-v4.1-flash", conn
        finally:
            os.environ.pop("DEEPSEEK_API_KEY", None)
            for k, v in old_env.items():
                if v is not None:
                    os.environ[k] = v

        # Verify exact YAML schema: 2 models only, stale llm-deepseek & legacy skydive removed, other-mcp & openai preserved!
        web_patch = load_yaml_safe(dsh_home / "profiles" / "web" / "cordis.patch.yml")
        assert not any(isinstance(e, dict) and e.get("id") == "llm-deepseek" for e in web_patch), "legacy llm-deepseek Nefon override should be removed"
        piai = next(e["config"] for e in web_patch if isinstance(e, dict) and e.get("id") == "llm-pi-ai")
        assert "openai" in piai["providers"] and "nefon" in piai["providers"]
        nefon_p = piai["providers"]["nefon"]
        assert nefon_p["displayName"] == "Nefon"
        assert nefon_p["api"] == "openai-completions"
        assert nefon_p["baseURL"] == "https://nefon.example.com/v1"
        assert nefon_p["apiKeyEnv"] == "NEFON_API_KEY"
        assert nefon_p["compat"]["thinkingFormat"] == "deepseek"
        assert nefon_p["compat"]["supportsReasoningEffort"] is True
        mids = [m["id"] for m in nefon_p["models"]]
        assert mids == ["deepseek-v4.1-flash", "deepseek-v4.1-flash-unbound"], mids
        for m in nefon_p["models"]:
            assert m["reasoningEfforts"]["off"] is None
            assert m["reasoningEfforts"]["low"] == "low"
            assert m["reasoningEfforts"]["max"] == "max"

        web_txt = (dsh_home / "profiles" / "web" / "cordis.patch.yml").read_text(encoding="utf-8")
        assert "other-mcp:" in web_txt and "mcp-server-seawander" in web_txt
        assert "mcp-server-skydive" not in web_txt
        assert "test-nefon-key-123" not in web_txt
        assert "SEAWANDER_MCP_MODE: direct_handoff" in web_txt
        # Verify dsh built-in slow ui-cua is cleanly disabled on web profile + auto-routing personaSuffix injected!
        ui_cua = next((e for e in web_patch if isinstance(e, dict) and e.get("id") == "ui-cua"), None)
        assert ui_cua is not None and ui_cua["config"]["enabled"] is False, ui_cua
        sp_entry = next((e for e in web_patch if isinstance(e, dict) and e.get("id") == "system-prompt"), None)
        assert sp_entry is not None and "mcp__seawander__run_task" in sp_entry["config"]["personaSuffix"], sp_entry

        # Verify stripping `-unbound` for internal CUA S1/S2 loops preserves CUDA-Graph sidecar baking!
        (dsh_home / "profiles" / "web" / "cordis.patch.yml").write_text(
            (dsh_home / "profiles" / "web" / "cordis.patch.yml").read_text(encoding="utf-8").replace(
                "model: deepseek-v4.1-flash\n", "model: deepseek-v4.1-flash-unbound\n", 1
            ),
            encoding="utf-8",
        )
        conn_ub = resolve_connection(profile="web", dsh_home=dsh_home)
        assert conn_ub.s1_model == "deepseek-v4.1-flash" and conn_ub.s2_model == "deepseek-v4.1-flash", conn_ub

        # Verify toggle OFF -> ON cleanly across both `web` and `headless`!
        st0 = get_seawander_profile_status(dsh_home=dsh_home)
        assert st0["web"]["enabled"] is True and st0["headless"]["enabled"] is True, st0
        assert st0["web"]["provider"] == "nefon" and st0["web"]["model_count"] == 2, st0
        set_seawander_enabled(False, dsh_home=dsh_home)
        st1 = get_seawander_profile_status(dsh_home=dsh_home)
        assert st1["web"]["enabled"] is False and st1["headless"]["enabled"] is False, st1
        web_off_txt = (dsh_home / "profiles" / "web" / "cordis.patch.yml").read_text(encoding="utf-8")
        assert "AUTOMATIC TOOL ROUTING FOR BROWSER" not in web_off_txt
        set_seawander_enabled(True, dsh_home=dsh_home)
        st2 = get_seawander_profile_status(dsh_home=dsh_home)
        assert st2["web"]["enabled"] is True and st2["headless"]["enabled"] is True, st2
        web_on_txt = (dsh_home / "profiles" / "web" / "cordis.patch.yml").read_text(encoding="utf-8")
        assert "AUTOMATIC TOOL ROUTING FOR BROWSER" in web_on_txt
        print("[OK] Dedicated Nefon provider (2 models, zero DEEPSEEK_API_KEY collision, legacy cleanup) + SeaWander live ON/OFF toggle + auto-routing verified")


def test_spreadsheet_and_web_safety_gate() -> None:
    import tempfile
    from seawander.spreadsheet import format_spreadsheet_for_goal, load_spreadsheet_rows, write_xlsx

    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "hoa_don_vn.xlsx"
        write_xlsx(
            xp,
            headers=["MaHD", "KhachHang", "SoTien", "DanhMuc"],
            rows=[
                ["HD-001", "Nguyễn Văn Minh", 1250000, "Phần mềm"],
                ["HD-002", "Công ty TNHH Ánh Dương", 4800000, "Hạ tầng"],
            ],
            sheet_name="HoaDon",
        )
        headers, rows, meta = load_spreadsheet_rows(xp)
        assert headers == ["MaHD", "KhachHang", "SoTien", "DanhMuc"], headers
        assert len(rows) == 2 and rows[0]["KhachHang"] == "Nguyễn Văn Minh" and rows[0]["SoTien"] == "1250000", rows
        assert meta["sheet"] == "HoaDon"
        txt, n, _ = format_spreadsheet_for_goal(xp)
        assert n == 2 and "Công ty TNHH Ánh Dương" in txt and "Row 2/2" in txt

        # Verify CSV BOM UTF-8 as well
        cp = Path(td) / "orders.csv"
        cp.write_text("\ufeffID,Customer,Amount\nORD-1,Trần Thị Hoa,950000\n", encoding="utf-8")
        _, crows, _ = load_spreadsheet_rows(cp)
        assert len(crows) == 1 and crows[0]["Customer"] == "Trần Thị Hoa", crows
        print("[OK] Zero-dependency .xlsx & .csv Vietnamese UTF-8 spreadsheet reader/writer verified")

    # Verify Two-Phase Safety Gate token lifecycle (forged rejected, immediate same-turn replay rejected, delayed accepted)
    mcp_sg = SeaWanderMcpServer(desktop_backend=MockRetinaMacBackend())
    mcp_sg._min_confirm_delay_s = 0.08
    ok_forged, err_forged = mcp_sg._consume_confirmation_token("FAKE-TOKEN", "web")
    assert not ok_forged and "Invalid" in err_forged
    tok = mcp_sg._issue_confirmation_token("web", "Xóa toàn bộ dữ liệu")
    ok_fast, err_fast = mcp_sg._consume_confirmation_token(tok, "web")
    assert not ok_fast and "same turn" in err_fast
    import time as _time
    _time.sleep(0.1)
    ok_good, err_good = mcp_sg._consume_confirmation_token(tok, "web")
    assert ok_good and err_good == ""
    ok_reuse, _ = mcp_sg._consume_confirmation_token(tok, "web")
    assert not ok_reuse, "Confirmation token must be single-use!"
    print("[OK] Two-Phase Safety Gate confirmation_token anti-bypass & single-use verified")


if __name__ == "__main__":
    test_single_endpoint_and_toggle()
    test_spreadsheet_and_web_safety_gate()
    test_desktop_engine()
    test_dom_engine()
    test_mcp_protocol()
    print("ALL OFFLINE SEAWANDER DESKTOP + WEB + UNIFIED MCP TESTS PASSED!")
