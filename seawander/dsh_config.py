"""Single-source-of-truth auto-discovery from DeepSeek Harness (`~/.dsh`).

Zero duplicate URL / API-key configuration and zero collision with DeepSeek Cloud API:
  - Reads the dedicated custom **`Nefon`** provider (`llm-pi-ai.config.providers.nefon` or
    `@deepseek-ai/dsh-llm-pi-ai/provider`) directly from the active `dsh` profile's `cordis.patch.yml`
    (with backward-compatible fallback to legacy `llm-deepseek`).
  - Reads `~/.dsh/.credentials.yaml` -> `refs.<apiKeyEnv>` (default: `NEFON_API_KEY`) live on every call,
    so editing the key or Cloudflare endpoint inside `dsh` **Settings -> Models -> Nefon** takes effect
    immediately for SeaWander too — without touching your official `DeepSeek API` (`DEEPSEEK_API_KEY`)!
  - Uses the active Nefon model (`deepseek-v4.1-flash` or `deepseek-v4.1-flash-unbound`) seamlessly for
    both S1 (`enable_thinking=False, detail="low"`) and S2 (`enable_thinking=True, detail="high"`), so
    SeaWander works cleanly in the background regardless of which model you choose in `dsh`.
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
    """Return canonical Nefon server root URL WITHOUT trailing `/v1` or `/`."""
    u = (url or "http://127.0.0.1:8080").strip().rstrip("/")
    if u.endswith("/v1"):
        u = u[:-3].rstrip("/")
    return u


def to_openai_v1_url(url: str) -> str:
    """Return OpenAI-compatible `/v1` endpoint URL required by `dsh-llm-pi-ai` (`openai-completions`)."""
    return f"{normalize_base_url(url)}/v1"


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


def _pick_piai_provider(
    entries: list[dict[str, Any]],
    default_provider: str = "",
) -> tuple[str, dict[str, Any]]:
    """Extract dedicated `nefon` (or matching default) provider profile from `llm-pi-ai` entries."""
    providers: dict[str, dict[str, Any]] = {}
    for entry in entries:
        eid = entry.get("id")
        ename = entry.get("name")
        cfg = entry.get("config")
        if not isinstance(cfg, dict):
            continue
        if eid == "llm-pi-ai" or ename == "@deepseek-ai/dsh-llm-pi-ai":
            pmap = cfg.get("providers")
            if isinstance(pmap, dict):
                for pk, pv in pmap.items():
                    if isinstance(pv, dict):
                        providers[str(pk)] = pv
        elif ename == "@deepseek-ai/dsh-llm-pi-ai/provider" and cfg.get("provider"):
            providers[str(cfg["provider"])] = cfg

    if not providers:
        return "", {}

    # 1. Explicit `nefon` provider always wins
    if "nefon" in providers:
        return "nefon", providers["nefon"]
    # 2. Match active `agent-default-model.provider` if it lives in llm-pi-ai
    if default_provider and default_provider in providers:
        return default_provider, providers[default_provider]
    # 3. Any custom provider listing a Nefon / DeepSeek-V4.1 model
    for pk, pv in providers.items():
        mids = [str(m.get("id") or "") for m in (pv.get("models") or []) if isinstance(m, dict)]
        if any("deepseek-v4.1" in mid or "nefon" in mid for mid in mids):
            return pk, pv
    # 4. First provider that declares a baseURL
    for pk, pv in providers.items():
        if pv.get("baseURL"):
            return pk, pv
    return "", {}


def _read_dsh_profile_llm(
    dsh_home: Path,
    preferred_profile: str | None = None,
) -> tuple[str | None, str, dict[str, Any], dict[str, Any]]:
    """Return `(profile_name, provider_id, provider_config, agent_default_model_config)`."""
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
        entries = _iter_cordis_entries(doc)
        default_cfg: dict[str, Any] = {}
        legacy_deepseek_cfg: dict[str, Any] = {}
        for entry in entries:
            eid = entry.get("id")
            if eid == "agent-default-model" and isinstance(entry.get("config"), dict):
                default_cfg = entry["config"]
            elif eid == "llm-deepseek" and isinstance(entry.get("config"), dict):
                legacy_deepseek_cfg = entry["config"]

        # Prefer dedicated `llm-pi-ai` custom provider (`nefon`) over legacy `llm-deepseek`
        piai_id, piai_cfg = _pick_piai_provider(
            entries,
            default_provider=str(default_cfg.get("provider") or ""),
        )
        if piai_cfg.get("baseURL") or piai_cfg.get("apiKeyEnv") or piai_cfg.get("models"):
            return prof, piai_id, piai_cfg, default_cfg

        # Legacy v0.2/v0.3 fallback (llm-deepseek)
        if legacy_deepseek_cfg.get("baseURL") or legacy_deepseek_cfg.get("apiKeyEnv") or legacy_deepseek_cfg.get("models"):
            return prof, "deepseek-official", legacy_deepseek_cfg, default_cfg

    return None, "nefon", {}, {}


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


def _read_legacy_env_file_key(env_name: str, allow_deepseek_fallback: bool) -> str:
    targets = [env_name]
    if "NEFON_API_KEY" not in targets:
        targets.append("NEFON_API_KEY")
    if allow_deepseek_fallback and "DEEPSEEK_API_KEY" not in targets:
        targets.append("DEEPSEEK_API_KEY")

    for local_env in (Path.home() / ".seawander" / "env", Path.home() / ".nefon-skydive" / "env"):
        if local_env.exists():
            for el in local_env.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = el.strip()
                if s.startswith("export "):
                    s = s[7:].strip()
                for target in targets:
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
                        if el.startswith("NEFON_API_KEY="):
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
    provider_id: str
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
    """Resolve single Nefon endpoint, single API key, and models from ~/.dsh (or explicit overrides)."""
    home = dsh_home or resolve_dsh_home()
    prof, provider_id, llm_cfg, default_cfg = _read_dsh_profile_llm(home, preferred_profile=profile)

    default_key_env = "DEEPSEEK_API_KEY" if provider_id == "deepseek-official" else "NEFON_API_KEY"
    api_key_env = str(llm_cfg.get("apiKeyEnv") or default_key_env).strip() or default_key_env
    # Prevent colliding with official DeepSeek Cloud key when running dedicated `nefon` provider!
    allow_deepseek_fallback = provider_id == "deepseek-official" or api_key_env == "DEEPSEEK_API_KEY"

    # 1. Base URL
    if base_url_override and base_url_override.strip():
        base_url = normalize_base_url(base_url_override)
        url_source = "override"
    elif os.environ.get("NEFON_BASE_URL", "").strip():
        base_url = normalize_base_url(os.environ["NEFON_BASE_URL"])
        url_source = "env:NEFON_BASE_URL"
    elif llm_cfg.get("baseURL"):
        base_url = normalize_base_url(str(llm_cfg["baseURL"]))
        url_source = f"dsh:{prof}/cordis.patch.yml({provider_id})"
    elif allow_deepseek_fallback and os.environ.get("DEEPSEEK_BASE_URL", "").strip():
        base_url = normalize_base_url(os.environ["DEEPSEEK_BASE_URL"])
        url_source = "env:DEEPSEEK_BASE_URL"
    else:
        base_url = "http://127.0.0.1:8080"
        url_source = "default"

    # 2. Single API key (matches dsh precedence: .credentials.yaml -> shell env -> local systemd fallback)
    api_key = ""
    key_source = "none"
    if api_key_override and api_key_override.strip():
        api_key = api_key_override.strip()
        key_source = "override"
    else:
        refs = read_dsh_credentials_refs(home)
        cand_refs = [api_key_env]
        if "NEFON_API_KEY" not in cand_refs:
            cand_refs.append("NEFON_API_KEY")
        if allow_deepseek_fallback and "DEEPSEEK_API_KEY" not in cand_refs:
            cand_refs.append("DEEPSEEK_API_KEY")
        for cand_ref in cand_refs:
            if refs.get(cand_ref):
                api_key = refs[cand_ref]
                key_source = f"dsh:.credentials.yaml({cand_ref})"
                break
        if not api_key:
            env_cands = list(cand_refs)
            if allow_deepseek_fallback and "OPENAI_API_KEY" not in env_cands:
                env_cands.append("OPENAI_API_KEY")
            for env_name in env_cands:
                val = os.environ.get(env_name, "").strip()
                if val:
                    api_key = val
                    key_source = f"env:{env_name}"
                    break
        if not api_key:
            leg = _read_legacy_env_file_key(api_key_env, allow_deepseek_fallback=allow_deepseek_fallback)
            if leg:
                api_key = leg
                key_source = "legacy_local_env"

    # 3. Auto-select S1 / S2 models seamlessly from the active Nefon provider (no `-cua` dropdown clutter needed!
    #    S1 passes `enable_thinking=False` + `detail="low"` directly; S2 passes `enable_thinking=True` + `detail="high"`.)
    configured_ids = [
        str(m["id"])
        for m in (llm_cfg.get("models") or [])
        if isinstance(m, dict) and m.get("id")
    ]
    default_model = ""
    if str(default_cfg.get("provider") or "") in ("", provider_id):
        default_model = str(default_cfg.get("model") or "").strip()

    primary_model = default_model or (configured_ids[0] if configured_ids else "deepseek-v4.1-flash")
    # Internal S1/S2 CUA action loops (JSON click/type/observe) never need the Unbound sidecar;
    # stripping `-unbound` preserves CUDA-Graph sidecar baking on Nefon (~1.6x faster prefill/step)
    # while the user's outer `dsh` chat stays 100% on `DeepSeek-V4.1-Flash Unbound`!
    cua_model = primary_model[:-8] if primary_model.endswith("-unbound") else primary_model
    s1_model = os.environ.get("SEAWANDER_S1_MODEL", "").strip() or os.environ.get("SKYDIVE_S1_MODEL", "").strip() or cua_model
    s2_model = os.environ.get("SEAWANDER_S2_MODEL", "").strip() or os.environ.get("SKYDIVE_S2_MODEL", "").strip() or cua_model

    return ResolvedDshConnection(
        base_url=base_url,
        api_key=api_key,
        api_key_env=api_key_env,
        provider_id=provider_id,
        s1_model=s1_model,
        s2_model=s2_model,
        source_profile=prof,
        url_source=url_source,
        key_source=key_source,
    )
