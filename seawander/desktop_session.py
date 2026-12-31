"""SeaWander macOS / Cross-Platform Desktop CUA Engine.

Provides:
  - Native macOS screen capture with exact Retina (2x/3x) logical coordinate mapping
  - Native macOS Accessibility Tree (AXUIElement) extraction across active apps, dialogs, and menu bars
  - Color-coded non-overlapping Set-of-Mark (SoM) overlays + automatic coordinate grid fallback
  - Background Mode (AXPress / AXSetValue without stealing the mouse cursor)
    with automatic self-healing fallback to Quartz CGEvent mouse/keyboard/Unicode/hotkey actuation
  - Safety Gate blocking destructive clicks (Delete/Pay/Empty Trash/Format) unless approved
  - Pixel + Accessibility DOM delta feedback for Two-Brain S1/S2 closed-loop execution
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont


# ---------------------------------------------------------------------------
# Safety Gate patterns (destructive UI click guard)
# ---------------------------------------------------------------------------

DESTRUCTIVE_LABEL_RE = re.compile(
    r"\b("
    r"empty\s+trash|erase(\s+all|\s+disk)?|format(\s+disk)?|delete\s+permanently|"
    r"permanently\s+delete|destroy|wipe|factory\s+reset|uninstall|"
    r"pay\s+now|confirm\s+pay(ment)?|complete\s+purchase|confirm\s+purchase|"
    r"place\s+order|submit\s+order|buy\s+now|send\s+email|"
    r"send\s+money|transfer\s+funds|wire\s+transfer|authorize\s+charge|"
    r"shut\s+down|restart\s+now|log\s+out|"
    r"xóa\s+vĩnh\s+viễn|dọn\s+sạch\s+thùng\s+rác|định\s+dạng(\s+ổ\s+đĩa)?|"
    r"thanh\s+toán\s+ngay|chuyển\s+tiền"
    r")\b",
    re.IGNORECASE,
)

_BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _strip_bidi(text: str) -> str:
    return _BIDI_RE.sub("", text).strip()

# macOS AX roles categorized by color (matching Web SoM palette so VLM grounding transfers!)
ROLE_COLORS: dict[str, str] = {
    # Green = Buttons / Actions
    "AXButton": "#00c853",
    "AXToolbarButton": "#00c853",
    "AXRadioButton": "#00c853",
    "AXIncrementor": "#00c853",
    # Orange = Inputs / Forms / Toggles / Sliders
    "AXTextField": "#ff6d00",
    "AXTextArea": "#ff6d00",
    "AXSearchField": "#ff6d00",
    "AXSecureTextField": "#ff6d00",
    "AXComboBox": "#ff6d00",
    "AXCheckBox": "#ff6d00",
    "AXSlider": "#ff6d00",
    "AXPopUpButton": "#ff6d00",
    # Purple = Menus / Tabs / Disclosures / Navigation
    "AXMenuItem": "#aa00ff",
    "AXMenuButton": "#aa00ff",
    "AXMenuBarItem": "#aa00ff",
    "AXTab": "#aa00ff",
    "AXTabButton": "#aa00ff",
    "AXDisclosureTriangle": "#aa00ff",
    "AXSegmentedControl": "#aa00ff",
    # Blue = Links / Rows / Selectable items
    "AXLink": "#2979ff",
    "AXRow": "#2979ff",
    "AXCell": "#2979ff",
    "AXOutlineRow": "#2979ff",
    "AXStaticText": "#2979ff",
}

INTERACTIVE_AX_ROLES = set(ROLE_COLORS.keys()) - {"AXStaticText", "AXRow", "AXCell"}

# macOS virtual keycodes (Carbon/HIToolbox Events.h)
MAC_KEYCODES: dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "`": 50,
    "return": 36, "enter": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 51,
    "forwarddelete": 117, "escape": 53, "esc": 53,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
    "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
}

# Shifted US-ANSI punctuation/operator characters emitted by CAB (e.g. K *, K +, K ?)
SHIFTED_MAC_KEYS: dict[str, str] = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8",
    "(": "9", ")": "0", "_": "-", "+": "=", "{": "[", "}": "]", "|": "\\",
    ":": ";", "\"": "'", "<": ",", ">": ".", "?": "/", "~": "`",
}

MODIFIER_ALIASES: dict[str, str] = {
    "cmd": "command",
    "command": "command",
    "meta": "command",
    "super": "command",
    "ctrl": "control",
    "control": "control",
    "alt": "option",
    "opt": "option",
    "option": "option",
    "shift": "shift",
}


@dataclass
class DesktopClocks:
    capture_ms: float = 0.0
    ax_ms: float = 0.0
    draw_ms: float = 0.0
    act_ms: float = 0.0
    diff_ms: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "capture_ms": round(self.capture_ms, 1),
            "ax_ms": round(self.ax_ms, 1),
            "draw_ms": round(self.draw_ms, 1),
            "act_ms": round(self.act_ms, 1),
            "diff_ms": round(self.diff_ms, 1),
        }


@dataclass
class DesktopElement:
    id: int
    role: str
    label: str
    bbox: tuple[int, int, int, int]  # logical screen points (x, y, w, h)
    center: tuple[int, int]  # logical screen points (cx, cy)
    value: str = ""
    subrole: str = ""
    enabled: bool = True
    focused: bool = False
    actions: list[str] = field(default_factory=list)
    app_name: str = ""
    window_title: str = ""
    in_dialog: bool = False
    ax_ref: Any = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "subrole": self.subrole,
            "label": self.label,
            "value": self.value,
            "enabled": self.enabled,
            "focused": self.focused,
            "actions": self.actions,
            "bbox": list(self.bbox),
            "center": list(self.center),
            "app_name": self.app_name,
            "window_title": self.window_title,
            "in_dialog": self.in_dialog,
        }


@dataclass
class DesktopObservation:
    platform_name: str
    active_app: str
    active_bundle_id: str
    active_window: str
    screen_logical: tuple[int, int]
    image_size: tuple[int, int]
    retina_scale: float
    elements: list[DesktopElement]
    running_apps: list[str]
    dialogs: list[str]
    screenshot_b64: str
    screenshot_mime: str
    screenshot_path: str | None
    image_hash: str
    ax_hash: str
    grid_overlay: bool = False
    permissions_warning: str | None = None
    diff: dict[str, Any] = field(default_factory=dict)
    clocks: DesktopClocks = field(default_factory=DesktopClocks)

    def format_elements_compact(self, max_items: int = 70) -> str:
        lines: list[str] = []
        for el in self.elements[:max_items]:
            short_role = el.role[2:] if el.role.startswith("AX") else el.role
            parts = [f"[{el.id}] <{short_role}>"]
            if el.label:
                parts.append(f'"{el.label[:75]}"')
            if el.value:
                parts.append(f'val="{el.value[:50]}"')
            if not el.enabled:
                parts.append("DISABLED")
            if el.focused:
                parts.append("FOCUSED")
            if el.in_dialog:
                parts.append("(dialog)")
            if "AXPress" in el.actions:
                parts.append("[bg-ok]")
            cx, cy = el.center
            parts.append(f"@({cx},{cy})")
            lines.append(" ".join(parts))
        if len(self.elements) > max_items:
            lines.append(f"... ({len(self.elements) - max_items} more elements omitted)")
        return "\n".join(lines) if lines else "(no Accessibility elements found — use click_xy(x, y) with the pink coordinate grid!)"

    def format_prompt_text(self) -> str:
        lw, lh = self.screen_logical
        iw, ih = self.image_size
        sections = [
            f"OS: {self.platform_name} | Logical Screen: {lw}x{lh} (image {iw}x{ih}, scale={self.retina_scale:.2f}x)",
            f"Active App: {self.active_app} ({self.active_bundle_id or 'unknown'}) | Window: {self.active_window or '(untitled)'}",
        ]
        if self.running_apps:
            sections.append("Open Apps: " + ", ".join(self.running_apps[:16]))
        if self.permissions_warning:
            sections.append(f"PERMISSIONS WARNING: {self.permissions_warning}")
        if self.dialogs:
            sections.append("ACTIVE DIALOG / SHEET DETECTED: " + " | ".join(self.dialogs[:4]))
        if self.grid_overlay:
            sections.append(
                f"COORDINATE GRID ACTIVE: Use click_xy(x, y) with logical screen coordinates (0..{lw}, 0..{lh}) shown on the pink grid!"
            )
        if self.diff:
            d = self.diff
            dparts = []
            if d.get("app_changed"):
                dparts.append(f"App switched -> {self.active_app}")
            if d.get("window_changed"):
                dparts.append(f"Window changed -> {self.active_window}")
            if d.get("pixel_diff_pct") is not None:
                dparts.append(f"pixel_diff={d['pixel_diff_pct']:.2f}%")
            if d.get("added_labels"):
                dparts.append(f"added={d['added_labels'][:6]}")
            if d.get("removed_labels"):
                dparts.append(f"removed={d['removed_labels'][:4]}")
            if d.get("no_effect"):
                dparts.append("WARNING: LAST ACTION HAD NO VISIBLE OR ACCESSIBILITY EFFECT!")
            if dparts:
                sections.append("DELTA SINCE LAST STEP: " + " ; ".join(dparts))

        sections.append(
            "DESKTOP UI ELEMENTS (use [id] for click/fill; [bg-ok] supports zero-mouse-hijack AXPress):\n"
            + self.format_elements_compact(max_items=70)
        )
        return "\n\n".join(sections)


# ---------------------------------------------------------------------------
# Backend Interface + macOS Native Implementation + Mock Test Backend
# ---------------------------------------------------------------------------

class DesktopBackend:
    """Abstract OS backend for screen capture, Accessibility tree, and input actuation."""

    name: str = "base"

    def check_permissions(self) -> dict[str, Any]:
        return {"platform": platform.system(), "accessibility": False, "screen_recording": False, "warnings": []}

    def get_logical_screen_size(self) -> tuple[int, int]:
        raise NotImplementedError

    def capture_screen(self, app_name: str | None = None) -> tuple[Image.Image, tuple[int, int], float]:
        """Returns (PIL.Image RGB, (logical_w, logical_h), retina_scale)."""
        raise NotImplementedError

    def list_running_apps(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_active_context(self) -> tuple[str, str, str, int]:
        """Returns (app_name, bundle_id, window_title, pid)."""
        raise NotImplementedError

    def collect_elements(
        self,
        logical_size: tuple[int, int],
        target_app: str | None = None,
        max_elements: int = 85,
        timeout_s: float = 0.45,
    ) -> tuple[list[DesktopElement], list[str]]:
        """Returns (elements, active_dialogs)."""
        raise NotImplementedError

    def ax_press(self, el: DesktopElement) -> tuple[bool, str]:
        return False, "ax_not_supported"

    def ax_set_value(self, el: DesktopElement, text: str) -> tuple[bool, str]:
        return False, "ax_not_supported"

    def mouse_click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None:
        raise NotImplementedError

    def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        raise NotImplementedError

    def mouse_scroll(self, direction: str, amount: int = 5, x: int | None = None, y: int | None = None) -> None:
        raise NotImplementedError

    def type_unicode(self, text: str) -> None:
        raise NotImplementedError

    def press_hotkey(self, keys: list[str]) -> None:
        raise NotImplementedError

    def open_or_focus_app(self, app_name: str) -> str:
        raise NotImplementedError


def _try_import_macos() -> dict[str, Any]:
    mods: dict[str, Any] = {}
    try:
        import Quartz  # type: ignore
        mods["Quartz"] = Quartz
    except Exception:
        pass
    try:
        import AppKit  # type: ignore
        mods["AppKit"] = AppKit
    except Exception:
        pass
    try:
        import ApplicationServices as AS  # type: ignore
        mods["AS"] = AS
    except Exception:
        pass
    return mods


class MacOSDesktopBackend(DesktopBackend):
    """Native macOS SeaWander backend using Quartz + AppKit + AXUIElement (zero mouse hijack where AX works)."""

    name = "macOS"

    def __init__(self) -> None:
        self._m = _try_import_macos()

    def _has_quartz(self) -> bool:
        return "Quartz" in self._m

    def _has_ax(self) -> bool:
        return "AS" in self._m and "AppKit" in self._m

    def check_permissions(self) -> dict[str, Any]:
        warnings: list[str] = []
        ax_ok = False
        sr_ok = False
        has_pyobjc = self._has_quartz() and self._has_ax()

        if not has_pyobjc:
            warnings.append(
                "PyObjC frameworks missing. Install: pip install pyobjc-framework-Quartz "
                "pyobjc-framework-Cocoa pyobjc-framework-ApplicationServices"
            )
        else:
            AS = self._m["AS"]
            Quartz = self._m["Quartz"]
            try:
                ax_ok = bool(AS.AXIsProcessTrusted())
            except Exception:
                ax_ok = False
            if not ax_ok:
                warnings.append(
                    "macOS Accessibility permission NOT granted. Enable your terminal/dsh in: "
                    "System Settings -> Privacy & Security -> Accessibility"
                )
            try:
                if hasattr(Quartz, "CGPreflightScreenCaptureAccess"):
                    sr_ok = bool(Quartz.CGPreflightScreenCaptureAccess())
                else:
                    sr_ok = True
            except Exception:
                sr_ok = False
            if not sr_ok:
                warnings.append(
                    "macOS Screen Recording permission NOT granted. Enable your terminal/dsh in: "
                    "System Settings -> Privacy & Security -> Screen & System Audio Recording"
                )

        return {
            "platform": f"macOS {platform.mac_ver()[0]}",
            "pyobjc_ready": has_pyobjc,
            "accessibility": ax_ok,
            "screen_recording": sr_ok,
            "warnings": warnings,
        }

    def get_logical_screen_size(self) -> tuple[int, int]:
        if self._has_quartz():
            Quartz = self._m["Quartz"]
            b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
            return max(1, int(round(b.size.width))), max(1, int(round(b.size.height)))
        if "AppKit" in self._m:
            AppKit = self._m["AppKit"]
            scr = AppKit.NSScreen.mainScreen()
            if scr is not None:
                f = scr.frame()
                return max(1, int(round(f.size.width))), max(1, int(round(f.size.height)))
        return (1440, 900)

    def capture_screen(self, app_name: str | None = None) -> tuple[Image.Image, tuple[int, int], float]:
        lw, lh = self.get_logical_screen_size()
        # Fast zero-subprocess in-memory Quartz capture (~8ms vs ~250ms screencapture CLI!)
        if self._has_quartz():
            try:
                from .video_stream import capture_macos_in_memory
                rgb, (qlw, qlh), _ = capture_macos_in_memory(max_width=0)
                img = Image.fromarray(rgb, mode="RGB")
                retina_scale = float(img.width) / float(max(1, qlw))
                return img, (qlw, qlh), retina_scale
            except Exception:
                pass
        # Fallback: native macOS `screencapture -x -t png`
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_path = tf.name
        try:
            cmd = ["screencapture", "-x", "-t", "png", "-m", tmp_path]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if r.returncode != 0 or not Path(tmp_path).exists() or Path(tmp_path).stat().st_size == 0:
                raise RuntimeError(
                    f"screencapture failed (rc={r.returncode}): {r.stderr.strip()}. "
                    "Grant Screen Recording permission in System Settings -> Privacy & Security -> Screen & System Audio Recording."
                )
            img = Image.open(tmp_path).convert("RGB")
            img.load()
        finally:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except Exception:
                pass

        pw, ph = img.size
        retina_scale = float(pw) / float(max(1, lw))
        return img, (lw, lh), retina_scale

    def list_running_apps(self) -> list[dict[str, Any]]:
        if "AppKit" not in self._m:
            return []
        AppKit = self._m["AppKit"]
        ws = AppKit.NSWorkspace.sharedWorkspace()
        front = ws.frontmostApplication()
        front_pid = int(front.processIdentifier()) if front is not None else -1
        apps: list[dict[str, Any]] = []
        for app in ws.runningApplications():
            try:
                # Activation policy 0 = Regular GUI app (in Dock)
                if int(app.activationPolicy()) != 0:
                    continue
                pid = int(app.processIdentifier())
                name = str(app.localizedName() or "")
                bid = str(app.bundleIdentifier() or "")
                if not name:
                    continue
                apps.append({
                    "name": name,
                    "bundle_id": bid,
                    "pid": pid,
                    "active": pid == front_pid,
                })
            except Exception:
                continue
        apps.sort(key=lambda a: (not a["active"], a["name"].lower()))
        return apps

    def _find_app_pid(self, target_app: str | None) -> tuple[str, str, int]:
        if "AppKit" not in self._m:
            return ("unknown", "", -1)
        AppKit = self._m["AppKit"]
        ws = AppKit.NSWorkspace.sharedWorkspace()
        if target_app:
            low = target_app.strip().lower()
            apps = list(ws.runningApplications())
            # Priority 1: Exact name/bundle match on Regular GUI apps (activationPolicy == 0)
            # Prevents e.g. target_app="X" from matching background "ViewBridgeAuxiliary"!
            for policy_only in (True, False):
                for app in apps:
                    try:
                        if policy_only and int(app.activationPolicy()) != 0:
                            continue
                    except Exception:
                        continue
                    name = str(app.localizedName() or "")
                    bid = str(app.bundleIdentifier() or "")
                    if low == name.lower() or low == bid.lower():
                        return (name, bid, int(app.processIdentifier()))
            # Priority 2: Substring match on Regular GUI apps first, then any app
            for policy_only in (True, False):
                for app in apps:
                    try:
                        if policy_only and int(app.activationPolicy()) != 0:
                            continue
                    except Exception:
                        continue
                    name = str(app.localizedName() or "")
                    bid = str(app.bundleIdentifier() or "")
                    if low in name.lower() or low in bid.lower():
                        return (name, bid, int(app.processIdentifier()))
        front = ws.frontmostApplication()
        if front is not None:
            return (
                str(front.localizedName() or "unknown"),
                str(front.bundleIdentifier() or ""),
                int(front.processIdentifier()),
            )
        return ("unknown", "", -1)

    def _ax_attr(self, el: Any, attr: str) -> Any:
        AS = self._m["AS"]
        err, val = AS.AXUIElementCopyAttributeValue(el, attr, None)
        return val if err == 0 else None

    def _ax_actions(self, el: Any) -> list[str]:
        AS = self._m["AS"]
        err, acts = AS.AXUIElementCopyActionNames(el, None)
        if err == 0 and acts:
            return [str(a) for a in acts]
        return []

    def _ax_rect(self, el: Any) -> tuple[int, int, int, int] | None:
        AS = self._m["AS"]
        Quartz = self._m["Quartz"]
        pos_val = self._ax_attr(el, "AXPosition")
        size_val = self._ax_attr(el, "AXSize")
        if pos_val is None or size_val is None:
            return None
        try:
            ok1, pt = AS.AXValueGetValue(pos_val, AS.kAXValueCGPointType, None)
            ok2, sz = AS.AXValueGetValue(size_val, AS.kAXValueCGSizeType, None)
            if ok1 and ok2:
                x, y = int(round(pt.x)), int(round(pt.y))
                w, h = int(round(sz.width)), int(round(sz.height))
                if w >= 6 and h >= 6:
                    return (x, y, w, h)
        except Exception:
            # Fallback string parse of AXValue repr if signature differs across PyObjC versions
            try:
                sp = str(pos_val)
                ss = str(size_val)
                mp = re.search(r"x:([-\d.]+)\s+y:([-\d.]+)", sp)
                ms = re.search(r"w:([-\d.]+)\s+h:([-\d.]+)", ss)
                if mp and ms:
                    x, y = int(round(float(mp.group(1)))), int(round(float(mp.group(2))))
                    w, h = int(round(float(ms.group(1)))), int(round(float(ms.group(2))))
                    if w >= 6 and h >= 6:
                        return (x, y, w, h)
            except Exception:
                pass
        return None

    def get_active_context(self) -> tuple[str, str, str, int]:
        name, bid, pid = self._find_app_pid(None)
        win_title = ""
        if pid > 0 and self._has_ax():
            AS = self._m["AS"]
            try:
                if AS.AXIsProcessTrusted():
                    app_el = AS.AXUIElementCreateApplication(pid)
                    win = self._ax_attr(app_el, "AXFocusedWindow") or self._ax_attr(app_el, "AXMainWindow")
                    if win is not None:
                        win_title = str(self._ax_attr(win, "AXTitle") or "")
            except Exception:
                pass
        return (name, bid, win_title, pid)

    def collect_elements(
        self,
        logical_size: tuple[int, int],
        target_app: str | None = None,
        max_elements: int = 85,
        timeout_s: float = 0.45,
    ) -> tuple[list[DesktopElement], list[str]]:
        if not self._has_ax():
            return [], []
        AS = self._m["AS"]
        if not AS.AXIsProcessTrusted():
            return [], []

        lw, lh = logical_size
        app_name, _, pid = self._find_app_pid(target_app)
        if pid <= 0:
            return [], []

        app_el = AS.AXUIElementCreateApplication(pid)
        roots: list[tuple[Any, str, bool]] = []
        dialogs: list[str] = []

        focused_win = self._ax_attr(app_el, "AXFocusedWindow") or self._ax_attr(app_el, "AXMainWindow")
        if focused_win is not None:
            wtitle = str(self._ax_attr(focused_win, "AXTitle") or "")
            wsub = str(self._ax_attr(focused_win, "AXSubrole") or "")
            is_dlg = wsub in ("AXDialog", "AXSystemDialog", "AXSheet")
            if is_dlg:
                dialogs.append(f"{app_name}: {wtitle or wsub}")
            roots.append((focused_win, wtitle, is_dlg))
            # Check attached sheets on focused window
            sheets = self._ax_attr(focused_win, "AXSheets") or []
            for sh in sheets:
                stitle = str(self._ax_attr(sh, "AXTitle") or "Sheet")
                dialogs.append(f"{app_name} Sheet: {stitle}")
                roots.insert(0, (sh, stitle, True))
        else:
            wins = self._ax_attr(app_el, "AXWindows") or []
            for w in wins[:2]:
                wtitle = str(self._ax_attr(w, "AXTitle") or "")
                roots.append((w, wtitle, False))

        # Include app menu bar items at low priority (top bar)
        mbar = self._ax_attr(app_el, "AXMenuBar")
        if mbar is not None:
            roots.append((mbar, "MenuBar", False))

        elements: list[DesktopElement] = []
        seen_centers: list[tuple[int, int, str]] = []
        static_readouts = 0
        max_static_readouts = 16
        t_deadline = time.perf_counter() + timeout_s
        nodes_visited = 0
        max_nodes = 1400

        queue: list[tuple[Any, int, str, bool]] = [(r, 0, wt, idlg) for r, wt, idlg in roots]

        while queue and len(elements) < max_elements and nodes_visited < max_nodes:
            if time.perf_counter() > t_deadline:
                break
            node, depth, wtitle, in_dlg = queue.pop(0)
            nodes_visited += 1
            if depth > 11:
                continue

            role = str(self._ax_attr(node, "AXRole") or "")
            subrole = str(self._ax_attr(node, "AXSubrole") or "")
            if subrole in ("AXDialog", "AXSheet", "AXPopover"):
                in_dlg = True

            # Queue children first (BFS keeps shallow important buttons/inputs before deep table cells)
            children = self._ax_attr(node, "AXVisibleChildren")
            if not children:
                children = self._ax_attr(node, "AXChildren")
            if children:
                cap_c = 60 if depth < 5 else 25
                for ch in list(children)[:cap_c]:
                    queue.append((ch, depth + 1, wtitle, in_dlg))

            actions = self._ax_actions(node)
            is_interactive = (
                role in INTERACTIVE_AX_ROLES
                or ("AXPress" in actions and role in ("AXStaticText", "AXGroup", "AXImage", "AXRow", "AXCell"))
            )
            is_static_readout = False
            if not is_interactive and role == "AXStaticText" and static_readouts < max_static_readouts:
                raw_st = self._ax_attr(node, "AXValue")
                if raw_st is not None and not isinstance(raw_st, (list, dict)):
                    st_clean = _strip_bidi(str(raw_st))
                    # Capture Calculator LCD display readouts & SwiftUI sidebar/status static text (macOS 15+/25+)
                    if st_clean and len(st_clean) <= 120:
                        if app_name == "Calculator" or (2 <= len(st_clean) <= 60 and depth <= 10):
                            is_static_readout = True
            if not is_interactive and not is_static_readout:
                continue

            rect = self._ax_rect(node)
            if rect is None:
                continue
            x, y, w, h = rect
            # Must overlap visible logical screen
            if x + w <= 0 or y + h <= 0 or x >= lw or y >= lh:
                continue
            if w > lw * 0.96 and h > lh * 0.85:
                continue  # skip full-window container

            cx = max(1, min(lw - 2, x + w // 2))
            cy = max(1, min(lh - 2, y + h // 2))

            # Label extraction
            label = _strip_bidi(
                str(self._ax_attr(node, "AXTitle") or "")
                or str(self._ax_attr(node, "AXDescription") or "")
                or str(self._ax_attr(node, "AXPlaceholderValue") or "")
                or str(self._ax_attr(node, "AXHelp") or "")
            )
            raw_val = self._ax_attr(node, "AXValue")
            val_str = ""
            if role == "AXSecureTextField":
                val_str = "***" if raw_val else ""
            elif raw_val is not None and not isinstance(raw_val, (list, dict)):
                s = _strip_bidi(str(raw_val))
                if len(s) <= 120:
                    val_str = s
                if not label and role in ("AXStaticText", "AXLink", "AXMenuItem") and s:
                    if app_name == "Calculator" and role == "AXStaticText":
                        label = "Display"
                    else:
                        label = s[:80]

            # Deduplicate nearly identical center + role
            dup = False
            for ox, oy, orole in seen_centers:
                if abs(ox - cx) <= 6 and abs(oy - cy) <= 6 and orole == role:
                    dup = True
                    break
            if dup:
                continue
            seen_centers.append((cx, cy, role))
            if is_static_readout:
                static_readouts += 1

            enabled_raw = self._ax_attr(node, "AXEnabled")
            enabled = True if enabled_raw is None else bool(enabled_raw)
            focused = bool(self._ax_attr(node, "AXFocused") or False)

            elements.append(
                DesktopElement(
                    id=len(elements) + 1,
                    role=role,
                    subrole=subrole,
                    label=label[:100],
                    value=val_str[:80],
                    bbox=(x, y, w, h),
                    center=(cx, cy),
                    enabled=enabled,
                    focused=focused,
                    actions=actions[:8],
                    app_name=app_name,
                    window_title=wtitle[:80],
                    in_dialog=in_dlg,
                    ax_ref=node,
                )
            )

        # Sort top-to-bottom, left-to-right (dialogs first, window controls before MenuBar!) and renumber 1..N
        elements.sort(key=lambda e: (not e.in_dialog, e.role == "AXMenuBarItem", e.bbox[1] // 24, e.bbox[0]))
        # On macOS 15+/25+ Calculator, two StaticText nodes appear in the LCD: top=Expression, bottom=Display (result).
        if app_name == "Calculator":
            calc_displays = [e for e in elements if e.role == "AXStaticText" and e.label == "Display"]
            if len(calc_displays) >= 2:
                calc_displays.sort(key=lambda e: e.bbox[1])
                for expr_el in calc_displays[:-1]:
                    expr_el.label = "Expression"
        for idx, el in enumerate(elements, start=1):
            el.id = idx
        return elements, dialogs

    def _enable_web_ax(self, app_el: Any) -> None:
        AS = self._m["AS"]
        for attr in ("AXEnhancedUserInterface", "AXManualAccessibility"):
            try:
                AS.AXUIElementSetAttributeValue(app_el, attr, True)
            except Exception:
                pass

    def _find_web_area(self, root: Any, max_depth: int = 16) -> Any:
        q: list[tuple[Any, int]] = [(root, 0)]
        vis = 0
        while q and vis < 300:
            node, d = q.pop(0)
            vis += 1
            if str(self._ax_attr(node, "AXRole") or "") == "AXWebArea":
                return node
            if d < max_depth:
                ch = self._ax_attr(node, "AXChildren")
                if ch:
                    for c in list(ch)[:40]:
                        q.append((c, d + 1))
        return None

    def get_web_area_url(self, target_app: str | None = None) -> str:
        if not self._has_ax():
            return ""
        AS = self._m["AS"]
        if not AS.AXIsProcessTrusted():
            return ""
        _, _, pid = self._find_app_pid(target_app)
        if pid <= 0:
            return ""
        app_el = AS.AXUIElementCreateApplication(pid)
        self._enable_web_ax(app_el)
        win = self._ax_attr(app_el, "AXFocusedWindow") or self._ax_attr(app_el, "AXMainWindow")
        if win is None:
            wins = self._ax_attr(app_el, "AXWindows") or []
            win = wins[0] if wins else None
        if win is None:
            return ""
        wa = self._find_web_area(win)
        return str(self._ax_attr(wa, "AXURL") or "") if wa is not None else ""

    def get_window_center(self, target_app: str | None = None) -> tuple[int, int]:
        lw, lh = self.get_logical_screen_size()
        if not self._has_ax():
            return (lw // 2, lh // 2)
        AS = self._m["AS"]
        if not AS.AXIsProcessTrusted():
            return (lw // 2, lh // 2)
        _, _, pid = self._find_app_pid(target_app)
        if pid <= 0:
            return (lw // 2, lh // 2)
        app_el = AS.AXUIElementCreateApplication(pid)
        win = self._ax_attr(app_el, "AXFocusedWindow") or self._ax_attr(app_el, "AXMainWindow")
        if win is None:
            wins = self._ax_attr(app_el, "AXWindows") or []
            win = wins[0] if wins else None
        if win is not None:
            rect = self._ax_rect(win)
            if rect is not None:
                x, y, w, h = rect
                return (max(10, min(lw - 10, x + w // 2)), max(10, min(lh - 10, y + h // 2)))
        return (lw // 2, lh // 2)

    def ax_press_web_element(
        self,
        target_app: str | None,
        label_exact: str,
        roles: tuple[str, ...] = ("AXLink", "AXButton"),
        timeout_s: float = 0.8,
    ) -> bool:
        """Read-only navigation helper: presses a matching AXLink/AXButton (e.g. 'Profile' or 'Show more') inside an app's AXWebArea."""
        if not self._has_ax():
            return False
        AS = self._m["AS"]
        if not AS.AXIsProcessTrusted():
            return False
        _, _, pid = self._find_app_pid(target_app)
        if pid <= 0:
            return False
        app_el = AS.AXUIElementCreateApplication(pid)
        self._enable_web_ax(app_el)
        win = self._ax_attr(app_el, "AXFocusedWindow") or self._ax_attr(app_el, "AXMainWindow")
        if win is None:
            wins = self._ax_attr(app_el, "AXWindows") or []
            win = wins[0] if wins else None
        if win is None:
            return False
        root = self._find_web_area(win) or win
        want = label_exact.strip().lower()
        deadline = time.perf_counter() + timeout_s
        stack: list[tuple[Any, int]] = [(root, 0)]
        visited = 0
        while stack and visited < 2200 and time.perf_counter() < deadline:
            node, d = stack.pop()
            visited += 1
            role = str(self._ax_attr(node, "AXRole") or "")
            if role in roles:
                for attr in ("AXTitle", "AXDescription", "AXValue"):
                    val = _strip_bidi(str(self._ax_attr(node, attr) or "")).strip().lower()
                    if val == want:
                        err = AS.AXUIElementPerformAction(node, "AXPress")
                        if err == 0:
                            return True
                        rect = self._ax_rect(node)
                        if rect is not None:
                            x, y, w, h = rect
                            self.mouse_click(x + w // 2, y + h // 2)
                            return True
                        return False
            if d < 35:
                ch = self._ax_attr(node, "AXChildren")
                if ch:
                    for c in reversed(list(ch)[:60]):
                        stack.append((c, d + 1))
        return False

    def harvest_reading_blocks(
        self,
        target_app: str | None = None,
        max_blocks: int = 40,
        timeout_s: float = 0.85,
    ) -> list[str]:
        """v1.2 AX Content Harvester: extracts cohesive post/article blocks (Chrome / X.app / Safari / Notes)
        directly from macOS Accessibility Tree for server-side O(1) EpisodicReadingNotebook deduplication."""
        if not self._has_ax():
            return []
        AS = self._m["AS"]
        if not AS.AXIsProcessTrusted():
            return []
        _, _, pid = self._find_app_pid(target_app)
        if pid <= 0:
            return []
        app_el = AS.AXUIElementCreateApplication(pid)
        self._enable_web_ax(app_el)
        win = self._ax_attr(app_el, "AXFocusedWindow") or self._ax_attr(app_el, "AXMainWindow")
        if win is None:
            wins = self._ax_attr(app_el, "AXWindows") or []
            win = wins[0] if wins else None
        if win is None:
            return []

        deadline = time.perf_counter() + timeout_s
        blocks: list[str] = []
        seen: set[str] = set()

        # Fast-path for Chromium/Safari web apps (X.com, Reddit, Substack, Docs):
        # Scope to AXLandmarkMain (excludes right-sidebar 'Who to follow' / 'Trending' / 'Today's News'!)
        # and aggregate each AXDocumentArticle (<article>) into ONE complete cohesive post block!
        web_area = self._find_web_area(win)
        if web_area is not None:
            def _find_landmark_main(root_node: Any) -> Any:
                q_m: list[tuple[Any, int]] = [(root_node, 0)]
                vis_m = 0
                while q_m and vis_m < 800 and time.perf_counter() < deadline:
                    nm, dm = q_m.pop(0)
                    vis_m += 1
                    subm = str(self._ax_attr(nm, "AXSubrole") or "")
                    if subm == "AXLandmarkMain":
                        return nm
                    if dm < 20:
                        chm = self._ax_attr(nm, "AXChildren")
                        if chm:
                            for cm in list(chm)[:40]:
                                q_m.append((cm, dm + 1))
                return None

            search_root = _find_landmark_main(web_area) or web_area
            win_rect = self._ax_rect(win)
            sidebar_x_cutoff = (win_rect[0] + int(win_rect[2] * 0.68)) if win_rect else 99999

            def _collect_article_text(art_node: Any) -> tuple[str, bool]:
                parts: list[str] = []
                has_post_actions = False
                st: list[tuple[Any, int]] = [(art_node, 0)]
                sub_vis = 0
                while st and sub_vis < 450 and time.perf_counter() < deadline:
                    n2, d2 = st.pop()
                    sub_vis += 1
                    r2 = str(self._ax_attr(n2, "AXRole") or "")
                    if r2 == "AXStaticText":
                        v = _strip_bidi(str(self._ax_attr(n2, "AXValue") or "")).strip()
                        if v:
                            parts.append(v)
                    elif r2 == "AXButton":
                        desc = _strip_bidi(
                            str(self._ax_attr(n2, "AXDescription") or self._ax_attr(n2, "AXTitle") or "")
                        ).strip()
                        low_d = desc.lower()
                        if desc and any(
                            k in low_d for k in ("like", "repost", "reply", "replies", "view", "bookmark")
                        ):
                            has_post_actions = True
                            parts.append(f"[{desc}]")
                    elif r2 == "AXLink":
                        desc = _strip_bidi(str(self._ax_attr(n2, "AXDescription") or "")).strip()
                        if desc and ("views" in desc.lower() or "analytics" in desc.lower()):
                            has_post_actions = True
                            parts.append(f"[{desc}]")
                    if d2 < 32:
                        ch2 = self._ax_attr(n2, "AXChildren")
                        if ch2:
                            for c2 in reversed(list(ch2)[:80]):
                                st.append((c2, d2 + 1))
                return " ".join(parts).strip(), has_post_actions

            stack: list[tuple[Any, int]] = [(search_root, 0)]
            visited = 0
            while stack and visited < 3500 and len(blocks) < max_blocks and time.perf_counter() < deadline:
                node, d = stack.pop()
                visited += 1
                role = str(self._ax_attr(node, "AXRole") or "")
                sub = str(self._ax_attr(node, "AXSubrole") or "")
                if sub in ("AXLandmarkComplementary", "AXLandmarkNavigation"):
                    continue
                if sub in ("AXDocumentArticle", "AXArticle") or role == "AXArticle":
                    nrect = self._ax_rect(node)
                    if nrect is not None and nrect[0] >= sidebar_x_cutoff:
                        continue
                    txt, has_post_actions = _collect_article_text(node)
                    # Skip inline 'Who to follow' / ad cards that lack post actions
                    if len(txt) >= 24 and txt not in seen:
                        if has_post_actions or (
                            "Follow @" not in txt and "Subscribe" not in txt[:60] and "Promoted" not in txt[:40]
                        ):
                            seen.add(txt)
                            blocks.append(txt[:1600])
                    continue
                if d < 45:
                    ch = self._ax_attr(node, "AXChildren")
                    if ch:
                        for c in reversed(list(ch)[:80]):
                            stack.append((c, d + 1))
            if blocks:
                return blocks

        # Fallback for native macOS apps (Notes, Pages, Mail, non-article web pages)
        queue: list[tuple[Any, int]] = [(web_area or win, 0)]
        visited = 0
        while queue and visited < 1800 and len(blocks) < max_blocks and time.perf_counter() < deadline:
            node, depth = queue.pop(0)
            visited += 1
            role = str(self._ax_attr(node, "AXRole") or "")
            subrole = str(self._ax_attr(node, "AXSubrole") or "")
            if role in ("AXMenuBar", "AXToolbar", "AXTabGroup"):
                continue
            if role == "AXGroup" and subrole in ("AXLandmarkMain", "AXDocumentArticle", "AXArticle", "") and depth >= 3:
                desc = _strip_bidi(str(self._ax_attr(node, "AXDescription") or self._ax_attr(node, "AXTitle") or ""))
                if len(desc) >= 28 and desc not in seen:
                    seen.add(desc)
                    blocks.append(desc[:1400])
            if role in ("AXStaticText", "AXTextArea"):
                raw = self._ax_attr(node, "AXValue") or self._ax_attr(node, "AXTitle") or self._ax_attr(node, "AXDescription")
                if raw is not None and not isinstance(raw, (list, dict)):
                    txt = _strip_bidi(str(raw)).strip()
                    if len(txt) >= 24 and txt not in seen:
                        seen.add(txt)
                        blocks.append(txt[:1400])
            if depth < 24:
                ch = self._ax_attr(node, "AXChildren")
                if ch:
                    for c in list(ch)[:60]:
                        queue.append((c, depth + 1))
        return blocks

    def ax_press(self, el: DesktopElement) -> tuple[bool, str]:
        if el.ax_ref is None or not self._has_ax():
            return False, "no_ax_ref"
        AS = self._m["AS"]
        for action in ("AXPress", "AXConfirm", "AXShowMenu"):
            if action in el.actions:
                err = AS.AXUIElementPerformAction(el.ax_ref, action)
                if err == 0:
                    return True, f"ax:{action}"
        return False, "ax_press_failed"

    def ax_set_value(self, el: DesktopElement, text: str) -> tuple[bool, str]:
        if el.ax_ref is None or not self._has_ax():
            return False, "no_ax_ref"
        AS = self._m["AS"]
        try:
            AS.AXUIElementSetAttributeValue(el.ax_ref, "AXFocused", True)
            err = AS.AXUIElementSetAttributeValue(el.ax_ref, "AXValue", str(text))
            if err == 0:
                return True, "ax:AXSetValue"
            return False, f"ax_set_err_{err}"
        except Exception as e:
            return False, str(e)

    def mouse_click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None:
        if not self._has_quartz():
            raise RuntimeError("Quartz framework not available for mouse_click")
        Quartz = self._m["Quartz"]
        pt = (float(x), float(y))
        if button == "right":
            down_t = Quartz.kCGEventRightMouseDown
            up_t = Quartz.kCGEventRightMouseUp
            btn_const = Quartz.kCGMouseButtonRight
        else:
            down_t = Quartz.kCGEventLeftMouseDown
            up_t = Quartz.kCGEventLeftMouseUp
            btn_const = Quartz.kCGMouseButtonLeft

        from .barge_in import tag_synthetic_cgevent

        mv = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, pt, btn_const))
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, mv)
        time.sleep(0.015)
        for c in range(1, max(1, clicks) + 1):
            ev_down = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, down_t, pt, btn_const))
            ev_up = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, up_t, pt, btn_const))
            Quartz.CGEventSetIntegerValueField(ev_down, Quartz.kCGMouseEventClickState, c)
            Quartz.CGEventSetIntegerValueField(ev_up, Quartz.kCGMouseEventClickState, c)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
            time.sleep(0.015)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
            time.sleep(0.02)

    def mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if not self._has_quartz():
            raise RuntimeError("Quartz framework not available for mouse_drag")
        Quartz = self._m["Quartz"]
        from .barge_in import tag_synthetic_cgevent

        steps = max(6, min(30, duration_ms // 20))
        btn = Quartz.kCGMouseButtonLeft
        Quartz.CGEventPost(
            Quartz.kCGHIDEventTap,
            tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (float(x1), float(y1)), btn)),
        )
        time.sleep(0.02)
        Quartz.CGEventPost(
            Quartz.kCGHIDEventTap,
            tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDown, (float(x1), float(y1)), btn)),
        )
        for i in range(1, steps + 1):
            t = i / steps
            px = x1 + (x2 - x1) * t
            py = y1 + (y2 - y1) * t
            Quartz.CGEventPost(
                Quartz.kCGHIDEventTap,
                tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDragged, (float(px), float(py)), btn)),
            )
            time.sleep(max(0.008, (duration_ms / 1000.0) / steps))
        Quartz.CGEventPost(
            Quartz.kCGHIDEventTap,
            tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseUp, (float(x2), float(y2)), btn)),
        )

    def mouse_scroll(self, direction: str, amount: int = 5, x: int | None = None, y: int | None = None) -> None:
        if not self._has_quartz():
            raise RuntimeError("Quartz framework not available for mouse_scroll")
        Quartz = self._m["Quartz"]
        from .barge_in import tag_synthetic_cgevent

        if x is not None and y is not None:
            mv = tag_synthetic_cgevent(
                Quartz,
                Quartz.CGEventCreateMouseEvent(
                    None, Quartz.kCGEventMouseMoved, (float(x), float(y)), Quartz.kCGMouseButtonLeft
                ),
            )
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, mv)
            time.sleep(0.015)
        dy, dx = 0, 0
        amt = max(1, min(40, int(amount)))
        if direction == "down":
            dy = -amt
        elif direction == "up":
            dy = amt
        elif direction == "right":
            dx = -amt
        elif direction == "left":
            dx = amt
        ev = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, dy, dx))
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

    def type_unicode(self, text: str) -> None:
        if not self._has_quartz():
            raise RuntimeError("Quartz framework not available for type_unicode")
        if not text:
            return
        Quartz = self._m["Quartz"]
        from .barge_in import tag_synthetic_cgevent

        # 1) Pure numeric / math strings (e.g. Calculator "1024*7058="): use real macOS virtual
        #    keycodes (macOS 25+ SwiftUI Calculator ignores keycode=0 / paste for keypad input).
        _KEYCODE_CHARS = set("0123456789+-*/=.()%\n\t")
        if all(ch in _KEYCODE_CHARS for ch in text):
            for ch in text:
                if ch == "\n":
                    self.press_hotkey(["return"])
                elif ch == "\t":
                    self.press_hotkey(["tab"])
                elif ch in SHIFTED_MAC_KEYS:
                    self.press_hotkey(["shift", SHIFTED_MAC_KEYS[ch]])
                elif ch in MAC_KEYCODES:
                    self.press_hotkey([ch])
            return

        # 2) General text (EN + Vietnamese UTF-8 + symbols): clipboard paste with save/restore is
        #    100% immune to macOS Vietnamese Telex/VNI IME corruption and Quartz keycode=0 quirks.
        try:
            prev_clip = subprocess.run(["pbpaste"], capture_output=True, timeout=1.0).stdout
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=1.0)
            self.press_hotkey(["cmd", "v"])
            time.sleep(0.06)
            subprocess.run(["pbcopy"], input=prev_clip, check=False, timeout=1.0)
            return
        except Exception:
            pass

        # 3) Fallback per-char CGEventKeyboardSetUnicodeString
        for ch in text:
            if ch == "\n":
                self.press_hotkey(["return"])
                continue
            if ch == "\t":
                self.press_hotkey(["tab"])
                continue
            utf16 = ch.encode("utf-16-le")
            u_len = len(utf16) // 2
            ev_down = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateKeyboardEvent(None, 0, True))
            ev_up = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateKeyboardEvent(None, 0, False))
            Quartz.CGEventSetFlags(ev_down, 0)
            Quartz.CGEventSetFlags(ev_up, 0)
            Quartz.CGEventKeyboardSetUnicodeString(ev_down, u_len, ch)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
            time.sleep(0.004)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
            time.sleep(0.008)

    def press_hotkey(self, keys: list[str]) -> None:
        if not self._has_quartz():
            raise RuntimeError("Quartz framework not available for press_hotkey")
        Quartz = self._m["Quartz"]
        flags = 0
        main_key: str | None = None
        for raw in keys:
            k = raw.strip().lower()
            if k in MODIFIER_ALIASES:
                mod = MODIFIER_ALIASES[k]
                if mod == "command":
                    flags |= Quartz.kCGEventFlagMaskCommand
                elif mod == "shift":
                    flags |= Quartz.kCGEventFlagMaskShift
                elif mod == "option":
                    flags |= Quartz.kCGEventFlagMaskAlternate
                elif mod == "control":
                    flags |= Quartz.kCGEventFlagMaskControl
            else:
                main_key = k

        if main_key is None:
            raise ValueError(f"No non-modifier key in hotkey: {keys}")
        if main_key in SHIFTED_MAC_KEYS:
            flags |= Quartz.kCGEventFlagMaskShift
            main_key = SHIFTED_MAC_KEYS[main_key]
        keycode = MAC_KEYCODES.get(main_key)
        if keycode is None:
            # Graceful Unicode fallback for single printable characters with no modifiers
            if flags == 0 and len(main_key) == 1:
                self.type_unicode(main_key)
                return
            raise ValueError(f"Unsupported key in macOS hotkey: {main_key!r}")

        from .barge_in import tag_synthetic_cgevent

        ev_down = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateKeyboardEvent(None, keycode, True))
        ev_up = tag_synthetic_cgevent(Quartz, Quartz.CGEventCreateKeyboardEvent(None, keycode, False))
        Quartz.CGEventSetFlags(ev_down, flags)
        Quartz.CGEventSetFlags(ev_up, 0)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_down)
        time.sleep(0.008)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)
        time.sleep(0.012)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev_up)

    def open_or_focus_app(self, app_name: str) -> str:
        # Try NSWorkspace activation first for already-running apps (using exact-match + GUI priority!)
        if "AppKit" in self._m:
            AppKit = self._m["AppKit"]
            ws = AppKit.NSWorkspace.sharedWorkspace()
            matched_name, _, pid = self._find_app_pid(app_name)
            if pid > 0:
                for app in ws.runningApplications():
                    if int(app.processIdentifier()) == pid:
                        app.unhide()
                        app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
                        # Also un-minimize & raise the app's main window if minimized in the Dock!
                        if self._has_ax():
                            try:
                                AS = self._m["AS"]
                                app_el = AS.AXUIElementCreateApplication(pid)
                                wins = self._ax_attr(app_el, "AXWindows") or []
                                if wins:
                                    w0 = wins[0]
                                    if bool(self._ax_attr(w0, "AXMinimized")):
                                        AS.AXUIElementSetAttributeValue(w0, "AXMinimized", False)
                                    AS.AXUIElementPerformAction(w0, "AXRaise")
                            except Exception:
                                pass
                        time.sleep(0.45)
                        return f"focused:{matched_name}"
        r = subprocess.run(["open", "-a", app_name], capture_output=True, text=True, timeout=8)
        if r.returncode != 0:
            raise RuntimeError(f"Failed to open app '{app_name}': {r.stderr.strip()}")
        time.sleep(0.45)
        return f"launched:{app_name}"


