#!/usr/bin/env bash
# 1-Command Installer for SeaWander v0.5.0 (macOS Desktop + Web Browser CUA + DeepSeek Harness `dsh`)
#
# Dedicated `Nefon` Custom Provider (`NEFON_API_KEY`) · 2 Clean Models · Hidden Toggleable `seawander` Connector!
# Never touches or collides with official `DeepSeek API` (`DEEPSEEK_API_KEY`).
#
# Quick run (interactive or auto-reuses existing ~/.dsh Nefon endpoint & key):
#   curl -fsSL https://raw.githubusercontent.com/catonooka/seawander/main/scripts/install_mac_dsh.sh | bash
#
# Non-interactive run:
#   curl -fsSL https://raw.githubusercontent.com/catonooka/seawander/main/scripts/install_mac_dsh.sh | \
#     NEFON_BASE_URL="https://nefon.example.com" NEFON_API_KEY="your-nefon-key" bash
#
# Attach-only (keep your existing `dsh` LLM/model config 100% untouched, only add toggleable SeaWander):
#   curl -fsSL https://raw.githubusercontent.com/catonooka/seawander/main/scripts/install_mac_dsh.sh | \
#     bash -s -- --attach-only

set -euo pipefail

REPO_URL="${SEAWANDER_REPO_URL:-https://github.com/catonooka/seawander.git}"
INSTALL_DIR="${SEAWANDER_HOME:-$HOME/.seawander}"
VENV_DIR="$INSTALL_DIR/.venv"
ART_DIR="$INSTALL_DIR/artifacts"
DSH_HOME_DIR="${DSH_HOME:-$HOME/.dsh}"
PROFILES="${SEAWANDER_DSH_PROFILES:-${SKYDIVE_DSH_PROFILES:-web,headless}}"
SKIP_PLAYWRIGHT="${SEAWANDER_SKIP_PLAYWRIGHT:-${SKYDIVE_SKIP_PLAYWRIGHT:-0}}"
SKIP_DSH_INSTALL="${SEAWANDER_SKIP_DSH_INSTALL:-${SKYDIVE_SKIP_DSH_INSTALL:-0}}"
ATTACH_ONLY=0
HEADLESS_FLAG=""

BASE_URL_IN="${NEFON_BASE_URL:-}"
API_KEY_IN="${NEFON_API_KEY:-}"

while [ $# -gt 0 ]; do
  case "$1" in
    --base-url) BASE_URL_IN="$2"; shift 2 ;;
    --api-key) API_KEY_IN="$2"; shift 2 ;;
    --attach-only) ATTACH_ONLY=1; shift ;;
    --headless) HEADLESS_FLAG="--headless"; shift ;;
    --headed) HEADLESS_FLAG="--headed"; shift ;;
    --skip-playwright) SKIP_PLAYWRIGHT="1"; shift ;;
    --skip-dsh) SKIP_DSH_INSTALL="1"; shift ;;
    --profiles) PROFILES="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

echo "==================================================================="
echo "  SeaWander v0.5.0 Installer"
echo "  Dedicated Nefon Provider (2 Models) · Hidden Toggleable SeaWander"
echo "==================================================================="
echo ""

prompt_input() {
  local prompt_text="$1"
  local default_val="${2:-}"
  local secret="${3:-0}"
  local ans=""
  if [ -r /dev/tty ]; then
    if [ "$secret" = "1" ]; then
      printf "%s" "$prompt_text" >/dev/tty
      IFS= read -rs ans </dev/tty
      printf "\n" >/dev/tty
    else
      printf "%s" "$prompt_text" >/dev/tty
      IFS= read -r ans </dev/tty
    fi
  fi
  [ -z "$ans" ] && ans="$default_val"
  printf "%s" "$ans"
}

sanitize_key() {
  printf '%s' "$1" | tr -d '\r\n' | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//; s/^export[[:space:]]+//; s/^(DEEPSEEK|NEFON)_API_KEY=//; s/^["'"'"']//; s/["'"'"']$//'
}

# 1. Check Python >= 3.10
PYTHON_BIN=""
for cand in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      PYTHON_BIN="$(command -v "$cand")"
      break
    fi
  fi
done
if [ -z "$PYTHON_BIN" ]; then
  echo "[ERROR] Python >= 3.10 is required. On macOS install via: brew install python@3.12" >&2
  exit 1
fi
echo "[1/6] Using Python: $PYTHON_BIN ($("$PYTHON_BIN" --version))"

