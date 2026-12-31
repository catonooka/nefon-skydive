"""Single-source-of-truth auto-discovery from DeepSeek Harness (`~/.dsh`).

Eliminates duplicate URL / API-key configuration:
  - Reads the active `dsh` profile's `cordis.patch.yml` -> `llm-deepseek.config.baseURL` & `apiKeyEnv`
    (defaults to `DEEPSEEK_API_KEY`, the exact single key used by `dsh` itself).
  - Reads `~/.dsh/.credentials.yaml` -> `refs.<apiKeyEnv>` (live on every call, so editing the key
    or endpoint in the `dsh` Settings UI takes effect immediately for Skydive too!).
  - Auto-detects Nefon models (`deepseek-v4.1-flash-cua` + `deepseek-v4.1-flash`) or falls back cleanly
    to whatever model is configured in `dsh`.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


# Custom YAML loader/dumper that preserves Cordis `!!js` expressions safely
class _JsExpr(str):
    pass


class _CordisLoader(yaml.SafeLoader):
    pass


class _CordisDumper(yaml.SafeDumper):
    pass


def _construct_js(loader: yaml.SafeLoader, node: yaml.Node) -> _JsExpr:
    return _JsExpr(loader.construct_scalar(node))


def _represent_js(dumper: yaml.SafeDumper, data: _JsExpr) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:js", str(data))


_CordisLoader.add_constructor("tag:yaml.org,2002:js", _construct_js)
_CordisLoader.add_constructor("!js", _construct_js)
_CordisDumper.add_representer(_JsExpr, _represent_js)


def load_yaml_safe(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_CordisLoader)
    except Exception:
        return None


def dump_yaml_safe(data: Any) -> str:
    return yaml.dump(
        data,
        Dumper=_CordisDumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )


def normalize_base_url(url: str) -> str:
    u = (url or "http://127.0.0.1:8080").strip().rstrip("/")
    if u.endswith("/v1"):
        u = u[:-3].rstrip("/")
    return u


def resolve_dsh_home() -> Path:
    env_home = os.environ.get("DSH_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".dsh"


def _iter_cordis_entries(doc: Any) -> list[dict[str, Any]]:
    if not isinstance(doc, list):
        return []
    out: list[dict[str, Any]] = []
    for item in doc:
        if not isinstance(item, dict):
            continue
        if "insert" in item and isinstance(item["insert"], list):
            for sub in item["insert"]:
                if isinstance(sub, dict):
                    out.append(sub)
        else:
            out.append(item)
    return out


def _read_dsh_profile_llm(dsh_home: Path, preferred_profile: str | None = None) -> tuple[str | None, dict[str, Any], dict[str, Any]]:
    """Return (profile_name, llm_deepseek_config, agent_default_model_config)."""
    order: list[str] = []
    for cand in (preferred_profile, os.environ.get("DSH_PROFILE"), "desktop", "web", "headless"):
        if cand and cand.strip() and cand.strip() not in order:
            order.append(cand.strip())

    profiles_dir = dsh_home / "profiles"
    if profiles_dir.is_dir():
        for p in sorted(profiles_dir.iterdir()):
            if p.is_dir() and p.name not in order:
                order.append(p.name)

    for prof in order:
        patch_path = profiles_dir / prof / "cordis.patch.yml"
        if not patch_path.exists():
            continue
        doc = load_yaml_safe(patch_path)
        llm_cfg: dict[str, Any] = {}
        default_cfg: dict[str, Any] = {}
        for entry in _iter_cordis_entries(doc):
            eid = entry.get("id")
            if eid == "llm-deepseek" and isinstance(entry.get("config"), dict):
                llm_cfg = entry["config"]
            elif eid == "agent-default-model" and isinstance(entry.get("config"), dict):
                default_cfg = entry["config"]
        if llm_cfg.get("baseURL") or llm_cfg.get("apiKeyEnv") or llm_cfg.get("models"):
            return prof, llm_cfg, default_cfg
    return None, {}, {}


def read_dsh_credentials_refs(dsh_home: Path | None = None) -> dict[str, str]:
    home = dsh_home or resolve_dsh_home()
    cred_path = home / ".credentials.yaml"
    doc = load_yaml_safe(cred_path)
    if not isinstance(doc, dict):
        return {}
    refs = doc.get("refs")
    if isinstance(refs, dict):
        return {str(k): str(v).strip() for k, v in refs.items() if isinstance(v, str) and v.strip()}
    # Pre-release flat layout fallback
    return {
        str(k): str(v).strip()
        for k, v in doc.items()
        if k not in ("version", "records") and isinstance(v, str) and v.strip()
    }


def _read_legacy_env_file_key(env_name: str) -> str:
    # Optional legacy ~/.nefon-skydive/env fallback
    local_env = Path.home() / ".nefon-skydive" / "env"
    if local_env.exists():
        for el in local_env.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = el.strip()
            if s.startswith("export "):
                s = s[7:].strip()
            for target in (env_name, "DEEPSEEK_API_KEY", "NEFON_API_KEY"):
                if s.startswith(f"{target}="):
                    val = s.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val
    # Optional Linux systemd user service fallback (local nefon-dsv41 host)
    svc_path = Path.home() / ".config/systemd/user/nefon-dsv41.service"
    if svc_path.exists():
        txt = svc_path.read_text(encoding="utf-8", errors="ignore")
        for line in txt.splitlines():
            if line.startswith("EnvironmentFile="):
                ef = Path(line.split("=", 1)[1].lstrip("-").strip())
                if ef.exists():
                    for el in ef.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if el.startswith(("NEFON_API_KEY=", "DEEPSEEK_API_KEY=")):
                            val = el.split("=", 1)[1].strip().strip('"').strip("'")
                            if val:
                                return val
        m = re.search(r"--api-key[= ]([^ \n]+)", txt)
        if m:
            return m.group(1)
    return ""


@dataclass
class ResolvedDshConnection:
    base_url: str
    api_key: str
    api_key_env: str
    s1_model: str
    s2_model: str
    source_profile: str | None
    url_source: str
    key_source: str


def resolve_connection(
    profile: str | None = None,
    base_url_override: str = "",
    api_key_override: str = "",
    dsh_home: Path | None = None,
) -> ResolvedDshConnection:
    """Resolve single endpoint, single API key, and models from ~/.dsh (or explicit overrides)."""
    home = dsh_home or resolve_dsh_home()
    prof, llm_cfg, default_cfg = _read_dsh_profile_llm(home, preferred_profile=profile)
    api_key_env = str(llm_cfg.get("apiKeyEnv") or "DEEPSEEK_API_KEY").strip() or "DEEPSEEK_API_KEY"

    # 1. Base URL
    if base_url_override and base_url_override.strip():
        base_url = normalize_base_url(base_url_override)
        url_source = "override"
    elif os.environ.get("DEEPSEEK_BASE_URL", "").strip():
        base_url = normalize_base_url(os.environ["DEEPSEEK_BASE_URL"])
        url_source = "env:DEEPSEEK_BASE_URL"
    elif os.environ.get("NEFON_BASE_URL", "").strip():
        base_url = normalize_base_url(os.environ["NEFON_BASE_URL"])
        url_source = "env:NEFON_BASE_URL"
    elif llm_cfg.get("baseURL"):
        base_url = normalize_base_url(str(llm_cfg["baseURL"]))
        url_source = f"dsh:{prof}/cordis.patch.yml"
    else:
        base_url = "http://127.0.0.1:8080"
        url_source = "default"

    # 2. Single API key (matches dsh precedence: .credentials.yaml -> shell env -> legacy fallback)
    api_key = ""
    key_source = "none"
    if api_key_override and api_key_override.strip():
        api_key = api_key_override.strip()
        key_source = "override"
    else:
        refs = read_dsh_credentials_refs(home)
        for cand_ref in (api_key_env, "DEEPSEEK_API_KEY", "NEFON_API_KEY"):
            if refs.get(cand_ref):
                api_key = refs[cand_ref]
                key_source = f"dsh:.credentials.yaml({cand_ref})"
                break
        if not api_key:
            for env_name in (api_key_env, "DEEPSEEK_API_KEY", "NEFON_API_KEY", "OPENAI_API_KEY"):
                val = os.environ.get(env_name, "").strip()
                if val:
                    api_key = val
                    key_source = f"env:{env_name}"
                    break
        if not api_key:
            leg = _read_legacy_env_file_key(api_key_env)
            if leg:
                api_key = leg
                key_source = "legacy_local_env"

    # 3. Auto-select S1 / S2 models from dsh config (or explicit env overrides)
    configured_ids = [
        str(m["id"])
        for m in (llm_cfg.get("models") or [])
        if isinstance(m, dict) and m.get("id")
    ]
    default_model = str(default_cfg.get("model") or "").strip()

    s2_default = default_model or (configured_ids[0] if configured_ids else "deepseek-v4.1-flash")
    if "deepseek-v4.1-flash-cua" in configured_ids or "deepseek-v4.1-flash" in s2_default:
        s1_default = "deepseek-v4.1-flash-cua"
        if not default_model:
            s2_default = "deepseek-v4.1-flash"
    else:
        s1_default = s2_default

    s1_model = os.environ.get("SKYDIVE_S1_MODEL", "").strip() or s1_default
    s2_model = os.environ.get("SKYDIVE_S2_MODEL", "").strip() or s2_default

    return ResolvedDshConnection(
        base_url=base_url,
        api_key=api_key,
        api_key_env=api_key_env,
        s1_model=s1_model,
        s2_model=s2_model,
        source_profile=prof,
        url_source=url_source,
        key_source=key_source,
    )
