#!/usr/bin/env python3
"""Non-destructive DeepSeek Harness (`dsh`) configurator & live ON/OFF toggle (`seawander-setup` / `seawander-toggle`).

Clean SeaWander Architecture (Dedicated `Nefon` Provider · 2 Clean Models · Hidden Toggleable SeaWander):
  - Registers a dedicated custom provider **`Nefon`** via `@deepseek-ai/dsh-llm-pi-ai` (`providers.nefon`,
    `api: openai-completions`, `baseURL: <url>/v1`, `apiKeyEnv: NEFON_API_KEY`).
    Leaves official **DeepSeek API** (`llm-deepseek` / `DEEPSEEK_API_KEY`) 100% untouched — ZERO key collision!
  - Exposes **EXACTLY 2 models** under `Nefon` (each with native `Off / Low / Medium / High / Max` effort selector):
      1. `DeepSeek-V4.1-Flash` (`deepseek-v4.1-flash`) — normal mode (with Layer-1 Auto-CoT on `Low`)
      2. `DeepSeek-V4.1-Flash Unbound` (`deepseek-v4.1-flash-unbound`) — Unbound runtime switch mode
  - Keeps **SeaWander** cleanly hidden in the background as a toggleable Connector (`Plugins -> Connectors -> seawander`
    with 1-click ON/OFF switch, `Test connection`, `Edit`), auto-reading `Nefon`'s single endpoint + `NEFON_API_KEY`
    live from `~/.dsh` so it works identically regardless of which model you select in `dsh`.
  - Clean migration: automatically removes legacy `llm-deepseek` Nefon overrides and previous `skydive` connector rows,
    restoring official `DeepSeek API` to clean defaults while preserving all other user plugins & providers!
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from .dsh_config import (
    dump_yaml_safe,
    load_yaml_safe,
    normalize_base_url,
    resolve_connection,
    resolve_dsh_home,
    to_openai_v1_url,
)

_CONNECTOR_IDS = ("mcp-server-seawander", "mcp-seawander", "mcp-server-skydive", "mcp-skydive")

SEAWANDER_ROUTING_SUFFIX = (
    "DEPTH & THOROUGHNESS POLICY (ADAPTIVE TO COMPLEXITY):\n"
    "- Simple/factual questions or quick 1-line commands -> answer directly and concisely.\n"
    "- Plans (`/plan`, `lên plan`, `lập kế hoạch`, `thiết kế`), system upgrades, root-cause investigations, "
    "CRUD/multi-file implementations, or UI/API/database specs -> NEVER merely paraphrase the user's request! "
    "Think thoroughly and deliver concrete, deeply detailed architecture, exact data/API contracts, UI states & interactions, "
    "edge cases, failure/rollback handling, and an explicit automated test/verification plan.\n\n"
    "AUTOMATIC TOOL ROUTING FOR BROWSER & DESKTOP TASKS (SeaWander):\n"
    "- When the user asks in natural language (Vietnamese or English) to open a website/Chrome/browser, "
    "enter data from an Excel (.xlsx) or CSV file into a web form, filter/sum multi-page web tables, "
    "handle popups/tabs/OTP, or download reports from a web portal: IMMEDIATELY delegate in ONE call to "
    "`mcp__seawander__run_task` (pass the spreadsheet path in `data_file` if provided). Do NOT use `web_fetch` "
    "or slow built-in `computer_use`/`cua_run_code` for interactive web tasks, and NEVER ask the user to manually enable SeaWander.\n"
    "- When the user asks to operate a native desktop app (Calculator, Notes, Finder, Settings, etc.): "
    "IMMEDIATELY call `mcp__seawander__desktop_live_task` in ONE call (never slow built-in `computer_use`).\n"
    "- When the user asks to point out or guide where a button/setting is without clicking: call `mcp__seawander__desktop_guide`.\n"
    "- Respect Two-Phase Safety Gate: destructive actions (Delete All / Xóa toàn bộ / Pay / Transfer) ALWAYS pause first "
    "with `status='needs_confirmation'` and a `confirmation_token`. When paused, STOP calling tools immediately and ask the user "
    "to explicitly confirm in their next reply before retrying with that `confirmation_token`."
)


def _default_mcp_command() -> str:
    # Stay inside the active venv's bin/ directory — do NOT .resolve() sys.executable (which follows the venv symlink!)
    cand = Path(sys.executable).parent / "seawander-mcp"
    if cand.exists():
        return str(cand)
    found = shutil.which("seawander-mcp")
    if found:
        return found
    return str(cand)


def _default_nefon_models() -> list[dict[str, Any]]:
    """Exactly 2 clean Nefon models with native Off / Low / Medium / High / Max reasoning selector."""
    efforts = {
        "off": None,
        "low": "low",
        "medium": "medium",
        "high": "high",
        "max": "max",
    }
    return [
        {
            "id": "deepseek-v4.1-flash",
            "name": "DeepSeek-V4.1-Flash",
            "contextWindow": 262144,
            "maxTokens": 32768,
            "input": ["text", "image"],
            "reasoningEfforts": dict(efforts),
        },
        {
            "id": "deepseek-v4.1-flash-unbound",
            "name": "DeepSeek-V4.1-Flash Unbound",
            "contextWindow": 262144,
            "maxTokens": 32768,
            "input": ["text", "image"],
            "reasoningEfforts": dict(efforts),
        },
    ]


def _build_nefon_provider_profile(base_url: str, api_key_env: str = "NEFON_API_KEY") -> dict[str, Any]:
    return {
        "displayName": "Nefon",
        "apiKeyEnv": api_key_env,
        "api": "openai-completions",
        "baseURL": to_openai_v1_url(base_url),
        "compat": {
            "thinkingFormat": "deepseek",
            "supportsReasoningEffort": True,
            "supportsDeveloperRole": False,
            "supportsUsageInStreaming": True,
            "requiresReasoningContentOnAssistantMessages": True,
        },
        "models": _default_nefon_models(),
    }


def write_dsh_credential(api_key: str, key_name: str = "NEFON_API_KEY", dsh_home: Path | None = None) -> Path:
    """Safely upsert `refs.<key_name>` in `~/.dsh/.credentials.yaml` (chmod 600, preserves all other keys)."""
    home = dsh_home or resolve_dsh_home()
    home.mkdir(parents=True, exist_ok=True)
    cred_path = home / ".credentials.yaml"
    doc = load_yaml_safe(cred_path)
    if not isinstance(doc, dict):
        doc = {}
    refs: dict[str, Any] = {}
    if isinstance(doc.get("refs"), dict):
        refs = dict(doc["refs"])
    else:
        for k, v in doc.items():
            if k not in ("version", "records") and isinstance(v, str) and v.strip():
                refs[k] = v.strip()

    refs[key_name] = api_key.strip()
    out_doc: dict[str, Any] = {"version": 1, "refs": refs}
    if isinstance(doc.get("records"), dict):
        out_doc["records"] = doc["records"]

    cred_path.write_text(dump_yaml_safe(out_doc), encoding="utf-8")
    os.chmod(cred_path, 0o600)
    return cred_path


def _find_top_entry(entries: list[Any], entry_id: str) -> dict[str, Any] | None:
    for item in entries:
        if isinstance(item, dict) and item.get("id") == entry_id:
            return item
    return None


def _upsert_top_entry(entries: list[Any], entry: dict[str, Any]) -> None:
    eid = entry["id"]
    for i, item in enumerate(entries):
        if isinstance(item, dict) and item.get("id") == eid:
            entries[i] = entry
            return
    entries.append(entry)


def _cleanup_legacy_nefon_deepseek_override(entries: list[Any]) -> bool:
    """Remove stale `llm-deepseek` entries that injected Nefon models into official DeepSeek API.

    Preserves `llm-deepseek` untouched if the user configured it for their own real DeepSeek Cloud endpoint.
    """
    removed = False
    kept: list[Any] = []
    for item in entries:
        if isinstance(item, dict) and item.get("id") == "llm-deepseek" and isinstance(item.get("config"), dict):
            cfg = item["config"]
            models = cfg.get("models") or []
            mids = [str(m.get("id") or "") for m in models if isinstance(m, dict)]
            burl = str(cfg.get("baseURL") or "").lower()
            is_legacy_nefon = any(mid.startswith("deepseek-v4.1-flash") for mid in mids) or (
                "/nefon" in burl or "127.0.0.1:8080" in burl or "localhost:8080" in burl
            )
            if is_legacy_nefon:
                removed = True
                continue
        kept.append(item)
    entries[:] = kept
    return removed


def _remove_legacy_connector_entries(entries: list[Any]) -> None:
    """Remove duplicate or legacy SeaWander / pre-rename connector entries so we keep ONE canonical row."""
    cleaned: list[Any] = []
    for item in entries:
        if isinstance(item, dict) and isinstance(item.get("insert"), list):
            kept = [
                sub
                for sub in item["insert"]
                if not (isinstance(sub, dict) and sub.get("id") in _CONNECTOR_IDS)
            ]
            if kept:
                item["insert"] = kept
                cleaned.append(item)
        elif isinstance(item, dict) and item.get("id") == "mcp-manager" and isinstance(item.get("config"), dict):
            servers = item["config"].get("servers")
            if isinstance(servers, dict):
                servers.pop("seawander", None)
                servers.pop("skydive", None)
                if not servers:
                    item["config"].pop("servers", None)
                if not item["config"]:
                    continue
            cleaned.append(item)
        elif isinstance(item, dict) and item.get("id") == "client-ui-connectors":
            continue
        else:
            cleaned.append(item)
    entries[:] = cleaned


def _build_seawander_env(
    profile: str,
    headless: bool,
    artifact_dir: str,
    mcp_mode: str = "direct_handoff",
) -> dict[str, str]:
    # Zero duplicate URL or API key here — SeaWander reads them live from ~/.dsh (Nefon provider + NEFON_API_KEY)!
    env = {
        "DSH_PROFILE": profile,
        "SEAWANDER_MCP_MODE": mcp_mode,
        "SEAWANDER_HEADLESS": "1" if headless else "0",
        "SEAWANDER_BACKGROUND_MODE": "1",
        "SEAWANDER_SAFE_MODE": "1",
    }
    if artifact_dir:
        env["SEAWANDER_ARTIFACT_DIR"] = artifact_dir
    return env


def _set_routing_prompt_and_cua(
    entries: list[Any],
    *,
    profile: str,
    enabled: bool,
    disable_builtin_cua: bool = True,
) -> None:
    """Configure dsh system-prompt routing suffix and disable slow built-in Computer Use when SeaWander is ON."""
    # 1. Update `system-prompt.personaSuffix` cleanly while preserving `personaPrefix`
    existing_sp = _find_top_entry(entries, "system-prompt")
    if enabled:
        sp_cfg = dict(existing_sp.get("config") or {}) if isinstance(existing_sp, dict) else {}
        if not sp_cfg.get("personaPrefix"):
            sp_cfg["personaPrefix"] = "You are a coding agent powered by the {{model}} model."
        sp_cfg["personaSuffix"] = SEAWANDER_ROUTING_SUFFIX
        _upsert_top_entry(entries, {"id": "system-prompt", "config": sp_cfg})
    elif isinstance(existing_sp, dict) and isinstance(existing_sp.get("config"), dict):
        sp_cfg = dict(existing_sp["config"])
        if sp_cfg.get("personaSuffix") == SEAWANDER_ROUTING_SUFFIX:
            sp_cfg.pop("personaSuffix", None)
        if sp_cfg.get("personaPrefix") == "You are a coding agent powered by the {{model}} model." and len(sp_cfg) == 1:
            sp_cfg.pop("personaPrefix", None)
        if sp_cfg:
            existing_sp["config"] = sp_cfg
        else:
            entries[:] = [e for e in entries if not (isinstance(e, dict) and e.get("id") == "system-prompt")]

    # 2. In GUI profiles (web/desktop), turn OFF dsh's slow built-in `ui-cua` so it never hijacks SeaWander!
    if profile != "headless" and disable_builtin_cua:
        if enabled:
            existing_cua = _find_top_entry(entries, "ui-cua")
            cua_cfg = dict(existing_cua.get("config") or {}) if isinstance(existing_cua, dict) else {}
            cua_cfg["enabled"] = False
            _upsert_top_entry(entries, {"id": "ui-cua", "config": cua_cfg})


def configure_profile(
    profile: str,
    *,
    dsh_home: Path | None = None,
    base_url: str | None = None,
    api_key_env: str = "NEFON_API_KEY",
    mcp_command: str | None = None,
    enabled: bool = True,
    headless: bool | None = None,
    artifact_dir: str = "",
    attach_only: bool = False,
    disable_cloud_account: bool = True,
    mcp_mode: str = "direct_handoff",
    disable_builtin_cua: bool = True,
) -> Path:
    """Non-destructively configure a `dsh` profile with dedicated `Nefon` provider (2 models) + toggleable SeaWander."""
    home = dsh_home or resolve_dsh_home()
    pdir = home / "profiles" / profile
    pdir.mkdir(parents=True, exist_ok=True)
    pfile = pdir / "cordis.patch.yml"

    existing = load_yaml_safe(pfile)
    entries: list[Any] = list(existing) if isinstance(existing, list) else []

    if pfile.exists() and not any(pdir.glob("cordis.patch.yml.bak.*")):
        shutil.copy2(pfile, pdir / f"cordis.patch.yml.bak.{time.strftime('%Y%m%d_%H%M%S')}")

    if headless is None:
        headless = platform.system() != "Darwin"
    cmd = mcp_command or _default_mcp_command()
    art = artifact_dir or str(Path.home() / ".seawander" / "artifacts")

    # 1. Configure dedicated custom `Nefon` provider under `llm-pi-ai` (never overrides official `DeepSeek API`!)
    if not attach_only and base_url:
        _cleanup_legacy_nefon_deepseek_override(entries)

        existing_piai = _find_top_entry(entries, "llm-pi-ai")
        piai_cfg = dict(existing_piai.get("config") or {}) if existing_piai else {}
        providers = dict(piai_cfg.get("providers") or {}) if isinstance(piai_cfg.get("providers"), dict) else {}
        providers["nefon"] = _build_nefon_provider_profile(base_url, api_key_env=api_key_env)
        piai_cfg["providers"] = providers
        _upsert_top_entry(entries, {"id": "llm-pi-ai", "config": piai_cfg})

        _upsert_top_entry(entries, {"id": "credentials", "disabled": False})
        if disable_cloud_account:
            _upsert_top_entry(entries, {"id": "llm-deepseek-account", "disabled": True})

        _upsert_top_entry(
            entries,
            {
                "id": "agent-default-model",
                "config": {
                    "provider": "nefon",
                    "model": "deepseek-v4.1-flash",
                    "reasoningEffort": "high",
                },
            },
        )
        if _find_top_entry(entries, "session-title-llm") is None:
            _upsert_top_entry(
                entries,
                {
                    "id": "session-title-llm",
                    "config": {
                        "targetWords": 5,
                        "targetCjkCharacters": 10,
                        "maxInputBytes": 4096,
                        "maxOutputTokens": 32,
                        "timeoutMs": 30000,
                    },
                },
            )

    # 2. Mount hidden, cleanly toggleable SeaWander MCP Connector (`Plugins -> Connectors -> seawander`)
    seawander_env = _build_seawander_env(profile, headless=headless, artifact_dir=art, mcp_mode=mcp_mode)
    _remove_legacy_connector_entries(entries)
    _set_routing_prompt_and_cua(
        entries,
        profile=profile,
        enabled=enabled,
        disable_builtin_cua=disable_builtin_cua,
    )

    if profile != "headless":
        pkg_path = pdir / "package.json"
        if pkg_path.exists():
            try:
                pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
                bundles = pkg.setdefault("dsh", {}).setdefault("profile", {}).setdefault("bundles", [])
                if isinstance(bundles, list) and "@deepseek-ai/dsh-client-ui-connectors" not in bundles:
                    bundles.append("@deepseek-ai/dsh-client-ui-connectors")
                    pkg_path.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")
            except Exception:
                pass

    plugin_name = "@deepseek-ai/dsh-mcp-client" if profile == "headless" else "@deepseek-ai/dsh-mcp-manager/server"
    entries.append(
        {
            "insert": [
                {
                    "id": "mcp-server-seawander",
                    "name": plugin_name,
                    "disabled": not enabled,
                    "config": {
                        "serverName": "seawander",
                        "transport": "stdio",
                        "command": cmd,
                        "args": [],
                        "env": seawander_env,
                        "toolCallTimeoutMs": 180000,
                        "startupTimeoutMs": 30000,
                        "toolLoading": "eager",
                    },
                }
            ]
        }
    )

    pfile.write_text(dump_yaml_safe(entries), encoding="utf-8")
    return pfile


def get_seawander_profile_status(dsh_home: Path | None = None) -> dict[str, dict[str, Any]]:
    """Inspect SeaWander enabled/disabled state & Nefon endpoint across all existing dsh profiles."""
    home = dsh_home or resolve_dsh_home()
    profiles_dir = home / "profiles"
    out: dict[str, dict[str, Any]] = {}
    if not profiles_dir.is_dir():
        return out
    for pdir in sorted(profiles_dir.iterdir()):
        if not pdir.is_dir():
            continue
        pfile = pdir / "cordis.patch.yml"
        if not pfile.exists():
            continue
        entries = load_yaml_safe(pfile)
        if not isinstance(entries, list):
            continue
        base_url = ""
        api_key_env = "NEFON_API_KEY"
        provider_id = ""
        model_count = 0
        sw_mode = "not_configured"
        sw_enabled: bool | None = None

        for item in entries:
            if not isinstance(item, dict):
                continue
            if item.get("id") == "llm-pi-ai" and isinstance(item.get("config"), dict):
                pmap = item["config"].get("providers") or {}
                if isinstance(pmap, dict):
                    nefon_cfg = pmap.get("nefon")
                    if isinstance(nefon_cfg, dict):
                        provider_id = "nefon"
                        base_url = normalize_base_url(str(nefon_cfg.get("baseURL") or ""))
                        api_key_env = str(nefon_cfg.get("apiKeyEnv") or "NEFON_API_KEY")
                        model_count = len(nefon_cfg.get("models") or [])
            elif item.get("id") == "llm-deepseek" and isinstance(item.get("config"), dict) and not provider_id:
                provider_id = "deepseek-official (legacy)"
                base_url = normalize_base_url(str(item["config"].get("baseURL") or ""))
                api_key_env = str(item["config"].get("apiKeyEnv") or "DEEPSEEK_API_KEY")
                model_count = len(item["config"].get("models") or [])
            elif item.get("id") == "mcp-manager" and isinstance(item.get("config"), dict):
                servers = item["config"].get("servers") or {}
                if isinstance(servers, dict):
                    for key in ("seawander", "skydive"):
                        if isinstance(servers.get(key), dict):
                            sw_mode = "mcp-manager (UI toggle)"
                            sw_enabled = bool(servers[key].get("enabled", True))
            elif isinstance(item.get("insert"), list):
                for sub in item["insert"]:
                    if isinstance(sub, dict) and sub.get("id") in _CONNECTOR_IDS:
                        sw_mode = "Connectors UI toggle" if pdir.name != "headless" else "mcp-client"
                        sw_enabled = not bool(sub.get("disabled", False))

        out[pdir.name] = {
            "provider": provider_id or "none",
            "base_url": base_url,
            "api_key_env": api_key_env,
            "model_count": model_count,
            "mode": sw_mode,
            "enabled": sw_enabled,
        }
    return out


def set_seawander_enabled(enabled: bool, profiles: list[str] | None = None, dsh_home: Path | None = None) -> list[str]:
    """Toggle SeaWander ON/OFF across dsh profiles cleanly (preserving all other config)."""
    home = dsh_home or resolve_dsh_home()
    profiles_dir = home / "profiles"
    if not profiles_dir.is_dir():
        return []
    targets = profiles or [p.name for p in sorted(profiles_dir.iterdir()) if p.is_dir()]
    updated: list[str] = []
    for prof in targets:
        pfile = profiles_dir / prof / "cordis.patch.yml"
        if not pfile.exists():
            continue
        entries = load_yaml_safe(pfile)
        if not isinstance(entries, list):
            continue
        changed = False
        for item in entries:
            if not isinstance(item, dict):
                continue
            if item.get("id") == "mcp-manager" and isinstance(item.get("config"), dict):
                servers = item["config"].get("servers")
                if isinstance(servers, dict):
                    for key in ("seawander", "skydive"):
                        if isinstance(servers.get(key), dict):
                            servers[key]["enabled"] = bool(enabled)
                            changed = True
            elif isinstance(item.get("insert"), list):
                for sub in item["insert"]:
                    if isinstance(sub, dict) and sub.get("id") in _CONNECTOR_IDS:
                        sub["disabled"] = not bool(enabled)
                        changed = True
        if changed:
            _set_routing_prompt_and_cua(entries, profile=prof, enabled=bool(enabled), disable_builtin_cua=False)
            pfile.write_text(dump_yaml_safe(entries), encoding="utf-8")
            updated.append(prof)
    return updated


def setup_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Configure DeepSeek Harness (dsh) with dedicated Nefon provider (2 clean models) + toggleable SeaWander Connector"
    )
    ap.add_argument("--base-url", default="", help="Nefon server URL (e.g. https://nefon.example.com)")
    ap.add_argument("--api-key", default="", help="Nefon API key (stored once in ~/.dsh/.credentials.yaml as NEFON_API_KEY)")
    ap.add_argument("--api-key-env", default="NEFON_API_KEY", help="Credential ref name (default: NEFON_API_KEY)")
    ap.add_argument("--profiles", default="web,headless", help="Comma-separated dsh profiles to configure (auto-includes desktop if present)")
    ap.add_argument("--mcp-command", default="", help="Path to seawander-mcp executable")
    ap.add_argument("--headless", action="store_true", help="Run Playwright browser headless")
    ap.add_argument("--headed", action="store_true", help="Run Playwright browser visible (default on macOS)")
    ap.add_argument("--attach-only", action="store_true", help="Only attach toggleable SeaWander Connector; keep existing LLM providers untouched")
    ap.add_argument("--keep-cloud-account", action="store_true", help="Keep DeepSeek Cloud Account provider enabled")
    ap.add_argument("--keep-builtin-cua", action="store_true", help="Keep dsh built-in Computer Use (ui-cua) enabled alongside SeaWander")
    ap.add_argument("--mcp-mode", choices=["direct_handoff", "full"], default="direct_handoff", help="SeaWander MCP tool surface (default: direct_handoff)")
    ap.add_argument("--disabled", action="store_true", help="Install SeaWander initially toggled OFF")
    ap.add_argument("--dsh-home", default="", help="Override DSH_HOME directory")
    args = ap.parse_args(argv)

    home = Path(args.dsh_home).expanduser() if args.dsh_home else resolve_dsh_home()
    profs = [p.strip() for p in args.profiles.split(",") if p.strip()]
    if (home / "profiles" / "desktop").is_dir() and "desktop" not in profs:
        profs.append("desktop")

    # Clean up orphan `tui` directory if unbootstrapped
    tui_dir = home / "profiles" / "tui"
    if tui_dir.is_dir() and not (tui_dir / "package.json").exists():
        shutil.rmtree(tui_dir, ignore_errors=True)

    # Save single NEFON_API_KEY into ~/.dsh/.credentials.yaml if provided (never overwrites DEEPSEEK_API_KEY!)
    key_val = args.api_key.strip() or os.environ.get("NEFON_API_KEY", "").strip()
    if key_val:
        cred_file = write_dsh_credential(key_val, key_name=args.api_key_env, dsh_home=home)
        print(f"[OK] Saved dedicated credential `{args.api_key_env}` to {cred_file} (chmod 600)")

    hl: bool | None = None
    if args.headless:
        hl = True
    elif args.headed:
        hl = False

    base_url = (
        args.base_url.strip()
        or os.environ.get("NEFON_BASE_URL", "").strip()
        or None
    )

    for prof in profs:
        pf = configure_profile(
            prof,
            dsh_home=home,
            base_url=base_url,
            api_key_env=args.api_key_env,
            mcp_command=args.mcp_command or None,
            enabled=not args.disabled,
            headless=hl,
            attach_only=args.attach_only,
            disable_cloud_account=not args.keep_cloud_account,
            mcp_mode=args.mcp_mode,
            disable_builtin_cua=not args.keep_builtin_cua,
        )
        mode_lbl = "Plugins -> Connectors 1-click UI toggle" if prof != "headless" else "mcp-client"
        print(f"[OK] Configured {pf} (provider=Nefon [2 models], {mode_lbl}, seawander={'OFF' if args.disabled else 'ON'})")

    # Update standalone patch file ~/.dsh/patches/seawander.yml & clean up pre-rename skydive.yml
    patch_dir = home / "patches"
    patch_dir.mkdir(parents=True, exist_ok=True)
    stale_patch = patch_dir / "skydive.yml"
    if stale_patch.exists():
        stale_patch.unlink(missing_ok=True)

    cmd = args.mcp_command or _default_mcp_command()
    is_hl = hl if hl is not None else (platform.system() != "Darwin")
    patch_doc = [
        {
            "insert": [
                {
                    "id": "mcp-seawander",
                    "name": "@deepseek-ai/dsh-mcp-client",
                    "config": {
                        "serverName": "seawander",
                        "transport": "stdio",
                        "command": cmd,
                        "args": [],
                        "env": _build_seawander_env("web", headless=is_hl, artifact_dir=str(Path.home() / ".seawander" / "artifacts"), mcp_mode=args.mcp_mode),
                        "toolCallTimeoutMs": 180000,
                        "startupTimeoutMs": 30000,
                        "toolLoading": "eager",
                        "failOnStartupError": False,
                    },
                }
            ]
        }
    ]
    (patch_dir / "seawander.yml").write_text(dump_yaml_safe(patch_doc), encoding="utf-8")
    return 0


def toggle_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Toggle SeaWander ON or OFF flexibly across DeepSeek Harness (dsh) profiles")
    ap.add_argument("action", choices=["on", "off", "status"], help="Turn SeaWander ON, OFF, or inspect status")
    ap.add_argument("--profile", default="", help="Optional single profile name (default: all configured profiles)")
    ap.add_argument("--dsh-home", default="", help="Override DSH_HOME directory")
    args = ap.parse_args(argv)

    home = Path(args.dsh_home).expanduser() if args.dsh_home else resolve_dsh_home()
    profs = [args.profile] if args.profile else None

    if args.action in ("on", "off"):
        target_state = args.action == "on"
        updated = set_seawander_enabled(target_state, profiles=profs, dsh_home=home)
        if updated:
            print(f"[OK] SeaWander turned {'ON' if target_state else 'OFF'} in profiles: {', '.join(updated)}")
            print("     (dsh web / Desktop hot-reloads Connectors live — no restart needed!)")
        else:
            print("[WARN] No configured dsh profiles found with SeaWander. Run `seawander-setup` first.")
            return 1

    conn = resolve_connection(dsh_home=home)
    statuses = get_seawander_profile_status(dsh_home=home)
    print(f"Nefon Provider   : {conn.provider_id}  ->  {conn.base_url} ({conn.url_source})")
    print(f"Nefon API Key    : {'configured' if conn.api_key else 'NOT SET'} ({conn.key_source}, ref={conn.api_key_env})")
    print(f"SeaWander Model  : {conn.s1_model} (S1: no-think+low | S2: think+high)")
    for pname, info in statuses.items():
        st = "ON" if info["enabled"] is True else ("OFF" if info["enabled"] is False else "NOT ATTACHED")
        print(
            f"  - profile `{pname}`: provider={info['provider']} ({info['model_count']} models) "
            f"| seawander={st} [{info['mode']}] | baseURL={info['base_url'] or '(default)'}"
        )
    return 0
