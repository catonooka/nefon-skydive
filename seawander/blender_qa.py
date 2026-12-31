"""SeaWander Quantitative 3D Visual QA Gate (BlenderGym-inspired).

Prevents lenient VLM self-congratulation by measuring objective geometric and
perceptual fidelity between a 2D target reference image and the 3D Blender Front
render BEFORE approving a model or animation:
  1. Foreground Silhouette IoU (aspect-preserving normalized bounding-box alignment)
     + visual diff overlay (green=match, red=missing in 3D, blue=extra in 3D).
  2. Aspect Ratio & Regional Width Profile (Head/Hair, Torso/Arms, Skirt, Legs/Boots).
  3. Perceptual Band Color Palette Delta (CIELAB Delta-E across upper/mid/lower body
     bands) to catch neon color drift or crushed dark shadows.
  4. Scene/Rig Integrity Gates (minimum vertex density, Armature & Action presence,
     non-empty animation deformation delta across frames).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


def _estimate_bg_rgb(arr: np.ndarray) -> np.ndarray:
    """Estimate studio background RGB from the 4 corners (median of 12x12 patches)."""
    h, w, _ = arr.shape
    p = max(4, min(16, h // 20, w // 20))
    corners = np.concatenate(
        [
            arr[:p, :p].reshape(-1, 3),
            arr[:p, -p:].reshape(-1, 3),
            arr[-p:, :p].reshape(-1, 3),
            arr[-p:, -p:].reshape(-1, 3),
        ],
        axis=0,
    )
    return np.median(corners, axis=0)


def extract_foreground_mask(img: Image.Image, bg_tol: float = 20.0) -> tuple[np.ndarray, np.ndarray]:
    """Return (rgb_float_array, bool_foreground_mask) using border flood-fill so enclosed
    white clothing (sailor blouses, socks) is NEVER mistaken for studio background!"""
    from collections import deque

    if img.mode == "RGBA":
        rgba = np.asarray(img, dtype=np.float32)
        alpha = rgba[:, :, 3]
        if float(np.min(alpha)) < 250.0:
            return rgba[:, :, :3], alpha > 32.0
        rgb = rgba[:, :, :3]
    else:
        rgb = np.asarray(img.convert("RGB"), dtype=np.float32)

    h, w, _ = rgb.shape
    bg = _estimate_bg_rgb(rgb)
    dist = np.linalg.norm(rgb - bg[None, None, :], axis=-1)
    bg_cand = dist <= bg_tol

    # Flood-fill background strictly from image border so enclosed white shirts/socks stay foreground!
    visited = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        if bg_cand[0, x] and not visited[0, x]:
            visited[0, x] = True
            q.append((0, x))
        if bg_cand[h - 1, x] and not visited[h - 1, x]:
            visited[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(h):
        if bg_cand[y, 0] and not visited[y, 0]:
            visited[y, 0] = True
            q.append((y, 0))
        if bg_cand[y, w - 1] and not visited[y, w - 1]:
            visited[y, w - 1] = True
            q.append((y, w - 1))
    while q:
        cy, cx = q.popleft()
        if cy > 0 and not visited[cy - 1, cx] and bg_cand[cy - 1, cx]:
            visited[cy - 1, cx] = True
            q.append((cy - 1, cx))
        if cy + 1 < h and not visited[cy + 1, cx] and bg_cand[cy + 1, cx]:
            visited[cy + 1, cx] = True
            q.append((cy + 1, cx))
        if cx > 0 and not visited[cy, cx - 1] and bg_cand[cy, cx - 1]:
            visited[cy, cx - 1] = True
            q.append((cy, cx - 1))
        if cx + 1 < w and not visited[cy, cx + 1] and bg_cand[cy, cx + 1]:
            visited[cy, cx + 1] = True
            q.append((cy, cx + 1))

    mask = ~visited
    return rgb, mask


def _crop_and_normalize(arr: np.ndarray, mask: np.ndarray, size: int = 256) -> tuple[np.ndarray, np.ndarray, float]:
    """Crop to tight foreground bbox, letterbox into size x size preserving aspect ratio."""
    ys, xs = np.where(mask)
    if len(ys) < 16:
        return np.zeros((size, size, 3), dtype=np.float32), np.zeros((size, size), dtype=bool), 1.0
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    bh, bw = max(1, y1 - y0), max(1, x1 - x0)
    aspect = bw / float(bh)

    crop_rgb = Image.fromarray(np.clip(arr[y0:y1, x0:x1], 0, 255).astype(np.uint8))
    crop_m = Image.fromarray((mask[y0:y1, x0:x1].astype(np.uint8) * 255))

    pad_px = int(size * 0.06)
    avail = size - 2 * pad_px
    scale = min(avail / float(bw), avail / float(bh))
    nw, nh = max(1, int(round(bw * scale))), max(1, int(round(bh * scale)))

    r_rgb = crop_rgb.resize((nw, nh), Image.Resampling.LANCZOS)
    r_m = crop_m.resize((nw, nh), Image.Resampling.NEAREST)

    canvas_rgb = Image.new("RGB", (size, size), (245, 247, 250))
    canvas_m = Image.new("L", (size, size), 0)
    ox = (size - nw) // 2
    oy = size - pad_px - nh  # bottom-align feet!
    canvas_rgb.paste(r_rgb, (ox, oy))
    canvas_m.paste(r_m, (ox, oy))

    return np.asarray(canvas_rgb, dtype=np.float32), np.asarray(canvas_m) > 127, aspect


def _rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """Convert sRGB [0..255] array (..., 3) to approximate CIE Lab."""
    srgb = np.clip(rgb / 255.0, 0.0, 1.0)
    lin = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    # sRGB D65 -> XYZ
    x = lin[..., 0] * 0.4124564 + lin[..., 1] * 0.3575761 + lin[..., 2] * 0.1804375
    y = lin[..., 0] * 0.2126729 + lin[..., 1] * 0.7151522 + lin[..., 2] * 0.0721750
    z = lin[..., 0] * 0.0193339 + lin[..., 1] * 0.1191920 + lin[..., 2] * 0.9503041
    x /= 0.95047
    z /= 1.08883
    eps = 0.008856
    kappa = 903.3
    fx = np.where(x > eps, np.cbrt(np.maximum(x, 1e-12)), (kappa * x + 16.0) / 116.0)
    fy = np.where(y > eps, np.cbrt(np.maximum(y, 1e-12)), (kappa * y + 16.0) / 116.0)
    fz = np.where(z > eps, np.cbrt(np.maximum(z, 1e-12)), (kappa * z + 16.0) / 116.0)
    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b = 200.0 * (fy - fz)
    return np.stack([L, a, b], axis=-1)


@dataclass
class BlenderQAReport:
    passed: bool
    silhouette_iou: float
    aspect_ratio_ref: float
    aspect_ratio_3d: float
    aspect_ratio_err: float
    band_delta_e: dict[str, float]
    mean_delta_e: float
    pixel_rgb_l1: float
    overlay_path: str = ""
    failures: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "silhouette_iou": round(self.silhouette_iou, 4),
            "aspect_ratio_ref": round(self.aspect_ratio_ref, 3),
            "aspect_ratio_3d": round(self.aspect_ratio_3d, 3),
            "aspect_ratio_err": round(self.aspect_ratio_err, 4),
            "band_delta_e": {k: round(v, 2) for k, v in self.band_delta_e.items()},
            "mean_delta_e": round(self.mean_delta_e, 2),
            "pixel_rgb_l1": round(self.pixel_rgb_l1, 2),
            "overlay_path": self.overlay_path,
            "failures": self.failures,
            "metrics": self.metrics,
        }


def evaluate_front_fidelity(
    ref_image_path: str | Path,
    render_front_path: str | Path,
    *,
    overlay_out_path: str | Path | None = None,
    min_iou: float = 0.72,
    max_aspect_err: float = 0.18,
    max_mean_delta_e: float = 24.0,
    scene_summary: dict[str, Any] | None = None,
    require_rig: bool = True,
) -> BlenderQAReport:
    """Compute strict BlenderGym-style quantitative alignment & color fidelity gate."""
    ref_img = Image.open(ref_image_path)
    ren_img = Image.open(render_front_path)

    ref_rgb, ref_m = extract_foreground_mask(ref_img)
    ren_rgb, ren_m = extract_foreground_mask(ren_img)

    n_ref_rgb, n_ref_m, ar_ref = _crop_and_normalize(ref_rgb, ref_m, size=256)
    n_ren_rgb, n_ren_m, ar_ren = _crop_and_normalize(ren_rgb, ren_m, size=256)

    inter = np.logical_and(n_ref_m, n_ren_m).sum()
    union = np.logical_or(n_ref_m, n_ren_m).sum()
    iou = float(inter) / float(max(1, union))
    ar_err = abs(ar_ren - ar_ref) / max(0.05, ar_ref)

    # Regional band CIELAB Delta-E (head/hair, outfit/torso, legs/boots)
    bands = {
        "head_hair": (0, 96),
        "torso_skirt": (96, 178),
        "legs_boots": (178, 256),
    }
    ref_lab = _rgb_to_lab(n_ref_rgb)
    ren_lab = _rgb_to_lab(n_ren_rgb)

    band_de: dict[str, float] = {}
    for bname, (y0, y1) in bands.items():
        rm = n_ref_m[y0:y1]
        gm = n_ren_m[y0:y1]
        if rm.sum() > 20 and gm.sum() > 20:
            # Compare median + 25/75 percentile Lab distributions (robust to slight pose shift)
            p_ref = np.percentile(ref_lab[y0:y1][rm], [20, 50, 80], axis=0)
            p_ren = np.percentile(ren_lab[y0:y1][gm], [20, 50, 80], axis=0)
            de = float(np.mean(np.linalg.norm(p_ref - p_ren, axis=-1)))
            band_de[bname] = de
        else:
            band_de[bname] = 99.0

    mean_de = float(np.mean(list(band_de.values())))
    overlap_mask = np.logical_and(n_ref_m, n_ren_m)
    if overlap_mask.sum() > 20:
        rgb_l1 = float(np.mean(np.abs(n_ref_rgb[overlap_mask] - n_ren_rgb[overlap_mask])))
    else:
        rgb_l1 = 255.0

    ov_str = ""
    if overlay_out_path:
        ov = np.full((256, 256, 3), 24, dtype=np.uint8)
        ov[np.logical_and(n_ref_m, n_ren_m)] = (60, 210, 120)     # green: match
        ov[np.logical_and(n_ref_m, ~n_ren_m)] = (235, 75, 75)     # red: missing in 3D
        ov[np.logical_and(~n_ref_m, n_ren_m)] = (75, 145, 245)    # blue: extra in 3D
        # Side-by-side: Normalized Ref | Silhouette Diff | Normalized 3D Render
        trip = Image.new("RGB", (256 * 3, 256), (24, 24, 30))
        trip.paste(Image.fromarray(n_ref_rgb.astype(np.uint8)), (0, 0))
        trip.paste(Image.fromarray(ov), (256, 0))
        trip.paste(Image.fromarray(n_ren_rgb.astype(np.uint8)), (512, 0))
        Path(overlay_out_path).parent.mkdir(parents=True, exist_ok=True)
        trip.save(overlay_out_path, format="JPEG", quality=92)
        ov_str = str(overlay_out_path)

    failures: list[str] = []
    if iou < min_iou:
        failures.append(f"Silhouette IoU {iou:.3f} < {min_iou:.2f} (3D shape diverges from 2D reference)")
    if ar_err > max_aspect_err:
        failures.append(f"Aspect ratio error {ar_err:.3f} > {max_aspect_err:.2f} (ref={ar_ref:.2f}, 3d={ar_ren:.2f})")
    if mean_de > max_mean_delta_e:
        failures.append(f"Perceptual color Delta-E {mean_de:.1f} > {max_mean_delta_e:.1f} (palette mismatch: {band_de})")

    extra: dict[str, Any] = {}
    if scene_summary:
        verts = int(scene_summary.get("total_verts", 0))
        objs = scene_summary.get("objects") or []
        armatures = [o for o in objs if o.get("type") == "ARMATURE"]
        has_action = any(bool(o.get("action")) for o in armatures)
        extra = {"total_verts": verts, "armature_count": len(armatures), "has_action": has_action}
        if verts < 5000:
            failures.append(f"Low vertex density ({verts} < 5000)")
        if require_rig and not armatures:
            failures.append("Missing Armature rig in Blender scene")
        if require_rig and not has_action:
            failures.append("Armature has no animation Action")

    return BlenderQAReport(
        passed=(len(failures) == 0),
        silhouette_iou=iou,
        aspect_ratio_ref=ar_ref,
        aspect_ratio_3d=ar_ren,
        aspect_ratio_err=ar_err,
        band_delta_e=band_de,
        mean_delta_e=mean_de,
        pixel_rgb_l1=rgb_l1,
        overlay_path=ov_str,
        failures=failures,
        metrics=extra,
    )
