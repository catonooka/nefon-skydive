#!/usr/bin/env bash
# 1-Command Installer for nefon-skydive on macOS & Linux (DeepSeek Harness `dsh` + OpenAI-Skydive Desktop + Skyvern 2.0 Web)
#
# Quick run (interactive prompts):
#   curl -fsSL https://raw.githubusercontent.com/catonooka/nefon-skydive/main/scripts/install_mac_dsh.sh | bash
#
# Non-interactive run:
#   NEFON_BASE_URL="https://nefon.yourdomain.com" NEFON_API_KEY="your-key" \
#     curl -fsSL https://raw.githubusercontent.com/catonooka/nefon-skydive/main/scripts/install_mac_dsh.sh | bash

set -euo pipefail

REPO_URL="${SKYDIVE_REPO_URL:-https://github.com/catonooka/nefon-skydive.git}"
INSTALL_DIR="${SKYDIVE_HOME:-$HOME/.nefon-skydive}"
VENV_DIR="$INSTALL_DIR/.venv"
ART_DIR="$INSTALL_DIR/artifacts"
DSH_HOME_DIR="${DSH_HOME:-$HOME/.dsh}"
PROFILES="${SKYDIVE_DSH_PROFILES:-tui web headless}"
SKIP_PLAYWRIGHT="${SKYDIVE_SKIP_PLAYWRIGHT:-0}"
HEADLESS_DEFAULT="0"
if [ "$(uname -s)" != "Darwin" ]; then
  HEADLESS_DEFAULT="1"
fi
SKYDIVE_HEADLESS_VAL="${SKYDIVE_HEADLESS:-$HEADLESS_DEFAULT}"

while [ $# -gt 0 ]; do
  case "$1" in
    --base-url) NEFON_BASE_URL="$2"; shift 2 ;;
    --api-key) NEFON_API_KEY="$2"; shift 2 ;;
    --headless) SKYDIVE_HEADLESS_VAL="1"; shift ;;
    --headed) SKYDIVE_HEADLESS_VAL="0"; shift ;;
    --skip-playwright) SKIP_PLAYWRIGHT="1"; shift ;;
    --profiles) PROFILES="$2"; shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 1 ;;
  esac
done

echo "================================================================="
echo "  nefon-skydive Installer (macOS Desktop + Skyvern 2.0 Web + dsh)"
echo "================================================================="
echo ""

# Helper to read safely even when piped via `curl | bash`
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
  if [ -z "$ans" ]; then
    ans="$default_val"
  fi
  printf "%s" "$ans"
}

