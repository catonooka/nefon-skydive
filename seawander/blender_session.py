"""SeaWander Blender 3D Session Engine (Headless CPU Cycles + Live GUI Socket Bridge).

Provides deterministic, zero-VRAM-conflict Blender 4.x automation for image-to-3D modeling,
rigging, animation, multi-angle visual critique rendering, and MP4 video compilation:
  - Auto-locates Blender across Linux (`~/.local/bin/blender`, `/usr/bin/blender`), macOS
    (`/Applications/Blender.app/Contents/MacOS/Blender`), and `SEAWANDER_BLENDER_BIN`.
  - Runs strictly on CPU Cycles + OpenImageDenoise on GPU inference servers so it NEVER
    competes with `nefon-serve`'s GPU VRAM!
  - Automatically renders crisp 2x2 Multi-Angle Studio Diagnostic Plates (Front + side-by-side
    Reference Image, 3/4 Hero, Side Profile, Back) and 6-Frame Animation Verification Strips
    so DeepSeek-V4.1-Flash Vision can inspect and fix geometry/shading/rigging defects!
  - Supports optional Live GUI Bridge (`127.0.0.1:9876`) when Blender GUI is running with
    `seawander/blender_addon.py`.
"""

from __future__ import annotations

import base64
import io
import json
import os
import platform
import shutil
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


def find_blender_binary() -> str:
    """Locate a usable Blender executable on Linux, macOS, or Windows."""
    for env_k in ("SEAWANDER_BLENDER_BIN", "BLENDER_BIN"):
        v = os.environ.get(env_k, "").strip()
        if v and Path(v).is_file():
            return v
    candidates = [
        shutil.which("blender") or "",
        str(Path.home() / ".local" / "bin" / "blender"),
        str(Path.home() / ".local" / "opt" / "blender" / "blender"),
        "/Applications/Blender.app/Contents/MacOS/Blender",
        "/opt/homebrew/bin/blender",
        "/usr/local/bin/blender",
        "/usr/bin/blender",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return ""


def _load_font(size: int) -> Any:
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    ):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


@dataclass
class BlenderExecResult:
    ok: bool
    wall_s: float
    blend_path: str
    summary: dict[str, Any] = field(default_factory=dict)
    stdout_tail: str = ""
    error: str = ""
    traceback: str = ""


@dataclass
class BlenderRenderResult:
    ok: bool
    wall_s: float
    composite_path: str
    composite_b64: str
    composite_mime: str
    view_paths: dict[str, str] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    error: str = ""


_INTROSPECT_SNIPPET = r'''
import json as _sw_json
import bpy as _sw_bpy
from mathutils import Vector as _sw_Vec

def _sw_scene_summary():
    sc = _sw_bpy.context.scene
    objs = []
    tot_verts = 0
    tot_faces = 0
    all_min = [1e9, 1e9, 1e9]
    all_max = [-1e9, -1e9, -1e9]
    for obj in sc.objects:
        if obj.name.startswith("_SW_"):
            continue
        item = {
            "name": obj.name,
            "type": obj.type,
            "parent": obj.parent.name if obj.parent else None,
            "loc": [round(float(x), 3) for x in obj.location],
        }
        if obj.type == "MESH" and obj.data:
            v = len(obj.data.vertices)
            f = len(obj.data.polygons)
            tot_verts += v
            tot_faces += f
            item["verts"] = v
            item["faces"] = f
            item["materials"] = [m.name for m in obj.data.materials if m]
            if obj.bound_box:
                cs = [obj.matrix_world @ _sw_Vec(c) for c in obj.bound_box]
                mn = [round(min(c[i] for c in cs), 3) for i in range(3)]
                mx = [round(max(c[i] for c in cs), 3) for i in range(3)]
                item["bbox_min"] = mn
                item["bbox_max"] = mx
                if not obj.name.startswith("Ref_"):
                    for i in range(3):
                        all_min[i] = min(all_min[i], mn[i])
                        all_max[i] = max(all_max[i], mx[i])
        elif obj.type == "ARMATURE" and obj.data:
            item["bones"] = [b.name for b in obj.data.bones]
            if obj.animation_data and obj.animation_data.action:
                act = obj.animation_data.action
                item["action"] = act.name
                # Blender 4.x (`act.fcurves`) AND Blender 5.x Layered Actions (`layers -> strips -> channelbags`)
                fc_cnt = 0
                if hasattr(act, "fcurves"):
                    fc_cnt = len(act.fcurves)
                elif hasattr(act, "layers"):
                    for _lyr in act.layers:
                        for _st in getattr(_lyr, "strips", []):
                            for _cb in getattr(_st, "channelbags", []):
                                fc_cnt += len(getattr(_cb, "fcurves", []))
                item["fcurves"] = fc_cnt
        objs.append(item)
    bbox = None
    if all_min[0] < 1e8:
        bbox = {
            "min": [round(x, 3) for x in all_min],
            "max": [round(x, 3) for x in all_max],
            "size": [round(all_max[i] - all_min[i], 3) for i in range(3)],
            "center": [round(0.5 * (all_min[i] + all_max[i]), 3) for i in range(3)],
        }
    return {
        "blender_version": _sw_bpy.app.version_string,
        "engine": sc.render.engine,
        "frame_start": sc.frame_start,
        "frame_end": sc.frame_end,
        "frame_current": sc.frame_current,
        "fps": sc.render.fps,
        "total_verts": tot_verts,
        "total_faces": tot_faces,
        "character_bbox": bbox,
        "object_count": len(objs),
        "objects": objs[:80],
    }
'''