# 2. Create venv & install seawander
mkdir -p "$INSTALL_DIR" "$ART_DIR"
if [ ! -d "$VENV_DIR" ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python "$PYTHON_BIN" "$VENV_DIR"
  else
    "$PYTHON_BIN" -m venv "$VENV_DIR"
  fi
fi

echo "[2/6] Installing SeaWander from $REPO_URL ..."
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$VENV_DIR/bin/python" --upgrade "git+${REPO_URL}"
else
  "$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
  "$VENV_DIR/bin/pip" install --upgrade "git+${REPO_URL}"
fi

# 3. Playwright Chromium
if [ "$SKIP_PLAYWRIGHT" != "1" ]; then
  echo "[3/6] Installing Playwright Chromium browser for SeaWander Web tools..."
  "$VENV_DIR/bin/playwright" install chromium
else
  echo "[3/6] Skipping Playwright Chromium (--skip-playwright)"
fi

# 4. Install DeepSeek Harness (`@deepseek-ai/dsh@latest`) into ~/.local (no sudo / no EACCES!)
if [ "$SKIP_DSH_INSTALL" != "1" ]; then
  if command -v dsh >/dev/null 2>&1; then
    echo "[4/6] DeepSeek Harness (dsh) already installed: $(command -v dsh) ($(dsh --version 2>/dev/null || echo 'ok'))"
  elif command -v npm >/dev/null 2>&1; then
    echo "[4/6] Installing DeepSeek Harness (@deepseek-ai/dsh@latest) into ~/.local ..."
    mkdir -p "$HOME/.local"
    npm install -g --prefix "$HOME/.local" @deepseek-ai/dsh@latest || {
      echo "[WARN] Failed to install @deepseek-ai/dsh (try: npm install -g --prefix ~/.local @deepseek-ai/dsh@latest)" >&2
    }
    export PATH="$HOME/.local/bin:$PATH"
  else
    echo "[4/6] npm not found — install Node.js first (macOS: brew install node), then run: npm install -g --prefix ~/.local @deepseek-ai/dsh@latest"
  fi
else
  echo "[4/6] Skipping dsh CLI install (--skip-dsh)"
fi

# 5. Configure dedicated `Nefon` provider (`NEFON_API_KEY`, 2 clean models) + toggleable `seawander` in ~/.dsh
echo "[5/6] Configuring DeepSeek Harness (~/.dsh) non-destructively..."

EXISTING_URL="$("$VENV_DIR/bin/python" -c 'from seawander.dsh_config import resolve_connection; c = resolve_connection(); print(c.base_url if c.url_source.startswith("dsh:") else "")' 2>/dev/null || true)"
EXISTING_KEY_OK="$("$VENV_DIR/bin/python" -c 'from seawander.dsh_config import read_dsh_credentials_refs; r = read_dsh_credentials_refs(); print("1" if r.get("NEFON_API_KEY") else "")' 2>/dev/null || true)"

if [ "$ATTACH_ONLY" = "0" ]; then
  if [ -z "$BASE_URL_IN" ]; then
    if [ -n "$EXISTING_URL" ]; then
      BASE_URL_IN="$EXISTING_URL"
      echo "  -> Keeping existing Nefon endpoint: $BASE_URL_IN"
    else
      BASE_URL_IN="$(prompt_input 'Enter your Nefon server URL (e.g. https://nefon.example.com or http://127.0.0.1:8080) [http://127.0.0.1:8080]: ' 'http://127.0.0.1:8080' 0)"
    fi
  fi
  # Live-check whether existing NEFON_API_KEY actually authenticates against BASE_URL_IN
  if [ -z "$API_KEY_IN" ] && [ -n "$EXISTING_KEY_OK" ]; then
    KEY_WORKS="$("$VENV_DIR/bin/python" - "$BASE_URL_IN" <<'PY' 2>/dev/null || true
import sys, urllib.request
from seawander.dsh_config import normalize_base_url, read_dsh_credentials_refs
base = normalize_base_url(sys.argv[1])
key = read_dsh_credentials_refs().get("NEFON_API_KEY", "")
if not key:
    sys.exit(0)
req = urllib.request.Request(f"{base}/v1/models", headers={"Authorization": f"Bearer {key}", "User-Agent": "seawander/0.5"})
try:
    with urllib.request.urlopen(req, timeout=6) as r:
        if r.status == 200:
            print("1")
except Exception:
    pass
PY
)"
    if [ "$KEY_WORKS" != "1" ]; then
      echo "  -> Existing NEFON_API_KEY in ~/.dsh/.credentials.yaml did not authenticate against $BASE_URL_IN."
      EXISTING_KEY_OK=""
    fi
  fi
  if [ -z "$API_KEY_IN" ] && [ -z "$EXISTING_KEY_OK" ]; then
    API_KEY_IN="$(prompt_input 'Enter your NEFON_API_KEY (saved once in ~/.dsh/.credentials.yaml; press Enter to paste later in dsh Settings -> Models -> Nefon): ' '' 1)"
  fi