# Load previous env if re-running installer
if [ -f "$INSTALL_DIR/env" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$INSTALL_DIR/env"
  set +a
fi

if [ -z "${NEFON_BASE_URL:-}" ]; then
  NEFON_BASE_URL="$(prompt_input 'Enter your running Nefon server URL (e.g. https://nefon.yourdomain.com or http://127.0.0.1:8080) [http://127.0.0.1:8080]: ' 'http://127.0.0.1:8080' 0)"
fi
# Strip trailing slash and /v1
NEFON_BASE_URL="${NEFON_BASE_URL%/}"
NEFON_BASE_URL="${NEFON_BASE_URL%/v1}"

if [ -z "${NEFON_API_KEY:-}" ]; then
  NEFON_API_KEY="$(prompt_input 'Enter NEFON_API_KEY (input hidden, press Enter if keyless): ' '' 1)"
fi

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
echo "[1/5] Using Python: $PYTHON_BIN ($("$PYTHON_BIN" --version))"

# 2. Create venv & install nefon-skydive (with macOS PyObjC Quartz/Cocoa/AX frameworks!)
mkdir -p "$INSTALL_DIR" "$ART_DIR"
if [ ! -d "$VENV_DIR" ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python "$PYTHON_BIN" "$VENV_DIR"
  else
    "$PYTHON_BIN" -m venv "$VENV_DIR"
  fi
fi

echo "[2/5] Installing nefon-skydive from $REPO_URL ..."
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$VENV_DIR/bin/python" --upgrade "git+${REPO_URL}"
else
  "$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
  "$VENV_DIR/bin/pip" install --upgrade "git+${REPO_URL}"
fi

if [ "$SKIP_PLAYWRIGHT" != "1" ]; then
  echo "[3/5] Installing Playwright Chromium browser for Skyvern 2.0 Web tools..."
  "$VENV_DIR/bin/playwright" install chromium
else
  echo "[3/5] Skipping Playwright Chromium (--skip-playwright)"
fi

# 3. Save secure env file (chmod 600 — never prints key!)
cat > "$INSTALL_DIR/env" <<EOF
export NEFON_BASE_URL="$NEFON_BASE_URL"
export NEFON_API_KEY="$NEFON_API_KEY"
export SKYDIVE_HEADLESS="$SKYDIVE_HEADLESS_VAL"
export SKYDIVE_BACKGROUND_MODE="1"
export SKYDIVE_SAFE_MODE="1"
export SKYDIVE_ARTIFACT_DIR="$ART_DIR"
EOF
chmod 600 "$INSTALL_DIR/env"

# Wire shell profile cleanly (idempotent)
SHELL_RC="$HOME/.zshrc"
if [ "$(uname -s)" != "Darwin" ] && [ -f "$HOME/.bashrc" ] && [ ! -f "$HOME/.zshrc" ]; then
  SHELL_RC="$HOME/.bashrc"
fi
MARKER="# nefon-skydive env"
if [ ! -f "$SHELL_RC" ] || ! grep -qF "$MARKER" "$SHELL_RC"; then
  {
    echo ""
    echo "$MARKER"
    echo "[ -f \"$INSTALL_DIR/env\" ] && source \"$INSTALL_DIR/env\""
    echo "export PATH=\"$VENV_DIR/bin:\$PATH\""
  } >> "$SHELL_RC"
  echo "  -> Added nefon-skydive env & PATH hook to $SHELL_RC"
fi

# 4. Generate dsh patch + configure dsh profiles (tui, web, headless)
echo "[4/5] Configuring DeepSeek Harness (dsh) profiles: $PROFILES"
mkdir -p "$DSH_HOME_DIR/patches"

cat > "$DSH_HOME_DIR/patches/skydive.yml" <<EOF
# Auto-generated by nefon-skydive installer
- insert:
    - id: mcp-skydive
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: skydive
        transport: stdio
        command: $VENV_DIR/bin/nefon-skydive-mcp
        args: []
        env:
          NEFON_BASE_URL: $NEFON_BASE_URL
          SKYDIVE_HEADLESS: '$SKYDIVE_HEADLESS_VAL'
          SKYDIVE_BACKGROUND_MODE: '1'
          SKYDIVE_SAFE_MODE: '1'
          SKYDIVE_ARTIFACT_DIR: $ART_DIR
        toolCallTimeoutMs: 180000
        startupTimeoutMs: 30000
        toolLoading: eager
        failOnStartupError: true
EOF

for prof in $PROFILES; do
  PDIR="$DSH_HOME_DIR/profiles/$prof"
  mkdir -p "$PDIR"
  PFILE="$PDIR/cordis.patch.yml"
  if [ -f "$PFILE" ]; then
    cp "$PFILE" "${PFILE}.bak.$(date +%Y%m%d_%H%M%S)"
  fi
  cat > "$PFILE" <<EOF
# Auto-configured by nefon-skydive installer (backup saved if previous file existed)
- id: llm-deepseek
  config:
    baseURL: $NEFON_BASE_URL
    apiKeyEnv: NEFON_API_KEY
    defaultContextWindow: 262144
    maxTokens: 32768
    streamIdleTimeoutMs: 300000
    reasoningEffort: low
    models:
      - id: deepseek-v4.1-flash
        name: DeepSeek-V4.1-Flash (Nefon TP4)
        contextWindow: 262144
        maxTokens: 32768
        inputModalities:
          - text
          - image
        systemPromptUpdate: in-history
        toolUpdate: addition-only
      - id: deepseek-v4.1-flash-cua
        name: DeepSeek-V4.1-Flash CUA Fast Actor (409ms Vision)
        contextWindow: 262144
        maxTokens: 8192
        inputModalities:
          - text
          - image
        systemPromptUpdate: in-history
        toolUpdate: addition-only
      - id: deepseek-v4.1-flash-fast
        name: DeepSeek-V4.1-Flash Fast (Subagent)
        contextWindow: 262144
        maxTokens: 16384
        inputModalities:
          - text
          - image
        systemPromptUpdate: in-history
        toolUpdate: addition-only
      - id: deepseek-v4.1-flash-instant
        name: DeepSeek-V4.1-Flash Instant (No-Think)
        contextWindow: 262144
        maxTokens: 8192
        inputModalities:
          - text
        systemPromptUpdate: in-history
        toolUpdate: addition-only
- id: agent-default-model
  config:
    provider: deepseek-official
    model: deepseek-v4.1-flash
    reasoningEffort: low
- id: session-title-llm
  config:
    targetWords: 5
    targetCjkCharacters: 10
    maxInputBytes: 4096
    maxOutputTokens: 32
    timeoutMs: 30000
- insert:
    - id: mcp-skydive
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: skydive
        transport: stdio
        command: $VENV_DIR/bin/nefon-skydive-mcp
        args: []
        env:
          NEFON_BASE_URL: $NEFON_BASE_URL
          SKYDIVE_HEADLESS: '$SKYDIVE_HEADLESS_VAL'
          SKYDIVE_BACKGROUND_MODE: '1'
          SKYDIVE_SAFE_MODE: '1'
          SKYDIVE_ARTIFACT_DIR: $ART_DIR
        toolCallTimeoutMs: 180000
        startupTimeoutMs: 30000
        toolLoading: eager
        failOnStartupError: true
EOF
  echo "  -> Configured $PFILE"
done

# 5. Run doctor check
echo ""
echo "[5/5] Running nefon-skydive-doctor..."
set +e
NEFON_BASE_URL="$NEFON_BASE_URL" NEFON_API_KEY="$NEFON_API_KEY" "$VENV_DIR/bin/nefon-skydive-doctor"
set -e

echo ""
echo "================================================================="
echo "  INSTALLATION COMPLETE!"
echo "================================================================="
if [ "$(uname -s)" = "Darwin" ]; then
  echo ""
  echo "macOS Permissions (one-time, required for OpenAI-Skydive Desktop Control):"
  echo "  1. Accessibility    : open \"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility\""
  echo "  2. Screen Recording : open \"x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture\""
  echo "  -> Enable your terminal app (Terminal / iTerm2 / Ghostty / Cursor) and restart it once."
fi
echo ""
echo "Next steps:"
echo "  1. Reload shell:   source $SHELL_RC"
if ! command -v dsh >/dev/null 2>&1; then
  echo "  2. Install dsh:    npm install -g @deepseek-ai/dsh"
  echo "  3. Launch dsh TUI: dsh tui"
else
  echo "  2. Launch dsh TUI: dsh tui"
  echo "     or dsh Web UI:  dsh web"
fi
echo "  3. Try asking dsh:"
echo "     \"Use skydive desktop to inspect my screen and open Calculator\""
echo "     \"Use skydive to open https://github.com/catonooka/nefon and summarize the latest release\""
echo ""
