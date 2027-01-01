"""Playwright browser session with Set-of-Mark grounding, Shadow/Iframe piercing,
4-stage self-healing actuation, action batching, dynamic settle-wait, and pixel+DOM diffing.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import platform
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from playwright.sync_api import Browser, BrowserContext, Download, Page, Playwright, sync_playwright


DOM_ENGINE_PATH = Path(__file__).with_name("dom_engine.js")
DOM_ENGINE_JS = DOM_ENGINE_PATH.read_text(encoding="utf-8")

WEB_DESTRUCTIVE_LABEL_RE = re.compile(
    r"\b(delete\s+all|delete\s+permanently|empty\s+trash|wipe\s+all|wipe\s+database|"
    r"purge\s+all|erase\s+all|drop\s+database|reset\s+all|destroy|confirm\s+payment|"
    r"pay\s+now|wire\s+transfer|send\s+money|place\s+order)\b|"
    r"(xóa\s+toàn\s+bộ|xóa\s+tất\s+cả|xóa\s+vĩnh\s+viễn|hủy\s+toàn\s+bộ|"
    r"thanh\s+toán\s+ngay|chuyển\s+khoản\s+ngay)",
    re.IGNORECASE,
)


@dataclass
class StepClocks:
    dom_mark_ms: float = 0.0
    capture_ms: float = 0.0
    act_ms: float = 0.0
    settle_ms: float = 0.0
    diff_ms: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "dom_mark_ms": round(self.dom_mark_ms, 1),
            "capture_ms": round(self.capture_ms, 1),
            "act_ms": round(self.act_ms, 1),
            "settle_ms": round(self.settle_ms, 1),
            "diff_ms": round(self.diff_ms, 1),
        }


@dataclass
class Observation:
    url: str
    title: str
    viewport: tuple[int, int]
    scroll: dict[str, int]
    modals: list[dict[str, Any]]
    alerts: list[str]
    canvases: list[dict[str, Any]]
    elements: list[dict[str, Any]]
    total_candidates: int
    visible_text: str
    tabs: list[dict[str, Any]]
    active_tab: int
    downloads: list[dict[str, Any]]
    screenshot_b64: str
    screenshot_mime: str
    screenshot_path: str | None
    image_hash: str
    dom_hash: str
    canvas_crop_b64: str | None = None
    diff: dict[str, Any] = field(default_factory=dict)
    clocks: StepClocks = field(default_factory=StepClocks)

    def format_elements_compact(self, max_items: int = 85) -> str:
        lines: list[str] = []
        for el in self.elements[:max_items]:
            sid = el["id"]
            tag = el["tag"]
            role = el.get("role")
            etype = el.get("type")
            kind = tag
            if etype:
                kind = f"{tag}:{etype}"
            elif role and role != tag:
                kind = f"{tag}[{role}]"
            parts = [f"[{sid}] <{kind}>"]
            lbl = el.get("label") or ""
            if lbl:
                parts.append(f'"{lbl}"')
            if el.get("placeholder") and el["placeholder"] != lbl:
                parts.append(f'ph="{el["placeholder"]}"')
            if el.get("value") not in (None, ""):
                parts.append(f'val="{el["value"]}"')
            if el.get("checked") is not None:
                parts.append(f'checked={str(el["checked"]).lower()}')
            if el.get("disabled"):
                parts.append("DISABLED")
            if el.get("expanded") is not None:
                parts.append(f'expanded={el["expanded"]}')
            if el.get("options"):
                opts = ", ".join(el["options"][:8])
                parts.append(f"options=[{opts}]")
            if el.get("range"):
                rg = el["range"]
                parts.append(f'range={rg["min"]}..{rg["max"]}(step={rg["step"]})')
            if el.get("inShadow"):
                parts.append("(shadow)")
            if el.get("framePath"):
                parts.append("(iframe)")
            if el.get("context"):
                parts.append(f'(in: "{el["context"][:85]}")')
            cx, cy = el["center"]
            parts.append(f"@({cx},{cy})")
            lines.append(" ".join(parts))
        if len(self.elements) > max_items:
            lines.append(f"... ({len(self.elements) - max_items} more elements omitted)")
        return "\n".join(lines) if lines else "(no interactive DOM elements found in viewport)"

    def format_prompt_text(self) -> str:
        vw, vh = self.viewport
        sc = self.scroll
        pct = int(round(100 * sc["y"] / max(1, sc["max_y"]))) if sc["max_y"] > 0 else 100
        sections = [
            f"URL: {self.url}",
            f"Title: {self.title}",
            f"Viewport: {vw}x{vh} | Scroll: y={sc['y']}/{sc['max_y']} ({pct}%, {sc['below_px']}px below)",
        ]
        if len(self.tabs) > 1:
            t_str = ", ".join(
                f"{'*' if t['index'] == self.active_tab else ''}Tab {t['index']}: {t['title'][:32]} ({t['url'][:48]})"
                for t in self.tabs
            )
            sections.append(f"Tabs ({len(self.tabs)}, active={self.active_tab}): {t_str}")
        if self.downloads:
            d_str = ", ".join(
                f"{d['filename']} ({d['bytes']}B -> {d.get('path', '')})" if d.get("path") else f"{d['filename']} ({d['bytes']}B)"
                for d in self.downloads
            )
            sections.append(f"Downloads: {d_str}")
        if self.modals:
            m_str = " | ".join(m["text"][:100] for m in self.modals)
            sections.append(f"BLOCKING MODAL/BANNER DETECTED (dismiss before background actions): {m_str}")
        if self.alerts:
            sections.append("VISIBLE ALERTS / TOASTS: " + " | ".join(self.alerts[:4]))
        if self.canvases:
            c_str = ", ".join(
                f"canvas(id={c['id'] or 'anon'}, rect=[x={c['x']},y={c['y']},w={c['w']},h={c['h']}])"
                for c in self.canvases
            )
            has_cv_btns = any(e.get("tag") == "canvas_region" for e in self.elements)
            if has_cv_btns:
                sections.append(
                    f"VISUAL CANVAS UI DETECTED ({c_str}): Cyan Set-of-Mark badges [id] mark detected visual buttons inside the canvas — use click(id) directly, or click_xy(x, y) using the pink coordinate grid!"
                )
            else:
                sections.append(
                    f"VISUAL CANVAS UI DETECTED ({c_str}): Use action click_xy(x, y) with viewport pixel coordinates shown on the pink grid!"
                )
        if self.diff:
            d = self.diff
            dparts = []
            if d.get("url_changed"):
                dparts.append(f"URL changed -> {self.url}")
            if d.get("pixel_diff_pct") is not None:
                dparts.append(f"pixel_diff={d['pixel_diff_pct']:.2f}%")
                if self.canvases and d["pixel_diff_pct"] >= 0.3:
                    dparts.append("CANVAS UPDATED! Inspect the updated canvas screenshot closely (status/tokens may now be revealed)!")
            if d.get("new_alerts"):
                dparts.append(f"NEW_ALERTS={d['new_alerts']}")
            if d.get("new_downloads"):
                dparts.append(f"NEW_DOWNLOADS={d['new_downloads']} (DOWNLOAD COMPLETED!)")
            if d.get("added_labels"):
                dparts.append(f"added={d['added_labels'][:6]}")
            if d.get("removed_labels"):
                dparts.append(f"removed={d['removed_labels'][:4]}")
            if d.get("value_changes"):
                dparts.append(f"values={d['value_changes'][:5]}")
            if d.get("no_effect"):
                dparts.append("WARNING: LAST ACTION HAD NO VISIBLE OR DOM EFFECT!")
            if dparts:
                sections.append("DELTA SINCE LAST STEP: " + " ; ".join(dparts))

        sections.append("INTERACTIVE ELEMENTS (use [id] for click/fill/select/hover):\n" + self.format_elements_compact(max_items=65))
        if self.visible_text:
            # Keep compact to maximize prefix-cache & prefill speed (~1100 chars is plenty with element table!)
            cap = 1600 if not self.elements or len(self.elements) <= 6 else 1050
            sections.append("VISIBLE PAGE TEXT EXCERPT:\n" + self.visible_text[:cap])
        return "\n\n".join(sections)


class SeaWanderBrowserSession:
    """High-speed Playwright controller with SoM, self-healing actuation, and diff telemetry."""

    def __init__(
        self,
        viewport: tuple[int, int] = (1280, 800),
        headless: bool | None = None,
        artifact_dir: str | None = None,
        jpeg_quality: int = 86,
        cdp_url: str | None = None,
        user_data_dir: str | None = None,
        safe_mode: bool = True,
    ):
        self.viewport = viewport
        self.safe_mode = safe_mode
        if headless is None:
            env_hl = (os.environ.get("SEAWANDER_HEADLESS") or os.environ.get("SKYDIVE_HEADLESS") or "1").strip().lower()
            self.headless = env_hl not in ("0", "false", "no", "off")
        else:
            self.headless = headless
        self.cdp_url = cdp_url or (os.environ.get("SEAWANDER_CDP_URL") or os.environ.get("SKYDIVE_CDP_URL") or "").strip() or None
        self.user_data_dir = user_data_dir or (os.environ.get("SEAWANDER_USER_DATA_DIR") or os.environ.get("SKYDIVE_USER_DATA_DIR") or "").strip() or None
        self.artifact_dir = Path(artifact_dir) if artifact_dir else None
        if self.artifact_dir:
            self.artifact_dir.mkdir(parents=True, exist_ok=True)
        self.jpeg_quality = jpeg_quality

        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._connected_via_cdp: bool = False
        self._pages: list[Page] = []
        self._active_idx: int = 0
        self._downloads: list[dict[str, Any]] = []
        self._step_num: int = 0
        self._last_obs: Observation | None = None
        self._last_clean_gray: np.ndarray | None = None
        self._last_highlight_rect: list[int] | None = None

    def start(self) -> None:
        if self._context is not None:
            return
        self._pw = sync_playwright().start()
        is_macos = platform.system() == "Darwin"
        ua = (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
            if is_macos
            else "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
        )
        launch_args = ["--disable-blink-features=AutomationControlled"]
        if not is_macos:
            launch_args.extend(["--no-sandbox", "--disable-dev-shm-usage"])

        if self.cdp_url:
            # Attach directly to user's already-running Chrome/Chromium (logged-in sessions!)
            self._browser = self._pw.chromium.connect_over_cdp(self.cdp_url)
            self._connected_via_cdp = True
            self._context = (
                self._browser.contexts[0]
                if self._browser.contexts
                else self._browser.new_context(
                    viewport={"width": self.viewport[0], "height": self.viewport[1]},
                    accept_downloads=True,
                )
            )
            self._context.on("page", self._on_new_page)
            if self._context.pages:
                self._pages = list(self._context.pages)
                for p in self._pages:
                    self._attach_page(p)
                self._active_idx = len(self._pages) - 1
            else:
                page = self._context.new_page()
                self._attach_page(page)
                self._pages = [page]
                self._active_idx = 0
            return

        if self.user_data_dir:
            Path(self.user_data_dir).mkdir(parents=True, exist_ok=True)
            self._context = self._pw.chromium.launch_persistent_context(
                self.user_data_dir,
                headless=self.headless,
                args=launch_args,
                viewport={"width": self.viewport[0], "height": self.viewport[1]},
                accept_downloads=True,
                user_agent=ua,
            )
            self._context.on("page", self._on_new_page)
            page = self._context.pages[0] if self._context.pages else self._context.new_page()
            self._attach_page(page)
            self._pages = [page]
            self._active_idx = 0
            return

        self._browser = self._pw.chromium.launch(
            headless=self.headless,
            args=launch_args,
        )
        self._context = self._browser.new_context(
            viewport={"width": self.viewport[0], "height": self.viewport[1]},
            accept_downloads=True,
            user_agent=ua,
        )
        self._context.on("page", self._on_new_page)
        page = self._context.new_page()
        self._attach_page(page)
        self._pages = [page]
        self._active_idx = 0

    def _attach_page(self, page: Page) -> None:
        page.set_default_timeout(8000)

        def on_download(dl: Download) -> None:
            fname = dl.suggested_filename or f"download_{len(self._downloads)+1}"
            out_dir = self.artifact_dir or Path("/tmp/seawander_downloads")
            out_dir.mkdir(parents=True, exist_ok=True)
            dst = out_dir / fname
            try:
                dl.save_as(str(dst))
                size = dst.stat().st_size if dst.exists() else 0
                self._downloads.append({"filename": fname, "path": str(dst), "bytes": size})
            except Exception as e:
                self._downloads.append({"filename": fname, "path": "", "bytes": 0, "error": str(e)})

        page.on("download", on_download)

    def _on_new_page(self, page: Page) -> None:
        if page not in self._pages:
            self._attach_page(page)
            self._pages.append(page)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass
            # Automatically switch focus to newly opened tab (matches human browser UX!)
            self._active_idx = len(self._pages) - 1

    @property
    def page(self) -> Page:
        if not self._pages:
            self.start()
        self._pages = [p for p in self._pages if not p.is_closed()]
        if not self._pages:
            assert self._context is not None
            p = self._context.new_page()
            self._attach_page(p)
            self._pages = [p]
            self._active_idx = 0
        self._active_idx = max(0, min(self._active_idx, len(self._pages) - 1))
        return self._pages[self._active_idx]

    def clear_downloads(self) -> None:
        """Reset recorded downloads before starting a fresh autonomous task."""
        self._downloads = []

    def close(self) -> None:
        try:
            if self._context and not self._connected_via_cdp:
                self._context.close()
        except Exception:
            pass
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._context = None
        self._browser = None
        self._pw = None
        self._connected_via_cdp = False
        self._pages = []

    def _ensure_engine(self, page: Page) -> None:
        try:
            has = page.evaluate("() => Boolean(window.__seawander)")
        except Exception:
            has = False
        if not has:
            page.evaluate(DOM_ENGINE_JS)

    def settle(self, max_wait_ms: int = 1800, quiet_ms: int = 140) -> float:
        """Dynamic MutationObserver settle-wait instead of fixed sleep(2000)."""
        t0 = time.perf_counter()
        p = self.page
        try:
            p.wait_for_load_state("domcontentloaded", timeout=min(max_wait_ms, 2500))
        except Exception:
            pass
        try:
            p.evaluate(
                """([maxMs, quietMs]) => new Promise(resolve => {
                    let timer = null;
                    let obs = null;
                    const done = () => {
                        if (obs) obs.disconnect();
                        if (timer) clearTimeout(timer);
                        resolve(true);
                    };
                    const maxT = setTimeout(done, maxMs);
                    const bump = () => {
                        if (timer) clearTimeout(timer);
                        timer = setTimeout(() => { clearTimeout(maxT); done(); }, quietMs);
                    };
                    try {
                        obs = new MutationObserver(bump);
                        if (document.documentElement) {
                            obs.observe(document.documentElement, { childList: true, subtree: true, attributes: true, characterData: true });
                        }
                    } catch (_) {}
                    bump();
                })""",
                [max_wait_ms, quiet_ms],
            )
        except Exception:
            time.sleep(0.15)
        return (time.perf_counter() - t0) * 1000.0

    def navigate(self, url: str) -> Observation:
        self.start()
        if not url.startswith(("http://", "https://", "file://")):
            url = "https://" + url
        t0 = time.perf_counter()
        p = self.page
        try:
            p.goto(url, wait_until="domcontentloaded", timeout=20000)
        except Exception:
            pass
        settle_ms = self.settle(max_wait_ms=2200, quiet_ms=160)
        self._last_highlight_rect = None
        obs = self.observe(show_marks=True)
        obs.clocks.act_ms = (time.perf_counter() - t0) * 1000.0 - settle_ms
        obs.clocks.settle_ms = settle_ms
        return obs

    def _compute_clean_snap(self, p: Page) -> tuple[np.ndarray | None, Image.Image | None]:
        try:
            raw = p.screenshot(type="jpeg", quality=75)
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            gray = np.asarray(im.convert("L").resize((160, 100)), dtype=np.float32)
            return gray, im
        except Exception:
            return None, None

    @staticmethod
    def _detect_canvas_regions(im: Image.Image, canvases: list[dict[str, Any]], start_id: int) -> list[dict[str, Any]]:
        """OmniParser-lite (~8ms pure NumPy): find distinct colored/bordered UI button rectangles inside <canvas>."""
        out: list[dict[str, Any]] = []
        rgb_full = np.asarray(im, dtype=np.int16)
        ih, iw = rgb_full.shape[:2]
        nid = start_id
        for cv in canvases:
            x0 = max(0, int(cv["x"]))
            y0 = max(0, int(cv["y"]))
            x1 = min(iw, x0 + int(cv["w"]))
            y1 = min(ih, y0 + int(cv["h"]))
            if x1 - x0 < 120 or y1 - y0 < 80:
                continue
            crop = rgb_full[y0:y1, x0:x1]
            # Downsample 4x for fast connected-component box detection (~2ms!)
            ch, cw = crop.shape[:2]
            step = 4
            sub = crop[::step, ::step]
            sh, sw = sub.shape[:2]
            # Estimate canvas background color from median border pixels
            border = np.concatenate([sub[0, :], sub[-1, :], sub[:, 0], sub[:, -1]], axis=0)
            bg = np.median(border, axis=0)
            # Detect saturated or high-contrast solid button regions distinct from dark/light background
            dist = np.max(np.abs(sub - bg), axis=2)
            sat = np.max(sub, axis=2) - np.min(sub, axis=2)
            mask = (sat >= 42) & (dist >= 45)
            visited = np.zeros((sh, sw), dtype=bool)
            boxes: list[tuple[int, int, int, int, str]] = []
            for yy in range(sh):
                for xx in range(sw):
                    if not mask[yy, xx] or visited[yy, xx]:
                        continue
                    # BFS flood fill
                    stack = [(yy, xx)]
                    visited[yy, xx] = True
                    min_y = max_y = yy
                    min_x = max_x = xx
                    cnt = 0
                    r_sum = g_sum = b_sum = 0
                    while stack:
                        cy, cx = stack.pop()
                        cnt += 1
                        r_sum += int(sub[cy, cx, 0])
                        g_sum += int(sub[cy, cx, 1])
                        b_sum += int(sub[cy, cx, 2])
                        if cy < min_y: min_y = cy
                        if cy > max_y: max_y = cy
                        if cx < min_x: min_x = cx
                        if cx > max_x: max_x = cx
                        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                            if 0 <= ny < sh and 0 <= nx < sw and mask[ny, nx] and not visited[ny, nx]:
                                visited[ny, nx] = True
                                stack.append((ny, nx))
                    bw = (max_x - min_x + 1) * step
                    bh = (max_y - min_y + 1) * step
                    fill_ratio = cnt / max(1, (max_x - min_x + 1) * (max_y - min_y + 1))
                    # Button-like proportions: reasonably filled rectangle, not giant background or tiny speck
                    if 36 <= bw <= (x1 - x0) * 0.6 and 22 <= bh <= (y1 - y0) * 0.45 and fill_ratio >= 0.45:
                        mr, mg, mb = r_sum / cnt, g_sum / cnt, b_sum / cnt
                        cname = "colored"
                        if mg > mr + 35 and mg > mb + 25: cname = "green"
                        elif mr > mg + 40 and mr > mb + 40: cname = "red"
                        elif mb > mr + 35 and mb > mg + 15: cname = "blue"
                        elif mr > 100 and mb > 140 and mg < 110: cname = "purple"
                        elif mr > 180 and mg > 120 and mb < 90: cname = "orange/yellow"
                        boxes.append((x0 + min_x * step, y0 + min_y * step, bw, bh, cname))
            boxes.sort(key=lambda b: (b[1] // 24, b[0]))
            for bx, by, bw, bh, cname in boxes[:16]:
                out.append({
                    "id": nid,
                    "tag": "canvas_region",
                    "category": "button",
                    "label": f"{cname} canvas button",
                    "rect": [bx, by, bw, bh],
                    "center": [bx + bw // 2, by + bh // 2],
                    "is_canvas_region": True,
                })
                nid += 1
        return out

    def observe(self, show_marks: bool = True, tag: str | None = None) -> Observation:
        self.start()
        p = self.page
        clocks = StepClocks()

        # First compute clean visual diff (without overlay!)
        td0 = time.perf_counter()
        try:
            p.evaluate("() => window.__seawander && window.__seawander.cleanupOverlay()")
        except Exception:
            pass
        clean_gray, clean_im = self._compute_clean_snap(p)
        pixel_diff_pct: float | None = None
        if clean_gray is not None and self._last_clean_gray is not None and clean_gray.shape == self._last_clean_gray.shape:
            diff_arr = np.abs(clean_gray - self._last_clean_gray)
            pixel_diff_pct = float(np.mean(diff_arr > 8.0) * 100.0)
        self._last_clean_gray = clean_gray
        clocks.diff_ms = (time.perf_counter() - td0) * 1000.0

        # If canvas updated significantly, clear yellow highlight so it doesn't visually obscure the new canvas state
        hl_rect = self._last_highlight_rect
        if pixel_diff_pct is not None and pixel_diff_pct >= 0.35:
            hl_rect = None

        # Mark DOM + Shadow DOM + Iframes
        tm0 = time.perf_counter()
        self._ensure_engine(p)
        raw_dom = p.evaluate(
            "(opts) => window.__seawander.observeAndMark(opts)",
            {
                "showMarks": show_marks,
                "showCanvasGrid": True,
                "maxElements": 140,
                "highlightRect": hl_rect,
            },
        )
        # If substantial <canvas> UIs are present, detect visual button regions & overlay cyan SoM badges!
        if show_marks and clean_im is not None and raw_dom.get("canvases"):
            next_id = len(raw_dom["elements"]) + 1
            cv_regs = self._detect_canvas_regions(clean_im, raw_dom["canvases"], start_id=next_id)
            if cv_regs:
                raw_dom["elements"].extend(cv_regs)
                p.evaluate(
                    "(opts) => window.__seawander.observeAndMark(opts)",
                    {
                        "showMarks": show_marks,
                        "showCanvasGrid": True,
                        "maxElements": 140,
                        "highlightRect": hl_rect,
                        "extraRegions": cv_regs,
                    },
                )
        clocks.dom_mark_ms = (time.perf_counter() - tm0) * 1000.0

        # Capture annotated screenshot
        tc0 = time.perf_counter()
        img_bytes = p.screenshot(type="jpeg", quality=self.jpeg_quality)
        clocks.capture_ms = (time.perf_counter() - tc0) * 1000.0

        self._step_num += 1
        shot_path: str | None = None
        if self.artifact_dir is not None:
            suffix = f"_{tag}" if tag else ""
            fp = self.artifact_dir / f"step_{self._step_num:02d}{suffix}.jpg"
            fp.write_bytes(img_bytes)
            shot_path = str(fp)

        img_b64 = base64.b64encode(img_bytes).decode("ascii")
        img_hash = hashlib.sha256(img_bytes).hexdigest()[:16]

        # Build tabs list
        tabs = []
        for idx, pg in enumerate(self._pages):
            if pg.is_closed():
                continue
            try:
                tabs.append({"index": idx, "url": pg.url, "title": pg.title()})
            except Exception:
                tabs.append({"index": idx, "url": "", "title": ""})

        # Compute DOM hash + delta vs previous observation
        sig_items = [
            (e["tag"], e.get("label", ""), e.get("value", ""), e.get("checked"), e.get("disabled"))
            for e in raw_dom["elements"]
        ]
        dom_payload = json.dumps(
            {
                "url": raw_dom["url"],
                "alerts": raw_dom["alerts"],
                "modals": [m["text"] for m in raw_dom["modals"]],
                "els": sig_items,
                "text": raw_dom["visible_text"][:900],
            },
            sort_keys=True,
        )
        dom_hash = hashlib.sha256(dom_payload.encode("utf-8")).hexdigest()[:16]

        diff: dict[str, Any] = {}
        if self._last_obs is not None:
            prev = self._last_obs
            url_changed = raw_dom["url"] != prev.url
            prev_labels = {f"{e['tag']}:{e.get('label','')}" for e in prev.elements}
            cur_labels = {f"{e['tag']}:{e.get('label','')}" for e in raw_dom["elements"]}
            added = sorted(cur_labels - prev_labels)
            removed = sorted(prev_labels - cur_labels)
            prev_vals = {f"{e['tag']}:{e.get('label','')}": (e.get("value"), e.get("checked")) for e in prev.elements}
            val_changes = []
            for e in raw_dom["elements"]:
                k = f"{e['tag']}:{e.get('label','')}"
                cur_v = (e.get("value"), e.get("checked"))
                if k in prev_vals and prev_vals[k] != cur_v:
                    val_changes.append(f"{k}={cur_v[0] if cur_v[0] not in (None,'') else cur_v[1]}")
            new_alerts = [a for a in raw_dom["alerts"] if a not in prev.alerts]
            new_downloads = [
                f"{dl['filename']} ({dl['bytes']}B)"
                for dl in self._downloads[len(prev.downloads):]
            ]
            no_effect = (
                not url_changed
                and dom_hash == prev.dom_hash
                and (pixel_diff_pct is not None and pixel_diff_pct < 0.25)
                and len(self._pages) == len(prev.tabs)
                and len(self._downloads) == len(prev.downloads)
            )
            diff = {
                "url_changed": url_changed,
                "pixel_diff_pct": pixel_diff_pct,
                "added_labels": added,
                "removed_labels": removed,
                "value_changes": val_changes,
                "new_alerts": new_alerts,
                "new_downloads": new_downloads,
                "no_effect": no_effect,
            }

        # Clean lossless 1:1 PNG crop of the primary <canvas> (zero JPEG compression blur for tiny canvas OCR!)
        canvas_crop_b64: str | None = None
        if raw_dom.get("canvases"):
            cv0 = raw_dom["canvases"][0]
            vw, vh = self.viewport
            cx0 = max(0, int(cv0["x"]))
            cy0 = max(0, int(cv0["y"]))
            cw = min(vw - cx0, int(cv0["w"]))
            ch = min(vh - cy0, int(cv0["h"]))
            if cw >= 120 and ch >= 80:
                try:
                    # Capture lossless PNG directly from page (with overlay momentarily hidden!)
                    p.evaluate("() => window.__seawander && window.__seawander.cleanupOverlay()")
                    png_crop = p.screenshot(type="png", clip={"x": cx0, "y": cy0, "width": cw, "height": ch})
                    canvas_crop_b64 = base64.b64encode(png_crop).decode("ascii")
                except Exception:
                    if clean_im is not None:
                        buf = io.BytesIO()
                        clean_im.crop((cx0, cy0, cx0 + cw, cy0 + ch)).save(buf, format="PNG")
                        canvas_crop_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        obs = Observation(
            url=raw_dom["url"],
            title=raw_dom["title"],
            viewport=tuple(raw_dom["viewport"]),
            scroll=raw_dom["scroll"],
            modals=raw_dom["modals"],
            alerts=raw_dom["alerts"],
            canvases=raw_dom["canvases"],
            elements=raw_dom["elements"],
            total_candidates=raw_dom["total_candidates"],
            visible_text=raw_dom["visible_text"],
            tabs=tabs,
            active_tab=self._active_idx,
            downloads=list(self._downloads),
            screenshot_b64=img_b64,
            screenshot_mime="image/jpeg",
            screenshot_path=shot_path,
            image_hash=img_hash,
            dom_hash=dom_hash,
            canvas_crop_b64=canvas_crop_b64,
            diff=diff,
            clocks=clocks,
        )
        self._last_obs = obs
        return obs

    def _find_el_meta(self, sid: int) -> dict[str, Any] | None:
        if self._last_obs is None:
            return None
        for e in self._last_obs.elements:
            if e["id"] == sid:
                return e
        return None

    def _execute_one(self, act: dict[str, Any], allow_destructive: bool = False) -> dict[str, Any]:
        p = self.page
        kind = str(act.get("type") or act.get("action") or "").strip().lower()
        self._last_highlight_rect = None

        # Remove our SoM overlay before dispatching pointer events so nothing interferes
        try:
            p.evaluate("() => window.__seawander && window.__seawander.cleanupOverlay()")
        except Exception:
            pass

        if kind == "navigate":
            url = str(act.get("url") or "").strip()
            if not url:
                return {"ok": False, "error": "navigate requires url"}
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            p.goto(url, wait_until="domcontentloaded", timeout=20000)
            return {"ok": True, "action": "navigate", "url": p.url, "navigated": True}

        if kind == "back":
            p.go_back(wait_until="domcontentloaded", timeout=10000)
            return {"ok": True, "action": "back", "url": p.url, "navigated": True}

        if kind == "wait":
            ms = int(act.get("ms") or 600)
            time.sleep(max(0.05, min(ms / 1000.0, 5.0)))
            return {"ok": True, "action": "wait", "ms": ms}

        if kind == "scroll":
            direction = str(act.get("direction") or "down").lower()
            amount = int(act.get("amount") or 520)
            dy = amount if direction == "down" else (-amount if direction == "up" else 0)
            dx = amount if direction == "right" else (-amount if direction == "left" else 0)
            p.mouse.wheel(dx, dy)
            return {"ok": True, "action": "scroll", "direction": direction, "amount": amount}

        if kind == "press":
            key = str(act.get("key") or "Enter")
            p.keyboard.press(key)
            return {"ok": True, "action": "press", "key": key}

        if kind == "switch_tab":
            idx = int(act.get("tab_index", 0))
            if 0 <= idx < len(self._pages) and not self._pages[idx].is_closed():
                self._active_idx = idx
                try:
                    self._pages[idx].bring_to_front()
                except Exception:
                    pass
                return {"ok": True, "action": "switch_tab", "active_tab": idx, "navigated": True}
            return {"ok": False, "error": f"Invalid tab_index={idx} (open={len(self._pages)})"}

        if kind == "click_xy":
            x = float(act.get("x", 0))
            y = float(act.get("y", 0))
            # Support normalized 0..1000 coordinates if flag set
            if act.get("relative"):
                x = x * self.viewport[0] / 1000.0
                y = y * self.viewport[1] / 1000.0
            if self.safe_mode and not allow_destructive and self._last_obs is not None:
                for el in self._last_obs.elements:
                    rx, ry, rw, rh = el.get("rect", [0, 0, 0, 0])
                    if rx <= x <= rx + rw and ry <= y <= ry + rh:
                        lbl = str(el.get("label") or "").strip()
                        if lbl and WEB_DESTRUCTIVE_LABEL_RE.search(lbl):
                            return {
                                "ok": False,
                                "action": "click_xy",
                                "label": lbl,
                                "blocked_by_safety_gate": True,
                                "error": (
                                    f"SAFETY GATE: Blocked click_xy on destructive button '{lbl}'. "
                                    "Ask the user for explicit confirmation before retrying."
                                ),
                            }
            self._last_highlight_rect = [int(x) - 18, int(y) - 18, 36, 36]
            p.mouse.click(x, y)
            return {"ok": True, "action": "click_xy", "x": round(x, 1), "y": round(y, 1)}

        if kind in ("click", "hover", "fill", "type", "select", "set_range"):
            sid = act.get("id")
            if sid is None:
                return {"ok": False, "error": f"{kind} requires element id"}
            sid = int(sid)
            meta = self._find_el_meta(sid)
            if meta:
                self._last_highlight_rect = list(meta["rect"])

            if kind == "click":
                if self.safe_mode and not allow_destructive and meta:
                    lbl = str(meta.get("label") or "").strip()
                    if lbl and WEB_DESTRUCTIVE_LABEL_RE.search(lbl):
                        return {
                            "ok": False,
                            "action": "click",
                            "id": sid,
                            "label": lbl,
                            "blocked_by_safety_gate": True,
                            "error": (
                                f"SAFETY GATE: Blocked click on destructive button '{lbl}'. "
                                "Ask the user for explicit confirmation before calling again with allow_destructive=True."
                            ),
                        }
                return self._self_healing_click(sid, meta)
            if kind == "hover":
                return self._self_healing_hover(sid, meta)
            if kind in ("fill", "type", "set_range"):
                text = str(act.get("text") if act.get("text") is not None else act.get("value", ""))
                press_enter = bool(act.get("press_enter", False))
                res = self._self_healing_fill(sid, meta, text, press_enter=press_enter)
                return res
            if kind == "select":
                val = str(act.get("value") if act.get("value") is not None else act.get("text", ""))
                return self._self_healing_select(sid, meta, val)

        return {"ok": False, "error": f"Unknown action type: {kind}"}

    def _self_healing_click(self, sid: int, meta: dict[str, Any] | None) -> dict[str, Any]:
        p = self.page
        url_before = p.url
        n_tabs_before = len(self._pages)

        # Stage 1: Native Playwright locator for top-level non-iframe, non-canvas-region elements
        if meta and not meta.get("framePath") and not meta.get("inShadow") and not meta.get("is_canvas_region"):
            try:
                loc = p.locator(f'[data-seawander-id="{sid}"]').first
                loc.click(timeout=2200)
                return {
                    "ok": True, "action": "click", "id": sid, "method": "pw_locator",
                    "navigated": (p.url != url_before or len(self._pages) != n_tabs_before),
                }
            except Exception:
                pass

        # Stage 2: Exact center coordinate click (works seamlessly across Shadow DOM & Iframes!)
        if meta:
            cx, cy = meta["center"]
            try:
                p.mouse.click(cx, cy)
                return {
                    "ok": True, "action": "click", "id": sid, "method": "mouse_xy",
                    "navigated": (p.url != url_before or len(self._pages) != n_tabs_before),
                }
            except Exception:
                pass

        # Stage 3: JS dispatch inside Document / ShadowRoot / Same-Origin Iframe
        self._ensure_engine(p)
        res = p.evaluate("([id]) => window.__seawander.jsActById(id, 'click', null)", [sid])
        if res.get("ok"):
            res["action"] = "click"
            res["id"] = sid
            res["navigated"] = (p.url != url_before or len(self._pages) != n_tabs_before)
            return res
        return {"ok": False, "action": "click", "id": sid, "error": res.get("error", "All click stages failed")}

    def _self_healing_hover(self, sid: int, meta: dict[str, Any] | None) -> dict[str, Any]:
        p = self.page
        if meta:
            cx, cy = meta["center"]
            try:
                p.mouse.move(cx, cy)
            except Exception:
                pass
        self._ensure_engine(p)
        res = p.evaluate("([id]) => window.__seawander.jsActById(id, 'hover', null)", [sid])
        return {"ok": True, "action": "hover", "id": sid, "method": "mouse_move+js_hover", "js_ok": res.get("ok", False)}

    def _self_healing_fill(
        self, sid: int, meta: dict[str, Any] | None, text: str, press_enter: bool = False
    ) -> dict[str, Any]:
        p = self.page
        # Range sliders & date inputs work most reliably via JS native setter + input/change events!
        if meta and meta.get("type") in ("range", "date", "time", "color"):
            self._ensure_engine(p)
            res = p.evaluate("([id, val]) => window.__seawander.jsActById(id, 'fill', val)", [sid, text])
            if res.get("ok"):
                if press_enter:
                    p.keyboard.press("Enter")
                return {"ok": True, "action": "fill", "id": sid, "method": "js_native_input", "value": text}

        # Stage 1: Playwright fill for ordinary top-level inputs
        if meta and not meta.get("framePath") and not meta.get("inShadow"):
            try:
                loc = p.locator(f'[data-seawander-id="{sid}"]').first
                loc.click(timeout=1800)
                loc.fill(text, timeout=2200)
                if press_enter:
                    loc.press("Enter")
                return {"ok": True, "action": "fill", "id": sid, "method": "pw_fill", "value": text}
            except Exception:
                pass

        # Stage 2: JS React/Vue controlled setter (handles Shadow DOM + Iframes cleanly!)
        self._ensure_engine(p)
        res = p.evaluate("([id, val]) => window.__seawander.jsActById(id, 'fill', val)", [sid, text])
        if res.get("ok"):
            if press_enter:
                p.keyboard.press("Enter")
            return {"ok": True, "action": "fill", "id": sid, "method": res.get("method", "js_fill"), "value": text}

        # Stage 3: Click center + Ctrl+A + keyboard.type
        if meta:
            cx, cy = meta["center"]
            try:
                p.mouse.click(cx, cy)
                p.keyboard.press("Meta+a" if platform.system() == "Darwin" else "Control+a")
                p.keyboard.type(text, delay=8)
                if press_enter:
                    p.keyboard.press("Enter")
                return {"ok": True, "action": "fill", "id": sid, "method": "mouse+keyboard", "value": text}
            except Exception as e:
                return {"ok": False, "action": "fill", "id": sid, "error": str(e)}
        return {"ok": False, "action": "fill", "id": sid, "error": res.get("error", "fill failed")}

    def _self_healing_select(self, sid: int, meta: dict[str, Any] | None, val: str) -> dict[str, Any]:
        p = self.page
        if meta and meta.get("tag") == "select":
            self._ensure_engine(p)
            res = p.evaluate("([id, v]) => window.__seawander.jsActById(id, 'select', v)", [sid, val])
            if res.get("ok"):
                return {"ok": True, "action": "select", "id": sid, "method": "js_select", "selected": res.get("selected")}
            if not meta.get("framePath") and not meta.get("inShadow"):
                try:
                    loc = p.locator(f'[data-seawander-id="{sid}"]').first
                    try:
                        loc.select_option(label=val, timeout=2000)
                    except Exception:
                        loc.select_option(value=val, timeout=2000)
                    return {"ok": True, "action": "select", "id": sid, "method": "pw_select", "selected": val}
                except Exception as e:
                    return {"ok": False, "action": "select", "id": sid, "error": str(e)}
        # For custom comboboxes (<button role="combobox">), click it to open listbox!
        return self._self_healing_click(sid, meta)

    def act_batch(
        self, actions: list[dict[str, Any]], allow_destructive: bool = False
    ) -> tuple[list[dict[str, Any]], Observation]:
        """Execute 1..N batched actions, stopping early if navigation/new-tab/error/safety-gate occurs."""
        t0 = time.perf_counter()
        results: list[dict[str, Any]] = []
        for idx, act in enumerate(actions):
            res = self._execute_one(act, allow_destructive=allow_destructive)
            results.append(res)
            if not res.get("ok"):
                break
            if res.get("navigated") and idx + 1 < len(actions):
                # DOM indices are now stale; stop batch cleanly so the model re-observes!
                results.append({"stopped_batch": "navigation_or_new_tab"})
                break
            if idx + 1 < len(actions):
                time.sleep(0.06)
        act_ms = (time.perf_counter() - t0) * 1000.0
        settle_ms = self.settle(max_wait_ms=1600, quiet_ms=130)
        obs = self.observe(show_marks=True)
        obs.clocks.act_ms = act_ms
        obs.clocks.settle_ms = settle_ms
        return results, obs