class SeaWanderBlenderSession:
    """Manages a persistent `.blend` workspace, headless CPU Cycles rendering, and optional live GUI bridge."""

    def __init__(
        self,
        work_dir: str | Path = "/tmp/seawander_blender",
        blend_name: str = "scene.blend",
        blender_bin: str = "",
        bridge_port: int | None = None,
    ) -> None:
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.blend_path = self.work_dir / blend_name
        self.blender_bin = blender_bin or find_blender_binary()
        port_env = os.environ.get("SEAWANDER_BLENDER_BRIDGE_PORT", "").strip()
        self.bridge_port = bridge_port if bridge_port is not None else (int(port_env) if port_env.isdigit() else 9876)

    def check_status(self) -> dict[str, Any]:
        version = ""
        if self.blender_bin:
            try:
                r = subprocess.run([self.blender_bin, "--version"], capture_output=True, text=True, timeout=10)
                if r.returncode == 0 and r.stdout.strip():
                    version = r.stdout.splitlines()[0].strip()
            except Exception:
                pass
        bridge_ok = self._ping_bridge()
        return {
            "blender_bin": self.blender_bin,
            "blender_version": version,
            "cpu_threads": os.cpu_count() or 1,
            "ffmpeg_available": bool(shutil.which("ffmpeg")),
            "live_gui_bridge_connected": bridge_ok,
            "live_gui_bridge_port": self.bridge_port,
            "work_dir": str(self.work_dir),
            "blend_path": str(self.blend_path),
            "blend_exists": self.blend_path.exists(),
        }

    def _ping_bridge(self) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", self.bridge_port), timeout=0.35) as s:
                s.sendall(b'{"action":"ping"}\n')
                raw = s.recv(4096)
                return b'"ok": true' in raw or b'"ok":true' in raw
        except Exception:
            return False

    def _call_bridge(self, payload: dict[str, Any], timeout_s: float = 180.0) -> dict[str, Any] | None:
        if not self._ping_bridge():
            return None
        try:
            with socket.create_connection(("127.0.0.1", self.bridge_port), timeout=timeout_s) as s:
                s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
                chunks = []
                while True:
                    c = s.recv(65536)
                    if not c:
                        break
                    chunks.append(c)
                    if b"\n" in c:
                        break
                return json.loads(b"".join(chunks).decode("utf-8"))
        except Exception:
            return None

    def exec_script(
        self,
        code: str,
        *,
        reset_scene: bool = False,
        reference_image: str | None = None,
        timeout_s: int = 180,
        prefer_live_bridge: bool = True,
    ) -> BlenderExecResult:
        """Execute a `bpy` Python script and save the resulting `.blend` file with scene telemetry."""
        t0 = time.perf_counter()
        if prefer_live_bridge and not reset_scene:
            br = self._call_bridge(
                {"action": "exec", "code": code, "save_blend": str(self.blend_path)},
                timeout_s=float(timeout_s),
            )
            if br is not None:
                return BlenderExecResult(
                    ok=bool(br.get("ok")),
                    wall_s=round(time.perf_counter() - t0, 2),
                    blend_path=str(self.blend_path),
                    summary=br.get("summary") or {},
                    error=str(br.get("error") or ""),
                    traceback=str(br.get("traceback") or ""),
                )

        if not self.blender_bin:
            return BlenderExecResult(
                ok=False,
                wall_s=0.0,
                blend_path=str(self.blend_path),
                error="Blender binary not found. Install Blender 4.2+ or set SEAWANDER_BLENDER_BIN.",
            )

        out_json = self.work_dir / "_last_exec_result.json"
        script_file = self.work_dir / "_run_script.py"
        user_code_file = self.work_dir / "_user_bpy.py"
        user_code_file.write_text(code, encoding="utf-8")

        ref_snippet = ""
        if reference_image and Path(reference_image).exists():
            ref_abs = str(Path(reference_image).resolve())
            ref_snippet = (
                f"    try:\n"
                f"        _ref_path = {ref_abs!r}\n"
                f"        _old_ref = _sw_bpy.data.objects.get('Ref_Anime_Sheet')\n"
                f"        if _old_ref is not None:\n"
                f"            _sw_bpy.data.objects.remove(_old_ref, do_unlink=True)\n"
                f"        _img = _sw_bpy.data.images.load(_ref_path, check_existing=True)\n"
                f"        _img.pack()\n"
                f"        _ref_obj = _sw_bpy.data.objects.new('Ref_Anime_Sheet', None)\n"
                f"        _ref_obj.empty_display_type = 'IMAGE'\n"
                f"        _ref_obj.data = _img\n"
                f"        _ref_obj.empty_display_size = 1.65\n"
                f"        _ref_obj.location = (-1.45, 0.0, 0.85)\n"
                f"        _ref_obj.rotation_euler = (1.5707963, 0.0, 0.0)\n"
                f"        _ref_obj.hide_render = True\n"
                f"        _sw_bpy.context.scene.collection.objects.link(_ref_obj)\n"
                f"    except Exception as _re:\n"
                f"        print('[SeaWander] Reference embed note:', _re)\n"
            )

        runner_code = f"""
import json, pathlib, traceback
import bpy
{_INTROSPECT_SNIPPET}

_out = {{"ok": False, "error": "", "traceback": "", "summary": {{}}}}
try:
    _code = pathlib.Path({str(user_code_file)!r}).read_text(encoding="utf-8")
    _ns = {{"bpy": bpy, "__name__": "__main__"}}
    exec(compile(_code, "_user_bpy.py", "exec"), _ns, _ns)
{ref_snippet}
    # Always force CPU Cycles defaults so no GPU VRAM is touched on headless servers
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    bpy.ops.wm.save_as_mainfile(filepath={str(self.blend_path)!r})
    _out["ok"] = True
    _out["summary"] = _sw_scene_summary()
except Exception as e:
    _out["ok"] = False
    _out["error"] = str(e)
    _out["traceback"] = traceback.format_exc()

pathlib.Path({str(out_json)!r}).write_text(json.dumps(_out, indent=2), encoding="utf-8")
"""
        script_file.write_text(runner_code, encoding="utf-8")

        cmd = [self.blender_bin, "--background"]
        if not reset_scene and self.blend_path.exists():
            cmd.append(str(self.blend_path))
        cmd.extend(["--python-exit-code", "1", "--python", str(script_file)])

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return BlenderExecResult(
                ok=False,
                wall_s=round(time.perf_counter() - t0, 2),
                blend_path=str(self.blend_path),
                error=f"Blender execution timed out after {timeout_s}s",
            )

        wall = round(time.perf_counter() - t0, 2)
        tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-25:])
        if out_json.exists():
            data = json.loads(out_json.read_text(encoding="utf-8"))
            return BlenderExecResult(
                ok=bool(data.get("ok")),
                wall_s=wall,
                blend_path=str(self.blend_path),
                summary=data.get("summary") or {},
                stdout_tail=tail,
                error=str(data.get("error") or ""),
                traceback=str(data.get("traceback") or ""),
            )
        return BlenderExecResult(
            ok=False,
            wall_s=wall,
            blend_path=str(self.blend_path),
            stdout_tail=tail,
            error=f"Blender exited with rc={proc.returncode} without writing result",
        )

    def render_views(
        self,
        *,
        tag: str = "round1",
        reference_image: str | None = None,
        resolution: int = 512,
        samples: int = 16,
        frame: int | None = None,
        timeout_s: int = 180,
    ) -> BlenderRenderResult:
        """Render 4 studio angles (Front, 3/4 Hero, Side, Back) via CPU Cycles + build a labeled composite plate."""
        t0 = time.perf_counter()
        if not self.blender_bin or not self.blend_path.exists():
            return BlenderRenderResult(
                ok=False, wall_s=0.0, composite_path="", composite_b64="", composite_mime="image/jpeg",
                error="Missing Blender binary or scene.blend",
            )

        views_dir = self.work_dir / f"views_{tag}"
        views_dir.mkdir(parents=True, exist_ok=True)
        out_json = views_dir / "_render_meta.json"
        render_script = self.work_dir / "_render_views.py"

        script = f"""
import json, math, pathlib
import bpy
from mathutils import Vector
{_INTROSPECT_SNIPPET}

sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = {int(samples)}
sc.cycles.use_adaptive_sampling = True
sc.cycles.use_denoising = True
sc.cycles.max_bounces = 4
sc.cycles.diffuse_bounces = 2
sc.cycles.glossy_bounces = 2
sc.cycles.transparent_max_bounces = 8
sc.render.resolution_x = {int(resolution)}
sc.render.resolution_y = {int(resolution)}
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
sc.view_settings.view_transform = 'Standard'
sc.view_settings.look = 'None'
sc.view_settings.exposure = 0.0

if {frame!r} is not None:
    sc.frame_set(int({frame!r}))

# Hide reference empty from render so we frame only the 3D character cleanly
for obj in sc.objects:
    if obj.name.startswith("Ref_"):
        obj.hide_render = True

# Compute character bounding box cleanly
summary = _sw_scene_summary()
bbox = summary.get("character_bbox") or {{"min": [-0.5, -0.5, 0.0], "max": [0.5, 0.5, 1.5], "size": [1.0, 1.0, 1.5], "center": [0.0, 0.0, 0.75]}}
cx, cy, cz = bbox["center"]
sx, sy, sz = bbox["size"]
span = max(sx, sy, sz, 0.6)
dist = span * 2.05

# Ensure clean bright studio world background (#EFF3F8)
if not sc.world:
    sc.world = bpy.data.worlds.new("_SW_World")
sc.world.use_nodes = True
wn = sc.world.node_tree.nodes
bg = next((n for n in wn if n.type == 'BACKGROUND'), None)
if bg:
    bg.inputs[0].default_value = (0.91, 0.93, 0.96, 1.0)
    bg.inputs[1].default_value = 0.78

# Ensure studio key + fill + rim lights exist
def ensure_light(name, energy, loc, rot, size=2.0):
    ob = bpy.data.objects.get(name)
    if ob is None:
        ld = bpy.data.lights.new(name, type='AREA')
        ld.energy = energy
        ld.size = size
        ob = bpy.data.objects.new(name, ld)
        sc.collection.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = rot

ensure_light("_SW_KeyLight", 140.0 * (span ** 2), (cx + dist * 0.6, cy - dist * 0.9, cz + dist * 0.7), (math.radians(55), 0, math.radians(32)), size=span * 1.4)
ensure_light("_SW_FillLight", 70.0 * (span ** 2), (cx - dist * 0.85, cy - dist * 0.65, cz + dist * 0.25), (math.radians(72), 0, math.radians(-48)), size=span * 1.8)
ensure_light("_SW_RimLight", 90.0 * (span ** 2), (cx, cy + dist * 0.95, cz + dist * 0.55), (math.radians(122), 0, 0), size=span * 1.5)

# Temporary camera
cam_data = bpy.data.cameras.new("_SW_Cam")
cam_data.lens = 50.0
cam_obj = bpy.data.objects.new("_SW_Cam", cam_data)
sc.collection.objects.link(cam_obj)
sc.camera = cam_obj

def aim_at(cam, loc, target):
    cam.location = Vector(loc)
    direction = Vector(target) - cam.location
    cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()

target = (cx, cy, cz)
angles = [
    ("front",     0.0,   5.0),
    ("hero_3q",  34.0,  10.0),
    ("side",     88.0,   5.0),
    ("back",    180.0,   8.0),
]
view_paths = {{}}
for vname, az_deg, el_deg in angles:
    az = math.radians(az_deg)
    el = math.radians(el_deg)
    rx = cx + dist * math.cos(el) * math.sin(az)
    ry = cy - dist * math.cos(el) * math.cos(az)
    rz = cz + dist * math.sin(el)
    aim_at(cam_obj, (rx, ry, rz), target)
    out_p = str(pathlib.Path({str(views_dir)!r}) / f"{{vname}}.png")
    sc.render.filepath = out_p
    bpy.ops.render.render(write_still=True)
    view_paths[vname] = out_p

pathlib.Path({str(out_json)!r}).write_text(json.dumps({{"ok": True, "views": view_paths, "summary": summary}}, indent=2), encoding="utf-8")
"""
        render_script.write_text(script, encoding="utf-8")
        proc = subprocess.run(
            [self.blender_bin, "--background", str(self.blend_path), "--python-exit-code", "1", "--python", str(render_script)],
            capture_output=True, text=True, timeout=timeout_s,
        )
        wall = round(time.perf_counter() - t0, 2)
        if proc.returncode != 0 or not out_json.exists():
            tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-20:])
            return BlenderRenderResult(
                ok=False, wall_s=wall, composite_path="", composite_b64="", composite_mime="image/jpeg",
                error=f"Render failed (rc={proc.returncode}): {tail}",
            )

        meta = json.loads(out_json.read_text(encoding="utf-8"))
        vpaths: dict[str, str] = meta["views"]
        comp_path = self.work_dir / f"plate_{tag}.jpg"
        comp_img = self._compose_diagnostic_plate(vpaths, reference_image=reference_image, title=f"SeaWander Blender — {tag}")
        comp_img.save(comp_path, format="JPEG", quality=92)
        buf = io.BytesIO()
        comp_img.save(buf, format="JPEG", quality=88)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return BlenderRenderResult(
            ok=True,
            wall_s=wall,
            composite_path=str(comp_path),
            composite_b64=b64,
            composite_mime="image/jpeg",
            view_paths=vpaths,
            summary=meta.get("summary") or {},
        )

    def _compose_diagnostic_plate(
        self,
        view_paths: dict[str, str],
        reference_image: str | None = None,
        title: str = "SeaWander Blender",
    ) -> Image.Image:
        tile = 440
        pad = 12
        hdr = 34
        font = _load_font(16)
        small = _load_font(14)

        has_ref = bool(reference_image and Path(reference_image).exists())
        cols = 3 if has_ref else 2
        w = cols * tile + (cols + 1) * pad
        h = 2 * tile + 3 * pad + hdr
        canvas = Image.new("RGB", (w, h), (22, 26, 36))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, 8), title, fill=(235, 242, 255), font=font)

        def paste_tile(img_path: str, gx: int, gy: int, label: str, span_h: int = 1) -> None:
            im = Image.open(img_path).convert("RGB")
            tw = tile
            th = tile * span_h + pad * (span_h - 1)
            # Aspect-preserving fit inside (tw, th) on clean light studio bg
            im.thumbnail((tw, th), Image.Resampling.LANCZOS)
            box = Image.new("RGB", (tw, th), (242, 245, 250))
            ox = (tw - im.width) // 2
            oy = (th - im.height) // 2
            box.paste(im, (ox, oy))
            x0 = pad + gx * (tile + pad)
            y0 = hdr + pad + gy * (tile + pad)
            canvas.paste(box, (x0, y0))
            draw.rectangle([x0, y0, x0 + 210, y0 + 24], fill=(18, 22, 32))
            draw.text((x0 + 8, y0 + 4), label, fill=(130, 230, 255), font=small)

        col_off = 0
        if has_ref and reference_image:
            paste_tile(reference_image, 0, 0, "TARGET ANIME REF", span_h=2)
            col_off = 1

        layout = [
            ("front",   col_off + 0, 0, "3D FRONT"),
            ("hero_3q", col_off + 1, 0, "3D 3/4 HERO"),
            ("side",    col_off + 0, 1, "3D SIDE"),
            ("back",    col_off + 1, 1, "3D BACK"),
        ]
        for k, gx, gy, lbl in layout:
            if k in view_paths and Path(view_paths[k]).exists():
                paste_tile(view_paths[k], gx, gy, lbl)
        return canvas

    def render_animation_strip(
        self,
        *,
        frames: list[int] | None = None,
        tag: str = "anim_check",
        resolution: int = 384,
        samples: int = 12,
        timeout_s: int = 180,
    ) -> BlenderRenderResult:
        """Render 6 sample animation frames across the timeline into a 3x2 visual verification strip."""
        t0 = time.perf_counter()
        if not self.blender_bin or not self.blend_path.exists():
            return BlenderRenderResult(
                ok=False, wall_s=0.0, composite_path="", composite_b64="", composite_mime="image/jpeg",
                error="Missing Blender binary or scene.blend",
            )
        fdir = self.work_dir / f"strip_{tag}"
        fdir.mkdir(parents=True, exist_ok=True)
        out_json = fdir / "_strip_meta.json"
        rscript = self.work_dir / "_render_strip.py"
        frames_arg = frames or []

        script = f"""
import json, math, pathlib
import bpy
from mathutils import Vector
{_INTROSPECT_SNIPPET}

sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = {int(samples)}
sc.cycles.use_adaptive_sampling = True
sc.cycles.use_denoising = True
sc.cycles.max_bounces = 4
sc.cycles.transparent_max_bounces = 8
sc.render.resolution_x = {int(resolution)}
sc.render.resolution_y = {int(resolution)}
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
sc.view_settings.view_transform = 'Standard'

for obj in sc.objects:
    if obj.name.startswith("Ref_"):
        obj.hide_render = True

f_start, f_end = sc.frame_start, max(sc.frame_end, sc.frame_start + 1)
req_frames = {frames_arg!r}
if not req_frames:
    req_frames = [int(round(f_start + (f_end - f_start) * i / 5.0)) for i in range(6)]

summary = _sw_scene_summary()
bbox = summary.get("character_bbox") or {{"center": [0.0, 0.0, 0.75], "size": [1.0, 1.0, 1.5]}}
cx, cy, cz = bbox["center"]
span = max(bbox["size"][0], bbox["size"][1], bbox["size"][2], 0.6)
dist = span * 2.1

if not sc.world:
    sc.world = bpy.data.worlds.new("_SW_World")
sc.world.use_nodes = True
bg = next((n for n in sc.world.node_tree.nodes if n.type == 'BACKGROUND'), None)
if bg:
    bg.inputs[0].default_value = (0.91, 0.93, 0.96, 1.0)
    bg.inputs[1].default_value = 0.78

def ensure_light(name, energy, loc, rot, size=2.0):
    ob = bpy.data.objects.get(name)
    if ob is None:
        ld = bpy.data.lights.new(name, type='AREA')
        ld.energy = energy
        ld.size = size
        ob = bpy.data.objects.new(name, ld)
        sc.collection.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = rot

ensure_light("_SW_KeyLight", 140.0 * (span ** 2), (cx + dist * 0.6, cy - dist * 0.9, cz + dist * 0.7), (math.radians(55), 0, math.radians(32)), size=span * 1.4)
ensure_light("_SW_FillLight", 70.0 * (span ** 2), (cx - dist * 0.85, cy - dist * 0.65, cz + dist * 0.25), (math.radians(72), 0, math.radians(-48)), size=span * 1.8)
ensure_light("_SW_RimLight", 90.0 * (span ** 2), (cx, cy + dist * 0.95, cz + dist * 0.55), (math.radians(122), 0, 0), size=span * 1.5)

cam_data = bpy.data.cameras.new("_SW_AnimCam")
cam_data.lens = 50.0
cam_obj = bpy.data.objects.new("_SW_AnimCam", cam_data)
sc.collection.objects.link(cam_obj)
sc.camera = cam_obj

# Camera gently orbits 360 deg across animation frames so strip checks BOTH motion AND silhouette!
out_paths = {{}}
for idx, fr in enumerate(req_frames):
    sc.frame_set(int(fr))
    t_norm = (fr - f_start) / max(1.0, float(f_end - f_start))
    # First half: front-3/4 so we clearly see wave/blink/bounce; second half: orbit around!
    if t_norm <= 0.5:
        az = math.radians(-18.0 + 36.0 * (t_norm * 2.0))
    else:
        az = math.radians(18.0 + 342.0 * ((t_norm - 0.5) * 2.0))
    el = math.radians(9.0)
    cam_obj.location = Vector((cx + dist * math.cos(el) * math.sin(az), cy - dist * math.cos(el) * math.cos(az), cz + dist * math.sin(el)))
    cam_obj.rotation_euler = (Vector((cx, cy, cz)) - cam_obj.location).to_track_quat('-Z', 'Y').to_euler()
    p = str(pathlib.Path({str(fdir)!r}) / f"f_{{fr:04d}}.png")
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    out_paths[f"frame_{{fr}}"] = p

pathlib.Path({str(out_json)!r}).write_text(json.dumps({{"ok": True, "frames": out_paths, "summary": summary}}, indent=2), encoding="utf-8")
"""
        rscript.write_text(script, encoding="utf-8")
        proc = subprocess.run(
            [self.blender_bin, "--background", str(self.blend_path), "--python-exit-code", "1", "--python", str(rscript)],
            capture_output=True, text=True, timeout=timeout_s,
        )
        wall = round(time.perf_counter() - t0, 2)
        if proc.returncode != 0 or not out_json.exists():
            tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-20:])
            return BlenderRenderResult(
                ok=False, wall_s=wall, composite_path="", composite_b64="", composite_mime="image/jpeg",
                error=f"Anim strip failed (rc={proc.returncode}): {tail}",
            )

        meta = json.loads(out_json.read_text(encoding="utf-8"))
        fpaths: dict[str, str] = meta["frames"]
        tile = 360
        pad = 10
        hdr = 30
        font = _load_font(15)
        small = _load_font(13)
        canvas = Image.new("RGB", (3 * tile + 4 * pad, 2 * tile + 3 * pad + hdr), (22, 26, 36))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, 6), f"SeaWander Animation Strip — {tag}", fill=(235, 242, 255), font=font)
        for i, (k, fp) in enumerate(fpaths.items()):
            im = Image.open(fp).convert("RGB").resize((tile, tile), Image.Resampling.LANCZOS)
            gx, gy = i % 3, i // 3
            x0, y0 = pad + gx * (tile + pad), hdr + pad + gy * (tile + pad)
            canvas.paste(im, (x0, y0))
            draw.rectangle([x0, y0, x0 + 120, y0 + 22], fill=(18, 22, 32))
            draw.text((x0 + 6, y0 + 3), k.upper(), fill=(130, 230, 255), font=small)

        comp_path = self.work_dir / f"anim_strip_{tag}.jpg"
        canvas.save(comp_path, format="JPEG", quality=92)
        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=88)
        return BlenderRenderResult(
            ok=True,
            wall_s=wall,
            composite_path=str(comp_path),
            composite_b64=base64.b64encode(buf.getvalue()).decode("ascii"),
            composite_mime="image/jpeg",
            view_paths=fpaths,
            summary=meta.get("summary") or {},
        )

    def render_animation_mp4(
        self,
        *,
        out_mp4: str | Path | None = None,
        resolution: int = 512,
        samples: int = 16,
        fps: int = 24,
        frame_start: int | None = None,
        frame_end: int | None = None,
        orbit_camera: bool = True,
        timeout_s: int = 600,
    ) -> dict[str, Any]:
        """Render the animated sequence on CPU Cycles and encode a crisp H.264 MP4 (+ GIF) via ffmpeg."""
        t0 = time.perf_counter()
        mp4_path = Path(out_mp4) if out_mp4 else (self.work_dir / "seawander_anime_showcase.mp4")
        frames_dir = self.work_dir / "anim_frames"
        if frames_dir.exists():
            shutil.rmtree(frames_dir)
        frames_dir.mkdir(parents=True, exist_ok=True)
        rscript = self.work_dir / "_render_mp4.py"

        script = f"""
import math, pathlib
import bpy
from mathutils import Vector
{_INTROSPECT_SNIPPET}

sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = {int(samples)}
sc.cycles.use_adaptive_sampling = True
sc.cycles.use_denoising = True
sc.cycles.max_bounces = 4
sc.cycles.diffuse_bounces = 2
sc.cycles.glossy_bounces = 2
sc.cycles.transparent_max_bounces = 8
sc.render.resolution_x = {int(resolution)}
sc.render.resolution_y = {int(resolution)}
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
sc.view_settings.view_transform = 'Standard'
sc.render.fps = {int(fps)}

for obj in sc.objects:
    if obj.name.startswith("Ref_"):
        obj.hide_render = True

f0 = int({frame_start!r}) if {frame_start!r} is not None else sc.frame_start
f1 = int({frame_end!r}) if {frame_end!r} is not None else sc.frame_end
sc.frame_start = f0
sc.frame_end = f1

summary = _sw_scene_summary()
bbox = summary.get("character_bbox") or {{"center": [0.0, 0.0, 0.75], "size": [1.0, 1.0, 1.5]}}
cx, cy, cz = bbox["center"]
span = max(bbox["size"][0], bbox["size"][1], bbox["size"][2], 0.6)
dist = span * 2.1

if not sc.world:
    sc.world = bpy.data.worlds.new("_SW_World")
sc.world.use_nodes = True
bg = next((n for n in sc.world.node_tree.nodes if n.type == 'BACKGROUND'), None)
if bg:
    bg.inputs[0].default_value = (0.91, 0.93, 0.96, 1.0)
    bg.inputs[1].default_value = 0.78

def ensure_light(name, energy, loc, rot, size=2.0):
    ob = bpy.data.objects.get(name)
    if ob is None:
        ld = bpy.data.lights.new(name, type='AREA')
        ld.energy = energy
        ld.size = size
        ob = bpy.data.objects.new(name, ld)
        sc.collection.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = rot

ensure_light("_SW_KeyLight", 140.0 * (span ** 2), (cx + dist * 0.6, cy - dist * 0.9, cz + dist * 0.7), (math.radians(55), 0, math.radians(32)), size=span * 1.4)
ensure_light("_SW_FillLight", 70.0 * (span ** 2), (cx - dist * 0.85, cy - dist * 0.65, cz + dist * 0.25), (math.radians(72), 0, math.radians(-48)), size=span * 1.8)
ensure_light("_SW_RimLight", 90.0 * (span ** 2), (cx, cy + dist * 0.95, cz + dist * 0.55), (math.radians(122), 0, 0), size=span * 1.5)

cam_data = bpy.data.cameras.new("_SW_MP4Cam")
cam_data.lens = 50.0
cam_obj = bpy.data.objects.new("_SW_MP4Cam", cam_data)
sc.collection.objects.link(cam_obj)
sc.camera = cam_obj

total = max(1, f1 - f0)
for fr in range(f0, f1 + 1):
    sc.frame_set(fr)
    t_norm = (fr - f0) / float(total)
    if {bool(orbit_camera)!r}:
        # Smoothly frame front-3/4 during the greeting wave (0..0.45), then graceful 360 turntable (0.45..1.0)!
        if t_norm <= 0.45:
            az = math.radians(-14.0 + 28.0 * (t_norm / 0.45))
        else:
            p = (t_norm - 0.45) / 0.55
            az = math.radians(14.0 + 346.0 * p)
    else:
        az = math.radians(12.0)
    el = math.radians(9.0)
    cam_obj.location = Vector((cx + dist * math.cos(el) * math.sin(az), cy - dist * math.cos(el) * math.cos(az), cz + dist * math.sin(el)))
    cam_obj.rotation_euler = (Vector((cx, cy, cz)) - cam_obj.location).to_track_quat('-Z', 'Y').to_euler()
    sc.render.filepath = str(pathlib.Path({str(frames_dir)!r}) / f"frame_{{fr - f0 + 1:04d}}.png")
    bpy.ops.render.render(write_still=True)
"""
        rscript.write_text(script, encoding="utf-8")
        proc = subprocess.run(
            [self.blender_bin, "--background", str(self.blend_path), "--python-exit-code", "1", "--python", str(rscript)],
            capture_output=True, text=True, timeout=timeout_s,
        )
        if proc.returncode != 0:
            tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-20:])
            return {"ok": False, "error": f"Blender MP4 frame render failed: {tail}"}

        n_frames = len(list(frames_dir.glob("frame_*.png")))
        if n_frames == 0:
            return {"ok": False, "error": "No animation frames rendered"}

        ff = shutil.which("ffmpeg")
        if not ff:
            return {"ok": True, "frames_dir": str(frames_dir), "frames": n_frames, "mp4_path": "", "warning": "ffmpeg not found"}

        r_ff = subprocess.run(
            [
                ff, "-y", "-framerate", str(fps),
                "-i", str(frames_dir / "frame_%04d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                "-movflags", "+faststart",
                str(mp4_path),
            ],
            capture_output=True, text=True, timeout=60,
        )
        if r_ff.returncode != 0:
            return {"ok": False, "error": f"ffmpeg failed: {r_ff.stderr[-300:]}"}

        return {
            "ok": True,
            "mp4_path": str(mp4_path),
            "frames": n_frames,
            "fps": fps,
            "duration_s": round(n_frames / float(fps), 2),
            "size_bytes": mp4_path.stat().st_size,
            "wall_s": round(time.perf_counter() - t0, 2),
        }
