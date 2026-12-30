#!/usr/bin/env bash
# 1-Command Installer for nefon-skydive on macOS & Linux (DeepSeek Harness `dsh` + OpenAI-Skydive Desktop + Skyvern 2.0 Web)
#
# Quick run (interactive prompts):
#   curl -fsSL https://raw.githubusercontent.com/catonooka/nefon-skydive/main/scripts/install_mac_dsh.sh | bash
#
# Non-interactive run:
#   curl -fsSL https://raw.githubusercontent.com/catonooka/nefon-skydive/main/scripts/install_mac_dsh.sh | \
#     NEFON_BASE_URL="https://nefon.yourdomain.com" NEFON_API_KEY="your-key" bash

set -euo pipefail

REPO_URL="${SKYDIVE_REPO_URL:-https://github.com/catonooka/nefon-skydive.git}"
INSTALL_DIR="${SKYDIVE_HOME:-$HOME/.nefon-skydive}"
VENV_DIR="$INSTALL_DIR/.venv"
ART_DIR="$INSTALL_DIR/artifacts"
DSH_HOME_DIR="${DSH_HOME:-$HOME/.dsh}"
PROFILES="${SKYDIVE_DSH_PROFILES:-web headless}"
SKIP_PLAYWRIGHT="${SKYDIVE_SKIP_PLAYWRIGHT:-0}"
SKIP_DSH_INSTALL="${SKYDIVE_SKIP_DSH_INSTALL:-0}"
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
    --skip-dsh) SKIP_DSH_INSTALL="1"; shift ;;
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

# Load previous env if re-running installer (without clobbering caller-supplied NEFON_BASE_URL / NEFON_API_KEY)
_CALLER_BASE_URL="${NEFON_BASE_URL:-}"
_CALLER_API_KEY="${NEFON_API_KEY:-}"
if [ -f "$INSTALL_DIR/env" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$INSTALL_DIR/env"
  set +a
fi
[ -n "$_CALLER_BASE_URL" ] && NEFON_BASE_URL="$_CALLER_BASE_URL"
[ -n "$_CALLER_API_KEY" ] && NEFON_API_KEY="$_CALLER_API_KEY"

if [ -z "${NEFON_BASE_URL:-}" ]; then
  NEFON_BASE_URL="$(prompt_input 'Enter your running Nefon server URL (e.g. https://sv41.example.com/nefon or http://127.0.0.1:8080) [http://127.0.0.1:8080]: ' 'http://127.0.0.1:8080' 0)"
fi
# Strip trailing slash and /v1
NEFON_BASE_URL="${NEFON_BASE_URL%/}"
NEFON_BASE_URL="${NEFON_BASE_URL%/v1}"

if [ -z "${NEFON_API_KEY:-}" ]; then
  NEFON_API_KEY="$(prompt_input 'Enter NEFON_API_KEY (input hidden, press Enter if keyless): ' '' 1)"
fi
# Strip accidental whitespace, quotes, or "NEFON_API_KEY=" prefix if user copied the full env line
NEFON_API_KEY="$(printf '%s' "$NEFON_API_KEY" | tr -d '\r\n' | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//; s/^export[[:space:]]+//; s/^NEFON_API_KEY=//; s/^["'"'"']//; s/["'"'"']$//')"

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

# 2. Create venv & install nefon-skydive (with macOS PyObjC Quartz/Cocoa/AX frameworks!)
mkdir -p "$INSTALL_DIR" "$ART_DIR"
if [ ! -d "$VENV_DIR" ]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --python "$PYTHON_BIN" "$VENV_DIR"
  else
    "$PYTHON_BIN" -m venv "$VENV_DIR"
  fi
fi

echo "[2/6] Installing nefon-skydive from $REPO_URL ..."
if command -v uv >/dev/null 2>&1; then
  uv pip install --python "$VENV_DIR/bin/python" --upgrade "git+${REPO_URL}"
else
  "$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
  "$VENV_DIR/bin/pip" install --upgrade "git+${REPO_URL}"
fi

if [ "$SKIP_PLAYWRIGHT" != "1" ]; then
  echo "[3/6] Installing Playwright Chromium browser for Skyvern 2.0 Web tools..."
  "$VENV_DIR/bin/playwright" install chromium
else
  echo "[3/6] Skipping Playwright Chromium (--skip-playwright)"
fi

# 4. Install DeepSeek Harness (`@deepseek-ai/dsh`) automatically if missing
if [ "$SKIP_DSH_INSTALL" != "1" ]; then
  if command -v dsh >/dev/null 2>&1; then
    echo "[4/6] DeepSeek Harness (dsh) already installed: $(command -v dsh) ($(dsh --version 2>/dev/null || echo 'ok'))"
  elif command -v npm >/dev/null 2>&1; then
    echo "[4/6] Installing DeepSeek Harness (@deepseek-ai/dsh@latest) via npm..."
    mkdir -p "$HOME/.local"
    npm install -g --prefix "$HOME/.local" @deepseek-ai/dsh@latest || npm install -g @deepseek-ai/dsh@latest || {
      echo "[WARN] Failed to install @deepseek-ai/dsh (try: npm install -g --prefix ~/.local @deepseek-ai/dsh@latest)" >&2
    }
    export PATH="$HOME/.local/bin:$PATH"
  else
    echo "[4/6] npm not found — install Node.js first (macOS: brew install node), then run: npm install -g @deepseek-ai/dsh@latest"
  fi
else
  echo "[4/6] Skipping dsh CLI install (--skip-dsh)"
fi

# Save secure env file (chmod 600 — never prints key!)
cat > "$INSTALL_DIR/env" <<EOF
export NEFON_BASE_URL="$NEFON_BASE_URL"
export NEFON_API_KEY="$NEFON_API_KEY"
export SKYDIVE_HEADLESS="$SKYDIVE_HEADLESS_VAL"
export SKYDIVE_BACKGROUND_MODE="1"
export SKYDIVE_SAFE_MODE="1"
export SKYDIVE_ARTIFACT_DIR="$ART_DIR"
EOF
chmod 600 "$INSTALL_DIR/env"

# Also persist NEFON_API_KEY into ~/.dsh/.credentials.yaml so dsh web & Desktop App ALWAYS show Nefon models
# (even when launched outside a shell or before reloading ~/.zshrc!)
if [ -n "$NEFON_API_KEY" ]; then
  mkdir -p "$DSH_HOME_DIR"
  NEFON_API_KEY="$NEFON_API_KEY" DSH_CRED_PATH="$DSH_HOME_DIR/.credentials.yaml" "$VENV_DIR/bin/python" - <<'PY'
import os
from pathlib import Path

key = os.environ["NEFON_API_KEY"]
p = Path(os.environ["DSH_CRED_PATH"])
lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
out = []
has_version = False
in_refs = False
wrote_key = False
for ln in lines:
    s = ln.strip()
    if s.startswith("version:"):
        has_version = True
        out.append(ln)
        continue
    if s == "refs:":
        in_refs = True
        out.append(ln)
        continue
    if in_refs and ln and not ln[0].isspace():
        if not wrote_key:
            out.append(f'  NEFON_API_KEY: "{key}"')
            wrote_key = True
        in_refs = False
    if in_refs and s.startswith("NEFON_API_KEY:"):
        out.append(f'  NEFON_API_KEY: "{key}"')
        wrote_key = True
        continue
    out.append(ln)

if not has_version:
    out.insert(0, "version: 1")
if not wrote_key:
    if not any(l.strip() == "refs:" for l in out):
        out.append("refs:")
    # Append right after refs: or at end of refs block
    idx = next(i for i, l in enumerate(out) if l.strip() == "refs:")
    out.insert(idx + 1, f'  NEFON_API_KEY: "{key}"')

p.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
os.chmod(p, 0o600)
PY
  echo "  -> Stored NEFON_API_KEY in $DSH_HOME_DIR/.credentials.yaml (chmod 600)"
fi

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
    echo "export PATH=\"$HOME/.local/bin:$VENV_DIR/bin:\$PATH\""
  } >> "$SHELL_RC"
  echo "  -> Added nefon-skydive env & PATH hook to $SHELL_RC"