class UnsupportedDesktopBackend(DesktopBackend):
    """Graceful backend for headless Linux servers where macOS GUI isn't present."""

    name = "unsupported"

    def check_permissions(self) -> dict[str, Any]:
        return {
            "platform": platform.system(),
            "pyobjc_ready": False,
            "accessibility": False,
            "screen_recording": False,
            "warnings": [
                f"Native desktop CUA is designed for macOS (current OS: {platform.system()}). "
                "Use the Web Browser tools (navigate/observe/act/run_task) on Linux, or run seawander locally on your MacBook for full macOS Desktop control."
            ],
        }

    def get_logical_screen_size(self) -> tuple[int, int]:
        return (1280, 800)

    def capture_screen(self, app_name: str | None = None) -> tuple[Image.Image, tuple[int, int], float]:
        raise RuntimeError(self.check_permissions()["warnings"][0])

    def list_running_apps(self) -> list[dict[str, Any]]:
        return []

    def get_active_context(self) -> tuple[str, str, str, int]:
        return ("none", "", "", -1)

    def collect_elements(self, logical_size, target_app=None, max_elements=85, timeout_s=0.45):
        return [], []

    def mouse_click(self, x, y, clicks=1, button="left"):
        raise RuntimeError(self.check_permissions()["warnings"][0])

    def mouse_drag(self, x1, y1, x2, y2, duration_ms=300):
        raise RuntimeError(self.check_permissions()["warnings"][0])

    def mouse_scroll(self, direction, amount=5, x=None, y=None):
        raise RuntimeError(self.check_permissions()["warnings"][0])

    def type_unicode(self, text):
        raise RuntimeError(self.check_permissions()["warnings"][0])

    def press_hotkey(self, keys):
        raise RuntimeError(self.check_permissions()["warnings"][0])

    def open_or_focus_app(self, app_name):
        raise RuntimeError(self.check_permissions()["warnings"][0])