fi

API_KEY_IN="$(sanitize_key "$API_KEY_IN")"

SETUP_ARGS=(--profiles "$PROFILES" --mcp-command "$VENV_DIR/bin/seawander-mcp" --dsh-home "$DSH_HOME_DIR")
[ -n "$HEADLESS_FLAG" ] && SETUP_ARGS+=("$HEADLESS_FLAG")
if [ "$ATTACH_ONLY" = "1" ]; then
  SETUP_ARGS+=(--attach-only)
else
  [ -n "$BASE_URL_IN" ] && SETUP_ARGS+=(--base-url "$BASE_URL_IN")
fi
[ -n "$API_KEY_IN" ] && SETUP_ARGS+=(--api-key "$API_KEY_IN")

# Bootstrap `web` profile manifest if dsh is available so Connectors UI toggle can be enabled on first run
if command -v dsh >/dev/null 2>&1 && [ ! -f "$DSH_HOME_DIR/profiles/web/package.json" ]; then
  DSH_HOME="$DSH_HOME_DIR" dsh --profile web --dump-config >/dev/null 2>&1 || true
fi

"$VENV_DIR/bin/seawander-setup" "${SETUP_ARGS[@]}"

# Wire ONLY PATH into ~/.zshrc / ~/.bashrc (NO separate secret env file needed!)
SHELL_RC="$HOME/.zshrc"
if [ "$(uname -s)" != "Darwin" ] && [ -f "$HOME/.bashrc" ] && [ ! -f "$HOME/.zshrc" ]; then
  SHELL_RC="$HOME/.bashrc"
fi
MARKER="# seawander PATH"
if [ ! -f "$SHELL_RC" ] || ! grep -qF "$MARKER" "$SHELL_RC"; then
  {
    echo ""
    echo "$MARKER"
    echo "export PATH=\"$HOME/.local/bin:$VENV_DIR/bin:\$PATH\""
  } >> "$SHELL_RC"
  echo "  -> Added PATH hook to $SHELL_RC"
fi

# Clean up stale legacy ~/.seawander/env & ~/.nefon-skydive/env so single source of truth (~/.dsh) always wins
rm -f "$INSTALL_DIR/env" "$HOME/.nefon-skydive/env"

# 6. Run doctor check (reads directly from ~/.dsh!)
echo ""
echo "[6/6] Running seawander-doctor..."
set +e
DSH_HOME="$DSH_HOME_DIR" "$VENV_DIR/bin/seawander-doctor"
set -e

echo ""
echo "==================================================================="
echo "  INSTALLATION COMPLETE! (Nefon Provider · 2 Models · SeaWander)"
echo "==================================================================="
if [ "$(uname -s)" = "Darwin" ]; then
  echo ""
  echo "macOS Permissions (one-time, required for Desktop Control):"
  echo "  1. Accessibility    : open \"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility\""
  echo "  2. Screen Recording : open \"x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture\""
fi
echo ""
echo "How to use:"
echo "  • Open DeepSeek Harness Web UI :  source $SHELL_RC && dsh web"
echo "  • Or open DeepSeek Harness Desktop App (quit & reopen once with Cmd+Q)"
echo "  • 2 Clean Models under 'Nefon' (separate from official DeepSeek API):"
echo "      1) DeepSeek-V4.1-Flash          (Off / Low Auto-CoT / Medium / High / Max)"
echo "      2) DeepSeek-V4.1-Flash Unbound  (Off / Low Auto-CoT / Medium / High / Max)"
echo "  • Edit your Nefon URL or NEFON_API_KEY anytime in: dsh Settings -> Models -> Nefon"
echo "    (SeaWander automatically picks up changes live — zero extra config!)"
echo "  • Toggle SeaWander ON/OFF anytime:"
echo "      - 1-click switch inside dsh UI (Plugins -> Connectors -> seawander), OR"
echo "      - CLI: seawander-toggle off  |  seawander-toggle on  |  seawander-toggle status"
echo ""
