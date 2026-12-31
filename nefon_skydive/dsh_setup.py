#!/usr/bin/env python3
"""Non-destructive DeepSeek Harness (`dsh`) configurator & live ON/OFF toggle (`nefon-skydive-setup` / `nefon-skydive-toggle`).

Architecture (Single Endpoint · Single Key · 1-Click UI Toggle):
  - Uses ONE single DeepSeek API endpoint (`llm-deepseek.config.baseURL`) and ONE single standard key
    (`DEEPSEEK_API_KEY` stored in `~/.dsh/.credentials.yaml`), shared seamlessly by `dsh` AND `skydive`.
  - Registers `skydive` inside `mcp-manager.config.servers.skydive` for `web` & `desktop` profiles so
    users get a native 1-click ON/OFF toggle switch inside the `dsh` Plugins/MCP UI (zero restart!).
  - Registers `mcp-skydive` under `- insert:` for `headless` profile (which doesn't mount `mcp-manager`).
  - Non-destructive merge: preserves all other user plugins, MCP servers, and custom settings!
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
    read_dsh_credentials_refs,
    resolve_connection,
    resolve_dsh_home,
)


def _default_mcp_command() -> str:
    # Stay inside the active venv's bin/ directory — do NOT .resolve() sys.executable (which follows the venv symlink!)
    cand = Path(sys.executable).parent / "nefon-skydive-mcp"
    if cand.exists():
        return str(cand)
    found = shutil.which("nefon-skydive-mcp")
    if found:
        return found
    return str(cand)


def _default_nefon_models() -> list[dict[str, Any]]:
    return [
        {
            "id": "deepseek-v4.1-flash",
            "name": "DeepSeek-V4.1-Flash (Nefon TP4)",
            "contextWindow": 262144,
            "maxTokens": 32768,
            "inputModalities": ["text", "image"],
            "systemPromptUpdate": "in-history",
            "toolUpdate": "addition-only",
        },
        {
            "id": "deepseek-v4.1-flash-cua",
            "name": "DeepSeek-V4.1-Flash CUA Fast Actor (409ms Vision)",
            "contextWindow": 262144,
            "maxTokens": 8192,
            "inputModalities": ["text", "image"],
            "systemPromptUpdate": "in-history",
            "toolUpdate": "addition-only",
        },
        {
            "id": "deepseek-v4.1-flash-fast",
            "name": "DeepSeek-V4.1-Flash Fast (Subagent)",
            "contextWindow": 262144,
            "maxTokens": 16384,
            "inputModalities": ["text", "image"],
            "systemPromptUpdate": "in-history",
            "toolUpdate": "addition-only",
        },
        {
            "id": "deepseek-v4.1-flash-instant",
            "name": "DeepSeek-V4.1-Flash Instant (No-Think)",
            "contextWindow": 262144,
            "maxTokens": 8192,
            "inputModalities": ["text"],
            "systemPromptUpdate": "in-history",
            "toolUpdate": "addition-only",
        },
    ]


def write_dsh_credential(api_key: str, key_name: str = "DEEPSEEK_API_KEY", dsh_home: Path | None = None) -> Path:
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
        # Migrate flat layout cleanly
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


def _remove_legacy_skydive_entries(entries: list[Any]) -> None:
    """Remove legacy `mcp-skydive` / `mcp-server-skydive` / `mcp-manager.servers.skydive` so we keep ONE canonical row."""
    cleaned: list[Any] = []
    for item in entries:
        if isinstance(item, dict) and isinstance(item.get("insert"), list):
            kept = [
                sub
                for sub in item["insert"]
                if not (isinstance(sub, dict) and sub.get("id") in ("mcp-skydive", "mcp-server-skydive"))
            ]
            if kept:
                item["insert"] = kept
                cleaned.append(item)
        elif isinstance(item, dict) and item.get("id") == "mcp-manager" and isinstance(item.get("config"), dict):
            servers = item["config"].get("servers")
            if isinstance(servers, dict) and "skydive" in servers:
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


def _build_skydive_env(profile: str, headless: bool, artifact_dir: str) -> dict[str, str]:
    # Notice: NO duplicate URL or API key here! Skydive reads them live from ~/.dsh!
    env = {
        "DSH_PROFILE": profile,
        "SKYDIVE_HEADLESS": "1" if headless else "0",
        "SKYDIVE_BACKGROUND_MODE": "1",
        "SKYDIVE_SAFE_MODE": "1",
    }
    if artifact_dir:
        env["SKYDIVE_ARTIFACT_DIR"] = artifact_dir
    return env


def configure_profile(
    profile: str,
    *,
    dsh_home: Path | None = None,
    base_url: str | None = None,
    api_key_env: str = "DEEPSEEK_API_KEY",
    mcp_command: str | None = None,
    enabled: bool = True,
    headless: bool | None = None,
    artifact_dir: str = "",
    attach_only: bool = False,
    disable_cloud_account: bool = True,
) -> Path:
    """Non-destructively configure a `dsh` profile for single-endpoint Nefon + toggleable Skydive MCP."""
    home = dsh_home or resolve_dsh_home()
    pdir = home / "profiles" / profile
    pdir.mkdir(parents=True, exist_ok=True)
    pfile = pdir / "cordis.patch.yml"

    existing = load_yaml_safe(pfile)
    entries: list[Any] = list(existing) if isinstance(existing, list) else []

    if pfile.exists() and not any(pdir.glob("cordis.patch.yml.bak.*")):
        # Keep one clean backup of the pre-skydive file without spamming backups on every toggle
        shutil.copy2(pfile, pdir / f"cordis.patch.yml.bak.{time.strftime('%Y%m%d_%H%M%S')}")

    if headless is None:
        headless = platform.system() != "Darwin"
    cmd = mcp_command or _default_mcp_command()
    art = artifact_dir or str(Path.home() / ".nefon-skydive" / "artifacts")

    # 1. Configure single DeepSeek API endpoint (unless --attach-only keeps existing LLM untouched)
    if not attach_only and base_url:
        norm_url = normalize_base_url(base_url)
        existing_llm = _find_top_entry(entries, "llm-deepseek")
        llm_cfg = dict(existing_llm.get("config") or {}) if existing_llm else {}
        llm_cfg["baseURL"] = norm_url
        llm_cfg["apiKeyEnv"] = api_key_env
        llm_cfg.setdefault("defaultContextWindow", 262144)
        llm_cfg.setdefault("maxTokens", 32768)
        llm_cfg.setdefault("streamIdleTimeoutMs", 300000)
        llm_cfg.setdefault("reasoningEffort", "low")
        llm_cfg["models"] = _default_nefon_models()
        _upsert_top_entry(entries, {"id": "llm-deepseek", "config": llm_cfg})

        _upsert_top_entry(entries, {"id": "credentials", "disabled": False})
        if disable_cloud_account:
            _upsert_top_entry(entries, {"id": "llm-deepseek-account", "disabled": True})
        _upsert_top_entry(
            entries,
            {
                "id": "agent-default-model",
                "config": {
                    "provider": "deepseek-official",
                    "model": "deepseek-v4.1-flash",
                    "reasoningEffort": "low",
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

    # 2. Mount toggleable Skydive MCP server using dsh's native `mcp-server-skydive` row format!
    #    - Works identically across `desktop`, `web`, and `headless`.
    #    - Recognized natively by `@deepseek-ai/dsh-client-ui-connectors` (Plugins -> Connectors)
    #      so users get a live 1-click ON/OFF switch, Test connection, and Edit form right in UI!
    skydive_env = _build_skydive_env(profile, headless=headless, artifact_dir=art)
    _remove_legacy_skydive_entries(entries)

    if profile != "headless":
        # Enable the official Connectors UI bundle in package.json (if manifest exists) so the
        # native 1-click ON/OFF switch for `skydive` appears directly in Plugins -> Connectors!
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

    # Use `@deepseek-ai/dsh-mcp-manager/server` on `web`/`desktop` so `Plugins -> Connectors` shows a
    # native 1-click ON/OFF toggle switch, Test connection button, and live editor right in the UI!
    # (`headless` does not mount `mcp-manager`, so it uses `@deepseek-ai/dsh-mcp-client` directly.)
    plugin_name = "@deepseek-ai/dsh-mcp-client" if profile == "headless" else "@deepseek-ai/dsh-mcp-manager/server"
    entries.append(
        {
            "insert": [
                {
                    "id": "mcp-server-skydive",
                    "name": plugin_name,
                    "disabled": not enabled,
                    "config": {
                        "serverName": "skydive",
                        "transport": "stdio",
                        "command": cmd,
                        "args": [],
                        "env": skydive_env,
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


def get_skydive_profile_status(dsh_home: Path | None = None) -> dict[str, dict[str, Any]]:
    """Inspect Skydive enabled/disabled state & endpoint across all existing dsh profiles."""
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
        api_key_env = "DEEPSEEK_API_KEY"
        skydive_mode = "not_configured"
        skydive_enabled: bool | None = None

        for item in entries:
            if not isinstance(item, dict):
                continue
            if item.get("id") == "llm-deepseek" and isinstance(item.get("config"), dict):
                base_url = str(item["config"].get("baseURL") or "")
                api_key_env = str(item["config"].get("apiKeyEnv") or "DEEPSEEK_API_KEY")
            elif item.get("id") == "mcp-manager" and isinstance(item.get("config"), dict):
                servers = item["config"].get("servers") or {}
                if isinstance(servers, dict) and isinstance(servers.get("skydive"), dict):
                    skydive_mode = "mcp-manager (UI toggle)"
                    skydive_enabled = bool(servers["skydive"].get("enabled", True))
            elif isinstance(item.get("insert"), list):
                for sub in item["insert"]:
                    if isinstance(sub, dict) and sub.get("id") in ("mcp-skydive", "mcp-server-skydive"):
                        skydive_mode = "Connectors UI toggle" if pdir.name != "headless" else "mcp-client"
                        skydive_enabled = not bool(sub.get("disabled", False))

        out[pdir.name] = {
            "base_url": base_url,
            "api_key_env": api_key_env,
            "mode": skydive_mode,
            "enabled": skydive_enabled,
        }
    return out


def set_skydive_enabled(enabled: bool, profiles: list[str] | None = None, dsh_home: Path | None = None) -> list[str]:
    """Toggle Skydive ON/OFF across dsh profiles cleanly (preserving all other config)."""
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
                if isinstance(servers, dict) and isinstance(servers.get("skydive"), dict):
                    servers["skydive"]["enabled"] = bool(enabled)
                    changed = True
            elif isinstance(item.get("insert"), list):
                for sub in item["insert"]:
                    if isinstance(sub, dict) and sub.get("id") in ("mcp-skydive", "mcp-server-skydive"):
                        sub["disabled"] = not bool(enabled)
                        changed = True
        if changed:
            pfile.write_text(dump_yaml_safe(entries), encoding="utf-8")
            updated.append(prof)
    return updated


def setup_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Configure DeepSeek Harness (dsh) with ONE single endpoint/key + toggleable Skydive MCP"
    )
    ap.add_argument("--base-url", default="", help="Single DeepSeek/Nefon API base URL (e.g. https://sv41.dreamingengineer.com/nefon)")
    ap.add_argument("--api-key", default="", help="Single API key (stored once in ~/.dsh/.credentials.yaml as DEEPSEEK_API_KEY)")
    ap.add_argument("--api-key-env", default="DEEPSEEK_API_KEY", help="Credential ref name (default: DEEPSEEK_API_KEY)")
    ap.add_argument("--profiles", default="web,headless", help="Comma-separated dsh profiles to configure (auto-includes desktop if present)")
    ap.add_argument("--mcp-command", default="", help="Path to nefon-skydive-mcp executable")
    ap.add_argument("--headless", action="store_true", help="Run Playwright browser headless")
    ap.add_argument("--headed", action="store_true", help="Run Playwright browser visible (default on macOS)")
    ap.add_argument("--attach-only", action="store_true", help="Only attach toggleable Skydive MCP; keep existing llm-deepseek untouched")
    ap.add_argument("--disabled", action="store_true", help="Install Skydive initially toggled OFF")
    ap.add_argument("--dsh-home", default="", help="Override DSH_HOME directory")
    args = ap.parse_args(argv)

    home = Path(args.dsh_home).expanduser() if args.dsh_home else resolve_dsh_home()
    profs = [p.strip() for p in args.profiles.split(",") if p.strip()]
    if (home / "profiles" / "desktop").is_dir() and "desktop" not in profs:
        profs.append("desktop")

    # Clean up orphan `tui` directory from earlier v0.2.0 if unbootstrapped
    tui_dir = home / "profiles" / "tui"
    if tui_dir.is_dir() and not (tui_dir / "package.json").exists():
        shutil.rmtree(tui_dir, ignore_errors=True)

    # Save single API key into ~/.dsh/.credentials.yaml if provided (or in env)
    key_val = (
        args.api_key.strip()
        or os.environ.get("DEEPSEEK_API_KEY", "").strip()
        or os.environ.get("NEFON_API_KEY", "").strip()
    )
    if key_val:
        cred_file = write_dsh_credential(key_val, key_name=args.api_key_env, dsh_home=home)
        print(f"[OK] Saved single credential `{args.api_key_env}` to {cred_file} (chmod 600)")

    hl: bool | None = None
    if args.headless:
        hl = True
    elif args.headed:
        hl = False

    base_url = (
        args.base_url.strip()
        or os.environ.get("DEEPSEEK_BASE_URL", "").strip()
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
        )
        mode_lbl = "Plugins -> Connectors 1-click UI toggle" if prof != "headless" else "mcp-client"
        print(f"[OK] Configured {pf} ({mode_lbl}, skydive={'OFF' if args.disabled else 'ON'})")

    # Also update standalone patch file ~/.dsh/patches/skydive.yml for manual --patch use
    patch_dir = home / "patches"
    patch_dir.mkdir(parents=True, exist_ok=True)
    cmd = args.mcp_command or _default_mcp_command()
    is_hl = hl if hl is not None else (platform.system() != "Darwin")
    patch_doc = [
        {
            "insert": [
                {
                    "id": "mcp-skydive",
                    "name": "@deepseek-ai/dsh-mcp-client",
                    "config": {
                        "serverName": "skydive",
                        "transport": "stdio",
                        "command": cmd,
                        "args": [],
                        "env": _build_skydive_env("web", headless=is_hl, artifact_dir=str(Path.home() / ".nefon-skydive" / "artifacts")),
                        "toolCallTimeoutMs": 180000,
                        "startupTimeoutMs": 30000,
                        "toolLoading": "eager",
                        "failOnStartupError": False,
                    },
                }
            ]
        }
    ]
    (patch_dir / "skydive.yml").write_text(dump_yaml_safe(patch_doc), encoding="utf-8")
    return 0


def toggle_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Toggle nefon-skydive ON or OFF flexibly across DeepSeek Harness (dsh) profiles")
    ap.add_argument("action", choices=["on", "off", "status"], help="Turn Skydive ON, OFF, or inspect status")
    ap.add_argument("--profile", default="", help="Optional single profile name (default: all configured profiles)")
    ap.add_argument("--dsh-home", default="", help="Override DSH_HOME directory")
    args = ap.parse_args(argv)

    home = Path(args.dsh_home).expanduser() if args.dsh_home else resolve_dsh_home()
    profs = [args.profile] if args.profile else None

    if args.action in ("on", "off"):
        target_state = args.action == "on"
        updated = set_skydive_enabled(target_state, profiles=profs, dsh_home=home)
        if updated:
            print(f"[OK] Skydive turned {'ON' if target_state else 'OFF'} in profiles: {', '.join(updated)}")
            print("     (dsh web / Desktop hot-reloads mcp-manager live — no restart needed!)")
        else:
            print("[WARN] No configured dsh profiles found with skydive. Run `nefon-skydive-setup` first.")
            return 1

    conn = resolve_connection(dsh_home=home)
    statuses = get_skydive_profile_status(dsh_home=home)
    print(f"Single Endpoint : {conn.base_url} ({conn.url_source})")
    print(f"Single API Key  : {'configured' if conn.api_key else 'NOT SET'} ({conn.key_source}, ref={conn.api_key_env})")
    print(f"Models (S1/S2)  : {conn.s1_model} / {conn.s2_model}")
    for pname, info in statuses.items():
        st = "ON" if info["enabled"] is True else ("OFF" if info["enabled"] is False else "NOT ATTACHED")
        print(f"  - profile `{pname}`: skydive={st} [{info['mode']}] | baseURL={info['base_url'] or '(default)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(setup_main())