def create_default_backend() -> DesktopBackend:
    if platform.system() == "Darwin":
        return MacOSDesktopBackend()
    return UnsupportedDesktopBackend()


# ---------------------------------------------------------------------------
# Set-of-Mark Rendering + Desktop Session Controller
# ---------------------------------------------------------------------------

def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    hx = hx.lstrip("#")
    return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))


def _annotate_desktop_image(
    img: Image.Image,
    elements: list[DesktopElement],
    logical_size: tuple[int, int],
    show_marks: bool = True,
    draw_grid: bool = False,
) -> Image.Image:
    """Draw color-coded Set-of-Mark badges and optional logical-coordinate grid on screenshot."""
    out = img.copy()
    draw = ImageDraw.Draw(out, "RGBA")
    iw, ih = out.size
    lw, lh = logical_size
    sx = iw / float(max(1, lw))
    sy = ih / float(max(1, lh))
    try:
        font = ImageFont.load_default(size=14)
        grid_font = ImageFont.load_default(size=13)
        use_big = True
    except TypeError:
        font = ImageFont.load_default()
        grid_font = font
        use_big = False

    if draw_grid:
        # Bold high-contrast 200px logical coordinate grid (crisp even under detail="low"/"medium"!)
        try:
            big_grid_font = ImageFont.load_default(size=18)
        except TypeError:
            big_grid_font = grid_font
        step_x = 200 if lw >= 1000 else 150
        step_y = 200 if lh >= 700 else 150
        for gx in range(step_x, lw, step_x):
            px = int(round(gx * sx))
            draw.line([(px, 0), (px, ih)], fill=(255, 64, 129, 155), width=2)
            tag = str(gx)
            draw.rectangle([px - 28, 2, px + 28, 26], fill=(255, 40, 120, 235))
            draw.text((px - 22, 4), tag, fill=(255, 255, 255, 255), font=big_grid_font)
            draw.rectangle([px - 28, ih - 26, px + 28, ih - 2], fill=(255, 40, 120, 235))
            draw.text((px - 22, ih - 24), tag, fill=(255, 255, 255, 255), font=big_grid_font)
        for gy in range(step_y, lh, step_y):
            py = int(round(gy * sy))
            draw.line([(0, py), (iw, py)], fill=(255, 64, 129, 155), width=2)
            tag = str(gy)
            draw.rectangle([2, py - 12, 54, py + 12], fill=(255, 40, 120, 235))
            draw.text((6, py - 10), tag, fill=(255, 255, 255, 255), font=big_grid_font)
            draw.rectangle([iw - 54, py - 12, iw - 2, py + 12], fill=(255, 40, 120, 235))
            draw.text((iw - 50, py - 10), tag, fill=(255, 255, 255, 255), font=big_grid_font)

    if not show_marks or not elements:
        return out

    placed_badges: list[tuple[int, int, int, int]] = []

    def _overlaps(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
        return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])

    for el in elements:
        x, y, w, h = el.bbox
        x0 = max(0, int(round(x * sx)))
        y0 = max(0, int(round(y * sy)))
        x1 = min(iw - 1, int(round((x + w) * sx)))
        y1 = min(ih - 1, int(round((y + h) * sy)))
        if x1 <= x0 + 2 or y1 <= y0 + 2:
            continue
        rgb = _hex_to_rgb(ROLE_COLORS.get(el.role, "#00c853"))
        draw.rectangle([x0, y0, x1, y1], outline=(*rgb, 235), width=2)

        badge_txt = str(el.id)
        bw = max(22, 9 * len(badge_txt) + 10) if use_big else max(16, 7 * len(badge_txt) + 8)
        bh = 20 if use_big else 15
        candidates = [
            (x0, max(0, y0 - bh), x0 + bw, max(bh, y0)),
            (x0, y0, x0 + bw, y0 + bh),
            (max(0, x1 - bw), y0, x1, y0 + bh),
            (x0, min(ih - bh, y1), x0 + bw, min(ih, y1 + bh)),
        ]
        chosen = candidates[0]
        for cand in candidates:
            if not any(_overlaps(cand, p) for p in placed_badges):
                chosen = cand
                break
        placed_badges.append(chosen)
        draw.rectangle(list(chosen), fill=(*rgb, 242))
        draw.text((chosen[0] + 5, chosen[1] + 2), badge_txt, fill=(255, 255, 255, 255), font=font)

    return out


