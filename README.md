# `SeaWander`

**Tri-Mode Computer-Use Agent (CUA) Engine & DeepSeek Harness (`dsh`) Plugin — Native macOS Desktop + Web Browser + Blender 3D Modeling, Rigging & Animation — powered by local/remote [Nefon](https://github.com/catonooka/nefon) (`DeepSeek-V4.1-Flash`).**

By **catonooka**: [GitHub](https://github.com/catonooka) · [X / Twitter](https://x.com/catonooka) · [Nefon Engine](https://github.com/catonooka/nefon) · [Hugging Face](https://huggingface.co/catonooka)

---

## Architecture

```mermaid
flowchart LR
    subgraph MAC["Your MacBook (macOS) or Linux Workstation"]
        DSH["DeepSeek Harness (`dsh` Web / Desktop / Headless)<br/>(or Claude Code / Cursor MCP)"]
        MCP["seawander-mcp (Stdio MCP Server)"]
        DESK["macOS Desktop Engine<br/>Retina Capture + AXUIElement SoM<br/>Background AXPress + Quartz CGEvent<br/>Safety Gate"]
        WEB["Web Browser Engine<br/>Playwright + Shadow/Iframe/Canvas SoM<br/>4-Stage Self-Healing + CDP Attach"]
        BLD["Blender 3D Engine<br/>Image-to-3D + Cycles Toon + Outlines<br/>Multi-Angle Visual Self-Critique<br/>Armature Rig + Animation MP4"]
        DSH <-->|"Native MCP Tools + Image Blocks"| MCP
        MCP --> DESK
        MCP --> WEB
        MCP --> BLD
    end

    subgraph GPU["Your GPU Server (`nefon-serve` — Local or Cloudflare Tunnel)"]
        NEFON["Nefon C++20/CUDA Engine<br/>DeepSeek-V4.1-Flash TP4 + Layer-1 Auto-CoT<br/>SeaWander Split-TF32 WMMA ViT (~409 ms/frame)<br/>PrefixRing KV Cache + GaaD-lite JSON"]
    end

    DSH <-->|"Dedicated Nefon Provider (NEFON_API_KEY)"| NEFON
    MCP <-->|"Two-Brain S1 (no-think+low) + S2 (think+high)"| NEFON
```

---

## Key Capabilities

### 1. Native macOS Desktop Control
Run `SeaWander` directly on your MacBook so DeepSeek Harness (`dsh`) can see and control **any native macOS application** (Finder, Safari, Chrome, Notes, Slack, VS Code, Terminal, System Settings, Electron apps):
- **Retina-Exact Logical Coordinate Mapping (`2×`/`3×` HiDPI):** Captures the live macOS display and maps every Set-of-Mark box, coordinate grid line, and click target into exact macOS logical points (`CGDisplayBounds`), eliminating Retina scaling offsets.
- **Native macOS Accessibility Tree (`AXUIElement`) + Color-Coded Set-of-Mark:** Walks the focused app, open dialogs/sheets, and menu bar to overlay numbered badges (`[1]`, `[2]`, ...) (Green = buttons, Orange = text inputs/toggles/sliders, Purple = menus/tabs, Blue = links/rows). Automatically falls back to a 4-edge pink logical coordinate grid on canvas/game/sparse-AX apps.
- **Background Mode (`AXPress` / `AXSetValue`):** Triggers native Accessibility actions **without hijacking your mouse cursor** whenever supported (`[bg-ok]`), and automatically self-heals to Quartz `CGEvent` clicks/drags/scrolls/hotkeys + full **Unicode/Vietnamese UTF-8 typing**.
- **Safety Gate (`SEAWANDER_SAFE_MODE=1`):** Automatically pauses and requests user confirmation (`needs_confirmation`) before clicking destructive buttons (`Empty Trash`, `Erase`, `Format`, `Pay Now`, `Confirm Payment`, `Shut Down`, etc.).
- **Two-Brain Autonomous Desktop Runner (`desktop_run_task`):** System-1 Fast Actor (`enable_thinking=False` + `detail="low"` `~409 ms` vision) with automatic System-2 Thinking (`enable_thinking=True` + `detail="high"`) recovery & completion validation — works seamlessly on your active Nefon model!

### 2. Web Browser Automation Engine (`16 / 16 = 100%`, `3.96 s/step`)
- **Color-Coded Non-Overlapping Set-of-Mark (SoM) + True Occlusion Culling (`elementsFromPoint`) + Blocking Modal Detection.**
- **Recursive Shadow DOM (1-level & nested 2+ levels) + Same-Origin `<iframe>` Piercing + Card/Row Context Enrichment.**
- **Pure-NumPy `<canvas>` Button Detector (`~3 ms`, `0 VRAM`) + Lossless 1:1 `<canvas>` PNG Crop.**
- **Viewport-Aware Text Extraction (`[VIEWPORT TEXT @ y=...]`) + 4-Stage Self-Healing Actuation + Action Batching + Multi-Tab + Download Delta Tracking.**
- **macOS Live Window & Chrome CDP Support:** Run visible on Mac (`SEAWANDER_HEADLESS=0`), keep persistent login cookies (`SEAWANDER_USER_DATA_DIR`), or attach directly to your already-logged-in Chrome (`SEAWANDER_CDP_URL=http://127.0.0.1:9222`).

### 3. Blender 4.2+ Neural 3D Forge, Auto-Rigging, Anime Lookdev, BlenderGym QA & Animation (`v0.7.0`)
Turn 2D anime or character reference art directly into a studio-grade, rigged, animated 3D Blender scene (`scene.blend` + `.glb` + `.mp4` + `.gif`) using SeaWander's **6 Modular `SKILL.md` Guides**:
- **Smart Asset Router (`blender_forge_and_rig`):** Routes organic/anime characters to local **Hunyuan3D-2.1** (3.3B Shape + 2B PBR Paint) or multi-view **Hunyuan3D-2mv** (Front + Left + Back turnaround) + **Make-It-Animatable v2** (CVPR 2025 neural auto-rigging with 6-ring weight smoothing & Mixamo retargeting), while keeping parametric `bpy` for architecture, props, and scenes.
- **Safe GPU Time-Share:** On shared inference servers, politely waits for `nefon-dsv41.service` to go idle, pauses it briefly during the GPU mesh/rig burst, and unconditionally restores & health-checks `nefon-dsv41` in `finally:`.
- **Authentic Anime Lookdev & Texture-Swap Eye Blink:** Cycles-native Flat-Albedo Cel-Shading (preserving exact pastel reference colors across 360°), zero-shadow Camera-Ray Inverted-Hull Outlines, and automatic UV-projected closed-eye blink texture swapping (`^ ^`).
- **Fail-Closed `BlenderGym` QA Gate (`blender_qa_gate`):** Measures objective **Silhouette IoU**, **Aspect Ratio Error**, and **Regional CIELAB Color Delta-E** (with a visual diff overlay) before approving any 3D render.
- **Dual Mode:** Runs headlessly on CPU Cycles (`0 VRAM` alongside `nefon-serve`) AND live inside your open macOS/Linux Blender GUI via [`seawander/blender_addon.py`](seawander/blender_addon.py) (`127.0.0.1:9876`).

---

## 60-Second MacBook Setup (Dedicated `Nefon` Provider · 2 Clean Models · Hidden Toggleable `seawander`)

`SeaWander` registers a clean custom **`Nefon`** provider (`NEFON_API_KEY`) inside **DeepSeek Harness (`dsh`)** without ever touching your official **DeepSeek API** (`DEEPSEEK_API_KEY`):
- **2 clean models only:** `DeepSeek-V4.1-Flash` & `DeepSeek-V4.1-Flash Unbound` — each with native **`Off / Low (Auto-CoT) / Medium / High / Max`** reasoning effort selector right next to the model name!
- **Hidden toggleable SeaWander:** Runs quietly in the background under **Plugins → Connectors → `seawander`** with a 1-click ON/OFF toggle switch, auto-reading `Nefon`'s single endpoint + `NEFON_API_KEY` straight from `~/.dsh`.

### Step 1 — Run the 1-Command Installer on your MacBook

```bash
curl -fsSL https://raw.githubusercontent.com/catonooka/seawander/main/scripts/install_mac_dsh.sh | bash
```

Or non-interactively (or pass `--attach-only` to keep your existing `dsh` LLM config 100% untouched):

```bash
curl -fsSL https://raw.githubusercontent.com/catonooka/seawander/main/scripts/install_mac_dsh.sh | \
  NEFON_BASE_URL="https://nefon.example.com" NEFON_API_KEY="your-nefon-key" bash
```

The installer automatically:
1. Creates an isolated Python venv at `~/.seawander/.venv` and installs `seawander` (macOS `PyObjC` Quartz/Cocoa/AX + Playwright Chromium).
2. Auto-installs `@deepseek-ai/dsh@latest` into `~/.local` (no `sudo` required).
3. Non-destructively configures `~/.dsh/profiles/{web,headless,desktop}/cordis.patch.yml` with the dedicated **`Nefon`** provider (`NEFON_API_KEY` in `~/.dsh/.credentials.yaml`), exposes **2 clean models** (`DeepSeek-V4.1-Flash` & `DeepSeek-V4.1-Flash Unbound`), and mounts `seawander` inside **Plugins → Connectors** with a **1-click ON/OFF switch** (also toggleable via `seawander-toggle on | off | status`).
4. Runs `seawander-doctor` to verify your `Nefon` endpoint/key, toggle state, macOS permissions, and live server.

### Step 2 — Grant 2 One-Time macOS Permissions (for Desktop Control)

Open System Settings directly from your MacBook terminal and enable your terminal app (**Terminal**, **iTerm2**, **Ghostty**, etc.):

```bash
open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
open "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
```

Restart your terminal once, then verify everything is green:

```bash
source ~/.zshrc
seawander-doctor --capture-test
```

### Step 3 — Use & Toggle Flexibly Inside DeepSeek Harness (`dsh`)

```bash
# Interactive Web UI (Nefon provider with 2 models + SeaWander toggleable in Plugins -> Connectors!)
dsh web

# Toggle SeaWander ON/OFF anytime from terminal (live hot-reload in dsh web/Desktop!)
seawander-toggle off
seawander-toggle on
seawander-toggle status

# Or one-shot headless task
dsh headless --permission-mode danger-full-access \
  "Use seawander desktop to inspect my screen, open Calculator, and compute 42 * 137"
```

---

## MCP Tool Reference (`seawander-mcp`)

| Category | Tool Name | Purpose |
| :--- | :--- | :--- |
| **macOS Desktop** | `desktop_apps` | List open macOS GUI apps + check Accessibility & Screen Recording permissions |
| **macOS Desktop** | `desktop_observe` | Capture MacBook screen with Retina-accurate `AXUIElement` Set-of-Mark badges `[1], [2]...` + native MCP image block |
| **macOS Desktop** | `desktop_act` | Execute 1–8 batched actions (`open_app`, `focus_app`, `click`, `click_xy`, `fill`, `type`, `hotkey`, `scroll`, `drag`, `wait`) with Background `AXPress` + Safety Gate |
| **macOS Desktop** | `desktop_run_task` | Autonomous Two-Brain S1/S2 macOS Desktop task runner |
| **Web Browser** | `navigate` | Open URL in Playwright Chromium + return Set-of-Mark screenshot & Shadow/Iframe-pierced DOM |
| **Web Browser** | `observe` | Re-capture current web page (`show_marks=true/false`) |
| **Web Browser** | `act` | Execute 1–8 batched self-healing web actions (`click`, `click_xy`, `fill`, `select`, `hover`, `scroll`, `press`, `switch_tab`, `navigate`, `back`, `wait`) |
| **Web Browser** | `extract` | Extract full readable text across document, open Shadow DOM, and same-origin iframes |
| **Web Browser** | `run_task` | Autonomous Two-Brain web workflow runner with Validator |
| **Web Browser** | `close` | Close Playwright session (safely detaches without killing Chrome when attached via CDP) |
| **Blender 3D** | `blender_status` | Check installed Blender 4.x binary, CPU threads, `ffmpeg`, and live GUI bridge status |
| **Blender 3D** | `blender_skills` | List/load SeaWander's 6 modular Blender `SKILL.md` guides and check local Neural 3D Forge status |
| **Blender 3D** | `blender_forge_and_rig` | Generate studio-grade textured 3D mesh (Hunyuan3D-2.1 / 2mv) + Make-It-Animatable v2 auto-rig into `.blend` with safe GPU Time-Share |
| **Blender 3D** | `blender_qa_gate` | Run strict `BlenderGym` quantitative QA (Silhouette IoU, Aspect Error, CIELAB Color Delta-E + visual diff overlay) |
| **Blender 3D** | `blender_exec` | Run `bpy` lookdev/modeling/rigging/animation scripts in `.blend` workspace (or live Blender GUI) + geometry telemetry |
| **Blender 3D** | `blender_render_views` | Render 4-angle studio Diagnostic Plate (+ optional Target Reference side-by-side) & return native MCP image block |
| **Blender 3D** | `blender_run_task` | Autonomous Image-to-3D + Toon Shading + Rigging + Multi-Round Visual Self-Critique + Animated MP4 pipeline |

---

## Standalone CLI & Environment Variables

```bash
# macOS Desktop autonomous mode
seawander --desktop --app "Notes" \
  --goal "Create a new note titled 'SeaWander Test' and type 'Hello from SeaWander'"

# Web autonomous mode (visible window on MacBook)
seawander --headed --url "https://docs.python.org/3/" \
  --goal "Navigate to library/json.html and report the functions for deserializing a string vs file object."

# Blender 3D Image-to-3D + Rigging + Animation mode
seawander --blender --ref-image ./anime_ref.jpg --work-dir ./out_3d --rounds 3 \
  --goal "Model, toon-shade, rig, and animate this anime character in Blender 4.2"

# Optional: Launch Blender GUI on macOS with Live SeaWander Bridge so you watch it build live!
/Applications/Blender.app/Contents/MacOS/Blender --python ~/.seawander/.venv/lib/python*/site-packages/seawander/blender_addon.py

# Attach to your already-logged-in MacBook Chrome (launch Chrome with --remote-debugging-port=9222)
SEAWANDER_CDP_URL="http://127.0.0.1:9222" seawander --url "https://github.com" --goal "..."
```

| Env Variable | Default | Description |
| :--- | :--- | :--- |
| `NEFON_BASE_URL` | *(auto from `~/.dsh`)* | Optional override; by default auto-reads `providers.nefon.baseURL` straight from `~/.dsh`! |
| `NEFON_API_KEY` | *(auto from `~/.dsh/.credentials.yaml`)* | Optional override; by default auto-reads `refs.NEFON_API_KEY` from `~/.dsh/.credentials.yaml`! |
| `SEAWANDER_HEADLESS` | `0` on macOS (`1` on Linux) | Set `0` to show the Playwright browser window live |
| `SEAWANDER_CDP_URL` | *(empty)* | Attach Playwright to an existing Chrome CDP endpoint (`http://127.0.0.1:9222`) |
| `SEAWANDER_USER_DATA_DIR` | *(empty)* | Persistent Chromium profile directory to retain cookies/logins |
| `SEAWANDER_BACKGROUND_MODE` | `1` | Prefer Background `AXPress`/`AXSetValue` without stealing mouse on macOS |
| `SEAWANDER_SAFE_MODE` | `1` | Pause and require confirmation before destructive clicks (`Delete`/`Pay`/`Empty Trash`) |
| `SEAWANDER_S1_MODEL` | *(active Nefon model)* | Fast System-1 Actor model ID (defaults to `deepseek-v4.1-flash`, runs with `enable_thinking=False` + `detail="low"`) |
| `SEAWANDER_S2_MODEL` | *(active Nefon model)* | Deliberate System-2 Planner/Recovery/Validator model ID (runs with `enable_thinking=True` + `detail="high"`) |

---

## Verified 16-Task Web CUA Benchmark (Local Nefon `DeepSeek-V4.1-Flash`, 4× RTX 3090)

| Round | Scope | Engine / Upgrades | Pass Rate | Total Wall Time | Avg / Step | S1 / S2 Calls |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: |
| **Round 1** | `T01..T12` (12 tasks) | `v0.7.24` scalar ViT (`11–36s/frame`) + v1 plugin | `10 / 12 (83.3%)` | `701.7s` | `10.96s/step` | `51 / 13` |
| **Round 2** | `T01..T12` (12 tasks) | Split-TF32 WMMA ViT (`~409ms` S1 vision) + `detail="low"` + card context + Canvas detector + lossless canvas PNG crop | **`12 / 12 (100.0%)`** | `234.8s` | `6.35s/step` | `34 / 3` |
| **Round 3** | `T01..T16` (16 tasks) | Concise S1 JSON + dual-image canvas budget + cache-friendly Validator + `NEW_DOWNLOADS` delta + 4 tough tasks (`T13..T16`) | `15 / 16 (93.8%)` (`12/12` in `170.9s`) | `280.9s` | `4.68s/step` | `58 / 2` |
| **Round 4** | **`T01..T16` (16 tasks)** | **+ Viewport-aware `[VIEWPORT TEXT]` + scroll-oscillation S1→S2 escalation** | **`16 / 16 (100.0%)`** | **`210.1s`** (`156.6s` on `T01..T12`, **`4.5×` faster!**) | **`3.96s/step`** | `50 / 3` |

### All 16 Tasks (Round 4 Final Unbroken Run)

| Task | Category | Result | Steps | Wall Time | Avg / Step |
| :--- | :--- | :---: | ---: | ---: | ---: |
| `T01_cookie_modal_trap` | Cookie + Promo Modal Occlusion | **PASS** | 4 | 13.1s | 3.27s |
| `T02_multi_field_form` | 7-Field Form + Custom Combobox + Validation | **PASS** | 4 | 15.0s | 3.74s |
| `T03_shadow_dom_checkout` | Open Shadow DOM Counter + Coupon | **PASS** | 3 | 11.1s | 3.69s |
| `T04_nested_iframe_portal` | Same-Origin Embedded Iframe Approval | **PASS** | 2 | 7.1s | 3.53s |
| `T05_scroll_and_filter` | Repeated `Add to Cart` + Filter/Sort Card Context | **PASS** | 3 | 11.7s | 3.89s |
| `T06_paginated_table_extract` | 3-Page Table Cross-Page Filter & Exact Sum (`$9.09`) | **PASS** | 3 | 19.5s | 6.51s |
| `T07_hover_menu_slider` | Hover Dropdown Menu + Exact Range Slider (`75%`) | **PASS** | 4 | 12.1s | 3.02s |
| `T08_canvas_visual_grounding` | Pure HTML5 `<canvas>` Button Click + Token OCR | **PASS** | 2 | 14.7s | 7.35s |
| `T09_spa_wizard_recovery` | 3-Step SPA Wizard + Guardrail Recovery | **PASS** | 4 | 12.5s | 3.13s |
| `T10_multitab_download` | Multi-Tab OTP Vault + Verification + CSV Download | **PASS** | 5 | 15.8s | 3.17s |
| `T11_live_wikipedia` | Live Public Web (`en.wikipedia.org/wiki/Linux`) | **PASS** | 1 | 4.7s | 4.72s |
| `T12_live_github_nefon` | Live Public Web (`github.com/catonooka/nefon`) | **PASS** | 2 | 19.3s | 9.67s |
| `T13_async_autocomplete_radio` | Async HTTP Fetch Autocomplete + Radio | **PASS** | 3 | 12.4s | 4.12s |
| `T14_destructive_confirm_modal` | Row-Specific Revoke + Typed `REVOKE` Confirm Modal | **PASS** | 3 | 10.2s | 3.41s |
| `T15_nested_shadow_promo` | Blocking Modal + 2-Level Nested Shadow DOM Checkout | **PASS** | 4 | 13.7s | 3.42s |
| `T16_live_python_docs_nav` | Multi-Hop Live Web Navigation (`docs.python.org/3/` → `library/json.html`) | **PASS** | 6 | 17.2s | 2.87s |

---

## Development & Tests

```bash
# Offline unit tests: Web DOM/Shadow/Iframe/Canvas + macOS Desktop Retina/AX/SafetyGate + Unified MCP JSON-RPC
python3 tests/test_dom_and_mcp.py

# Full 16-task adversarial + live web benchmark (requires running Nefon server)
python3 -u bench/run_benchmark.py --out bench/seawander_run.json --artifacts /tmp/seawander_shots
```

## License

MIT © 2026 [catonooka](https://github.com/catonooka)