fi

# Clean up any unbootstrapped `tui` directory created by v0.2.0 (dsh ships `web` & `headless`, not `tui`)
if [ -d "$DSH_HOME_DIR/profiles/tui" ] && [ ! -f "$DSH_HOME_DIR/profiles/tui/package.json" ]; then
  rm -rf "$DSH_HOME_DIR/profiles/tui"
fi

# Include Electron `desktop` profile automatically if present on macOS
ALL_PROFILES="$PROFILES"
if [ -d "$DSH_HOME_DIR/profiles/desktop" ] && ! printf " %s " "$ALL_PROFILES" | grep -q " desktop "; then
  ALL_PROFILES="$ALL_PROFILES desktop"
fi

# 5. Generate dsh patch + configure dsh profiles (web, headless, and desktop if present)
echo "[5/6] Configuring DeepSeek Harness (dsh) profiles: $ALL_PROFILES"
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

for prof in $ALL_PROFILES; do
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
- id: credentials
  disabled: false
- id: llm-deepseek-account
  disabled: true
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

# 6. Run doctor check
echo ""
echo "[6/6] Running nefon-skydive-doctor..."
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
echo "  1. Reload shell:     source $SHELL_RC"
if ! command -v dsh >/dev/null 2>&1; then
  echo "  2. Install Node+dsh: brew install node && npm install -g @deepseek-ai/dsh@latest"
  echo "  3. Launch dsh Web:   dsh web"
else
  echo "  2. Launch dsh Web:   dsh web"
  echo "  3. Or run headless:  dsh headless --permission-mode danger-full-access \"Use skydive desktop to inspect my screen and open Calculator\""
fi
echo ""