class SeaWanderDesktopSession:
    """SeaWander native macOS desktop perception & self-healing controller."""

    def __init__(
        self,
        backend: DesktopBackend | None = None,
        artifact_dir: str | None = None,
        max_image_width: int = 1440,
        jpeg_quality: int = 84,
        background_mode: bool = True,
        safe_mode: bool = True,
    ) -> None:
        self.backend = backend or create_default_backend()
        self.artifact_dir = Path(artifact_dir) if artifact_dir else None
        if self.artifact_dir:
            self.artifact_dir.mkdir(parents=True, exist_ok=True)
        self.max_image_width = max_image_width
        self.jpeg_quality = jpeg_quality
        self.background_mode = background_mode
        self.safe_mode = safe_mode

        self._step_num: int = 0
        self._last_obs: DesktopObservation | None = None
        self._last_gray: np.ndarray | None = None

    def check_permissions(self) -> dict[str, Any]:
        return self.backend.check_permissions()

    def list_apps(self) -> list[dict[str, Any]]:
        return self.backend.list_running_apps()

    def observe(
        self,
        show_marks: bool = True,
        target_app: str | None = None,
        force_grid: bool = False,
        act_ms: float = 0.0,
    ) -> DesktopObservation:
        clocks = DesktopClocks(act_ms=act_ms)
        t0 = time.perf_counter()
        raw_img, logical_size, retina_scale = self.backend.capture_screen(app_name=target_app)
        clocks.capture_ms = (time.perf_counter() - t0) * 1000.0

        # Downsample cleanly for fast VLM encoding while keeping exact logical coordinate mapping
        img = raw_img
        if img.width > self.max_image_width:
            nh = max(1, int(round(img.height * (self.max_image_width / float(img.width)))))
            img = img.resize((self.max_image_width, nh), Image.Resampling.LANCZOS)

        t_ax = time.perf_counter()
        app_name, bundle_id, win_title, _ = self.backend.get_active_context()
        if target_app:
            app_name = target_app
        elements, dialogs = self.backend.collect_elements(logical_size, target_app=target_app)
        running_apps = [a["name"] for a in self.backend.list_running_apps()]
        clocks.ax_ms = (time.perf_counter() - t_ax) * 1000.0

        # Auto-enable pink logical coordinate grid when AX tree is sparse (Electron/Canvas/Games)
        use_grid = force_grid or (len(elements) < 5)

        t_draw = time.perf_counter()
        annotated = _annotate_desktop_image(
            img,
            elements,
            logical_size=logical_size,
            show_marks=show_marks,
            draw_grid=use_grid,
        )
        buf = io.BytesIO()
        annotated.save(buf, format="JPEG", quality=self.jpeg_quality)
        shot_bytes = buf.getvalue()
        shot_b64 = base64.b64encode(shot_bytes).decode("ascii")
        img_hash = hashlib.sha256(shot_bytes).hexdigest()[:16]
        clocks.draw_ms = (time.perf_counter() - t_draw) * 1000.0

        # Save artifact if enabled
        self._step_num += 1
        shot_path: str | None = None
        if self.artifact_dir:
            p = self.artifact_dir / f"desktop_step_{self._step_num:02d}.jpg"
            p.write_bytes(shot_bytes)
            shot_path = str(p)

        # Compute pixel + AX delta
        t_diff = time.perf_counter()
        gray = np.asarray(img.convert("L").resize((320, 200), Image.Resampling.BILINEAR), dtype=np.int16)
        ax_sig = "|".join(f"{e.role}:{e.label}:{e.value}:{e.center}" for e in elements)
        ax_hash = hashlib.sha256(ax_sig.encode("utf-8")).hexdigest()[:16]

        diff: dict[str, Any] = {}
        if self._last_obs is not None and self._last_gray is not None:
            px_diff = float(np.mean(np.abs(gray - self._last_gray) > 12) * 100.0)
            prev_labels = {e.label for e in self._last_obs.elements if e.label}
            curr_labels = {e.label for e in elements if e.label}
            app_changed = app_name != self._last_obs.active_app
            win_changed = win_title != self._last_obs.active_window
            added = sorted(curr_labels - prev_labels)
            removed = sorted(prev_labels - curr_labels)
            no_effect = (
                not app_changed
                and not win_changed
                and px_diff < 0.25
                and ax_hash == self._last_obs.ax_hash
            )
            diff = {
                "app_changed": app_changed,
                "window_changed": win_changed,
                "pixel_diff_pct": round(px_diff, 2),
                "added_labels": added[:8],
                "removed_labels": removed[:6],
                "no_effect": no_effect,
            }
        clocks.diff_ms = (time.perf_counter() - t_diff) * 1000.0

        perm = self.backend.check_permissions()
        perm_warn = " | ".join(perm.get("warnings") or []) or None

        obs = DesktopObservation(
            platform_name=self.backend.name,
            active_app=app_name,
            active_bundle_id=bundle_id,
            active_window=win_title,
            screen_logical=logical_size,
            image_size=img.size,
            retina_scale=retina_scale,
            elements=elements,
            running_apps=running_apps,
            dialogs=dialogs,
            screenshot_b64=shot_b64,
            screenshot_mime="image/jpeg",
            screenshot_path=shot_path,
            image_hash=img_hash,
            ax_hash=ax_hash,
            grid_overlay=use_grid,
            permissions_warning=perm_warn,
            diff=diff,
            clocks=clocks,
        )
        self._last_obs = obs
        self._last_gray = gray
        return obs

    def _find_element(self, eid: int) -> DesktopElement | None:
        if self._last_obs is None:
            return None
        for el in self._last_obs.elements:
            if el.id == eid:
                return el
        return None

    def _check_safety(self, label: str, allow_destructive: bool) -> str | None:
        if not self.safe_mode or allow_destructive:
            return None
        m = DESTRUCTIVE_LABEL_RE.search(label or "")
        if m:
            return (
                f"BLOCKED BY SAFETY GATE: target '{label}' matched destructive pattern '{m.group(0)}'. "
                "Ask the user for confirmation or pass allow_destructive=true to proceed."
            )
        return None

    def act_batch(
        self,
        actions: list[dict[str, Any]],
        allow_destructive: bool = False,
        target_app: str | None = None,
    ) -> tuple[list[dict[str, Any]], DesktopObservation]:
        if self._last_obs is None:
            self.observe(target_app=target_app)

        t0 = time.perf_counter()
        results: list[dict[str, Any]] = []

        for act in actions[:8]:
            atype = str(act.get("type") or "").strip().lower()
            try:
                if atype == "click":
                    eid = int(act["id"])
                    el = self._find_element(eid)
                    if el is None:
                        results.append({"type": "click", "id": eid, "ok": False, "error": f"element [{eid}] not found"})
                        continue
                    guard = self._check_safety(el.label, allow_destructive)
                    if guard:
                        results.append({"type": "click", "id": eid, "ok": False, "blocked_by_safety_gate": True, "error": guard})
                        break
                    clicks = int(act.get("clicks") or 1)
                    button = str(act.get("button") or "left").lower()
                    mode = str(act.get("mode") or "auto").lower()
                    method = ""
                    if mode in ("auto", "ax") and self.background_mode and clicks == 1 and button == "left":
                        ok, method = self.backend.ax_press(el)
                        if ok:
                            results.append({"type": "click", "id": eid, "ok": True, "method": method, "label": el.label})
                            time.sleep(0.18)
                            continue
                        if mode == "ax":
                            results.append({"type": "click", "id": eid, "ok": False, "error": method})
                            continue
                    # Self-healing fallback to Quartz CGEvent mouse click at logical center
                    cx, cy = el.center
                    self.backend.mouse_click(cx, cy, clicks=clicks, button=button)
                    results.append({"type": "click", "id": eid, "ok": True, "method": f"mouse:{button}x{clicks}", "xy": [cx, cy], "label": el.label})
                    time.sleep(0.18)

                elif atype == "click_xy":
                    x = int(round(float(act["x"])))
                    y = int(round(float(act["y"])))
                    clicks = int(act.get("clicks") or 1)
                    button = str(act.get("button") or "left").lower()
                    self.backend.mouse_click(x, y, clicks=clicks, button=button)
                    results.append({"type": "click_xy", "ok": True, "xy": [x, y], "clicks": clicks, "button": button})
                    time.sleep(0.18)

                elif atype == "fill":
                    eid = int(act["id"])
                    text = str(act.get("text") or "")
                    press_enter = bool(act.get("press_enter", False))
                    clear_first = bool(act.get("clear_first", True))
                    el = self._find_element(eid)
                    if el is None:
                        results.append({"type": "fill", "id": eid, "ok": False, "error": f"element [{eid}] not found"})
                        continue
                    used_ax = False
                    if self.background_mode and clear_first and not press_enter:
                        ok, method = self.backend.ax_set_value(el, text)
                        if ok:
                            used_ax = True
                            results.append({"type": "fill", "id": eid, "ok": True, "method": method})
                    if not used_ax:
                        cx, cy = el.center
                        self.backend.mouse_click(cx, cy, clicks=1, button="left")
                        time.sleep(0.08)
                        if clear_first:
                            self.backend.press_hotkey(["cmd", "a"])
                            time.sleep(0.04)
                            self.backend.press_hotkey(["backspace"])
                            time.sleep(0.04)
                        if text:
                            self.backend.type_unicode(text)
                        if press_enter:
                            time.sleep(0.05)
                            self.backend.press_hotkey(["return"])
                        results.append({"type": "fill", "id": eid, "ok": True, "method": "mouse+unicode", "press_enter": press_enter})
                    time.sleep(0.16)

                elif atype == "type":
                    text = str(act.get("text") or "")
                    press_enter = bool(act.get("press_enter", False))
                    if text:
                        self.backend.type_unicode(text)
                    if press_enter:
                        time.sleep(0.05)
                        self.backend.press_hotkey(["return"])
                    results.append({"type": "type", "ok": True, "chars": len(text), "press_enter": press_enter})
                    time.sleep(0.12)

                elif atype == "hotkey":
                    keys = act.get("keys") or []
                    if isinstance(keys, str):
                        keys = [k.strip() for k in re.split(r"[+\s]+", keys) if k.strip()]
                    self.backend.press_hotkey([str(k) for k in keys])
                    results.append({"type": "hotkey", "ok": True, "keys": keys})
                    time.sleep(0.22)

                elif atype == "scroll":
                    direction = str(act.get("direction") or "down").lower()
                    amount = int(act.get("amount") or 5)
                    x = int(round(float(act["x"]))) if act.get("x") is not None else None
                    y = int(round(float(act["y"]))) if act.get("y") is not None else None
                    self.backend.mouse_scroll(direction, amount=amount, x=x, y=y)
                    results.append({"type": "scroll", "ok": True, "direction": direction, "amount": amount})
                    time.sleep(0.20)

                elif atype == "drag":
                    x1, y1 = int(round(float(act["x1"]))), int(round(float(act["y1"])))
                    x2, y2 = int(round(float(act["x2"]))), int(round(float(act["y2"])))
                    dur = int(act.get("duration_ms") or 300)
                    self.backend.mouse_drag(x1, y1, x2, y2, duration_ms=dur)
                    results.append({"type": "drag", "ok": True, "from": [x1, y1], "to": [x2, y2]})
                    time.sleep(0.22)

                elif atype in ("open_app", "focus_app"):
                    app = str(act.get("app") or act.get("name") or "")
                    if not app:
                        results.append({"type": atype, "ok": False, "error": "missing app name"})
                        continue
                    info = self.backend.open_or_focus_app(app)
                    results.append({"type": atype, "ok": True, "app": app, "result": info})

                elif atype == "wait":
                    ms = max(50, min(5000, int(act.get("ms") or 500)))
                    time.sleep(ms / 1000.0)
                    results.append({"type": "wait", "ok": True, "ms": ms})

                else:
                    results.append({"type": atype, "ok": False, "error": f"unknown desktop action: {atype}"})
            except Exception as e:
                results.append({"type": atype, "ok": False, "error": str(e)})

        act_ms = (time.perf_counter() - t0) * 1000.0
        obs = self.observe(target_app=target_app, act_ms=act_ms)
        return results, obs
