"""SeaWander Neural 3D Forge, Auto-Rig & Safe GPU Time-Share Orchestrator.

Bridges SeaWander's lightweight MCP server to heavy local GPU 3D models
(running in an isolated Python 3.11 venv, default `~/seawander-3d-env`):
  1. Safe GPU Time-Share (`gpu_timeshare_context`):
     - Waits until `nefon-dsv41.service` is idle (`busy == False`).
     - Cleanly pauses the user systemd unit so GPU 0 (24 GB VRAM) is freed.
     - Unconditionally restarts `nefon-dsv41.service` in `finally:` and verifies
       `/health` returns `"status": "ok"`.
  2. Neural Image-to-3D Forge (`forge_mesh_hunyuan`):
     - Supports single-view `Hunyuan3D-2.1` (3.3B Shape + 2B PBR Paint) AND
       multi-view `Hunyuan3D-2mv` (Front + Left + Back turnaround + 2.1 Paint).
  3. Neural Auto-Rigging (`autorig_mesh_mia_v2`):
     - Runs `Make-It-Animatable v2` (CVPR 2025, `Hunyuan3D-2.1` ShapeVAE backbone)
       with 6-ring graph-voting skinning post-processing and Mixamo retargeting,
       exporting native `.blend` + `.fbx` with packed textures.
  4. Modular `SKILL.md` Loader (`load_blender_skills`):
     - Progressive-disclosure loader for `seawander/skills/*.md`.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Iterator


DEFAULT_3D_VENV = Path(os.environ.get("SEAWANDER_3D_VENV", str(Path.home() / "seawander-3d-env")))
DEFAULT_3D_TOOLS = Path(os.environ.get("SEAWANDER_3D_TOOLS", str(Path.home() / "seawander-3d-tools")))
SKILLS_DIR = Path(__file__).resolve().parent / "skills"


def list_blender_skills() -> list[str]:
    if not SKILLS_DIR.is_dir():
        return []
    return sorted(p.stem for p in SKILLS_DIR.glob("*.md"))


def load_blender_skills(names: list[str] | None = None) -> str:
    """Load selected progressive-disclosure Blender SKILL.md modules."""
    if not SKILLS_DIR.is_dir():
        return ""
    files = sorted(SKILLS_DIR.glob("*.md"))
    if names:
        wanted = {n.lower().replace(".md", "") for n in names}
        files = [f for f in files if any(w in f.stem.lower() for w in wanted)]
    chunks = [f.read_text(encoding="utf-8").strip() for f in files]
    return "\n\n---\n\n".join(chunks)


def _nefon_health(url: str = "http://127.0.0.1:8080/health", timeout: float = 3.0) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _gpu0_free_mib() -> int:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits", "-i", "0"],
            text=True,
            timeout=5,
        ).strip()
        return int(out.splitlines()[0].strip())
    except Exception:
        return 0


def _service_active(service: str) -> bool:
    r = subprocess.run(
        ["systemctl", "--user", "is-active", service],
        capture_output=True,
        text=True,
        timeout=5,
    )
    return r.returncode == 0 and r.stdout.strip() == "active"


@contextlib.contextmanager
def gpu_timeshare_context(
    service: str = "nefon-dsv41.service",
    min_free_mib: int = 18000,
    idle_wait_s: float = 45.0,
    restart_wait_s: float = 240.0,
    ensure_running_after: bool = True,
) -> Iterator[dict[str, Any]]:
    """Temporarily pause `nefon-dsv41.service` only if GPU 0 lacks VRAM, then ALWAYS restore it."""
    state: dict[str, Any] = {
        "service": service,
        "paused_service": False,
        "free_mib_before": _gpu0_free_mib(),
        "free_mib_during": 0,
        "restored_ok": True,
    }
    need_pause = state["free_mib_before"] < min_free_mib and _service_active(service)
    if need_pause:
        # Wait politely if a live inference request is in flight
        deadline = time.time() + idle_wait_s
        while time.time() < deadline:
            h = _nefon_health()
            if h is None or (not h.get("busy", False) and int(h.get("active_batch", 0)) == 0):
                break
            time.sleep(1.5)
        subprocess.run(["systemctl", "--user", "stop", service], check=True, timeout=120)
        state["paused_service"] = True
        # Wait until GPU 0 VRAM is released
        v_deadline = time.time() + 25.0
        while time.time() < v_deadline:
            free = _gpu0_free_mib()
            if free >= min_free_mib:
                state["free_mib_during"] = free
                break
            time.sleep(1.0)
        else:
            state["free_mib_during"] = _gpu0_free_mib()
    else:
        state["free_mib_during"] = state["free_mib_before"]

    try:
        yield state
    finally:
        if state["paused_service"] or (ensure_running_after and not _service_active(service)):
            try:
                subprocess.run(["systemctl", "--user", "reset-failed", service], check=False, timeout=15)
                subprocess.run(["systemctl", "--user", "start", service], check=True, timeout=30)
                r_deadline = time.time() + restart_wait_s
                restored = False
                while time.time() < r_deadline:
                    h = _nefon_health()
                    if h and h.get("status") == "ok":
                        restored = True
                        break
                    time.sleep(2.0)
                state["restored_ok"] = restored
            except Exception as exc:
                state["restored_ok"] = False
                state["restore_error"] = str(exc)


def forge_status() -> dict[str, Any]:
    py = DEFAULT_3D_VENV / "bin" / "python"
    hy3d21 = DEFAULT_3D_TOOLS / "Hunyuan3D-2.1"
    hy3d2 = DEFAULT_3D_TOOLS / "Hunyuan3D-2"
    mia_v2 = DEFAULT_3D_TOOLS / "Make-It-Animatable-v2"
    return {
        "venv_exists": py.is_file(),
        "venv_python": str(py),
        "hunyuan3d_21_ready": hy3d21.is_dir(),
        "hunyuan3d_2mv_ready": hy3d2.is_dir(),
        "mia_v2_ready": (mia_v2 / "output" / "best" / "v2" / "bw_joints.pth").is_file(),
        "gpu0_free_mib": _gpu0_free_mib(),
        "skills": list_blender_skills(),
    }


def forge_mesh_hunyuan(
    front_image: str | Path,
    out_dir: str | Path,
    *,
    left_image: str | Path | None = None,
    back_image: str | Path | None = None,
    mode: str = "hy3d21",
    paint_views: int = 6,
    paint_res: int = 512,
    octree_res: int = 380,
    steps: int = 50,
    seed: int = 42,
    gpu_id: int = 0,
    timeout_s: int = 600,
) -> dict[str, Any]:
    """Run Hunyuan3D-2.1 (or Hunyuan3D-2mv multi-view + 2.1 PBR paint) in isolated 3D venv."""
    py = DEFAULT_3D_VENV / "bin" / "python"
    if not py.is_file():
        return {"ok": False, "error": f"3D venv not found at {py}"}
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    worker_py = out / f"_run_forge_{mode}.py"
    cfg = {
        "front": str(Path(front_image).resolve()),
        "left": str(Path(left_image).resolve()) if left_image else "",
        "back": str(Path(back_image).resolve()) if back_image else "",
        "mode": mode,
        "out_dir": str(out),
        "hy3d21_dir": str((DEFAULT_3D_TOOLS / "Hunyuan3D-2.1").resolve()),
        "hy3d2_dir": str((DEFAULT_3D_TOOLS / "Hunyuan3D-2").resolve()),
        "paint_views": int(paint_views),
        "paint_res": int(paint_res),
        "octree_res": int(octree_res),
        "steps": int(steps),
        "seed": int(seed),
    }
    cfg_path = out / f"_forge_cfg_{mode}.json"
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    worker_code = r'''
import gc, json, os, sys, time
from pathlib import Path
import torch
from PIL import Image

cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out_dir = Path(cfg["out_dir"])
mode = cfg["mode"]
t0 = time.perf_counter()

def load_rgba_cutout(path_str: str, rembg_fn):
    raw = Image.open(path_str)
    if raw.mode == "RGBA":
        lo, _ = raw.getchannel("A").getextrema()
        if lo < 250:
            return raw
    return rembg_fn(raw.convert("RGB")).convert("RGBA")

# ---- STAGE 1: SHAPE GENERATION ----
raw_glb = out_dir / f"{mode}_shape.glb"
cutout_front_path = out_dir / f"{mode}_cutout_front.png"
t_s0 = time.perf_counter()

if raw_glb.is_file() and raw_glb.stat().st_size > 10000 and cutout_front_path.is_file():
    print(f"Reusing existing shape mesh: {raw_glb}", flush=True)
elif mode == "hy3d2mv" and cfg["left"] and cfg["back"]:
    sys.path.insert(0, cfg["hy3d2_dir"])
    from hy3dgen.rembg import BackgroundRemover
    from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline
    rembg = BackgroundRemover()
    mv_imgs = {
        "front": load_rgba_cutout(cfg["front"], rembg),
        "left": load_rgba_cutout(cfg["left"], rembg),
        "back": load_rgba_cutout(cfg["back"], rembg),
    }
    mv_imgs["front"].save(out_dir / f"{mode}_cutout_front.png")
    pipe_shape = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
        "tencent/Hunyuan3D-2mv",
        subfolder="hunyuan3d-dit-v2-mv",
        variant="fp16",
    )
    mesh = pipe_shape(
        image=mv_imgs,
        num_inference_steps=cfg["steps"],
        octree_resolution=cfg["octree_res"],
        num_chunks=20000,
        generator=torch.manual_seed(cfg["seed"]),
        output_type="trimesh",
    )[0]
    mesh.export(str(raw_glb))
    del pipe_shape, rembg
else:
    sys.path.insert(0, os.path.join(cfg["hy3d21_dir"], "hy3dshape"))
    from hy3dshape.rembg import BackgroundRemover
    from hy3dshape.pipelines import Hunyuan3DDiTFlowMatchingPipeline
    rembg = BackgroundRemover()
    front_rgba = load_rgba_cutout(cfg["front"], rembg)
    front_rgba.save(out_dir / f"{mode}_cutout_front.png")
    pipe_shape = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained("tencent/Hunyuan3D-2.1")
    mesh = pipe_shape(
        image=front_rgba,
        num_inference_steps=cfg["steps"],
        octree_resolution=cfg["octree_res"],
        generator=torch.manual_seed(cfg["seed"]),
    )[0]
    mesh.export(str(raw_glb))
    del pipe_shape, rembg

shape_s = round(time.perf_counter() - t_s0, 2)
gc.collect()
torch.cuda.empty_cache()

# ---- STAGE 2: HIGH-RES PBR TEXTURE PAINTING (Hunyuan3D-2.1 Paint) ----
t_p0 = time.perf_counter()
os.chdir(cfg["hy3d21_dir"])
sys.path.insert(0, cfg["hy3d21_dir"])
sys.path.insert(0, os.path.join(cfg["hy3d21_dir"], "hy3dpaint"))
try:
    from torchvision_fix import apply_fix
    apply_fix()
except Exception:
    pass

from textureGenPipeline import Hunyuan3DPaintPipeline, Hunyuan3DPaintConfig

conf = Hunyuan3DPaintConfig(cfg["paint_views"], cfg["paint_res"])
conf.realesrgan_ckpt_path = os.path.join(cfg["hy3d21_dir"], "hy3dpaint/ckpt/RealESRGAN_x4plus.pth")
conf.multiview_cfg_path = os.path.join(cfg["hy3d21_dir"], "hy3dpaint/cfgs/hunyuan-paint-pbr.yaml")
conf.custom_pipeline = os.path.join(cfg["hy3d21_dir"], "hy3dpaint/hunyuanpaintpbr")
paint_pipe = Hunyuan3DPaintPipeline(conf)

# Use front cutout PNG for clean foreground painting
cutout_front = str(out_dir / f"{mode}_cutout_front.png")
out_obj = str(out_dir / f"{mode}_textured.obj")
painted_path = paint_pipe(
    mesh_path=str(raw_glb),
    image_path=cutout_front,
    output_mesh_path=out_obj,
    save_glb=False,
)
paint_s = round(time.perf_counter() - t_p0, 2)
out_glb = str(Path(out_obj).with_suffix(".glb"))

# Convert textured OBJ -> GLB cleanly using standalone Blender (avoids open3d/bpy libembree4 conflict!)
import shutil as _sh, subprocess as _sp
_bl = _sh.which("blender") or str(Path.home() / ".local" / "bin" / "blender")
if Path(_bl).is_file() and Path(out_obj).is_file():
    _conv = out_dir / f"_conv_{mode}.py"
    _conv.write_text(
        f"import bpy\n"
        f"bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        f"bpy.ops.wm.obj_import(filepath={out_obj!r})\n"
        f"for o in bpy.context.scene.objects:\n"
        f"    if o.type == 'MESH':\n"
        f"        for p in o.data.polygons: p.use_smooth = True\n"
        f"bpy.ops.export_scene.gltf(filepath={out_glb!r}, export_format='GLB')\n",
        encoding="utf-8",
    )
    _sp.run([_bl, "--background", "--python-exit-code", "1", "--python", str(_conv)], check=True)

res = {
    "ok": True,
    "mode": mode,
    "shape_glb": str(raw_glb),
    "textured_obj": out_obj,
    "textured_glb": out_glb if Path(out_glb).exists() else str(painted_path),
    "cutout_front": cutout_front,
    "shape_s": shape_s,
    "paint_s": paint_s,
    "total_s": round(time.perf_counter() - t0, 2),
}
(out_dir / f"_forge_result_{mode}.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
print("FORGE_OK:", json.dumps(res))
'''
    worker_py.write_text(worker_code, encoding="utf-8")
    env = dict(os.environ)
    env["CUDA_VISIBLE_DEVICES"] = str(gpu_id)
    env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    mod_cache = Path.home() / ".cache" / "seawander_hf_modules"
    mod_cache.mkdir(parents=True, exist_ok=True)
    env["HF_MODULES_CACHE"] = str(mod_cache)
    r = subprocess.run([str(py), str(worker_py), str(cfg_path)], capture_output=True, text=True, env=env, timeout=timeout_s)
    res_file = out / f"_forge_result_{mode}.json"
    if r.returncode != 0 or not res_file.exists():
        tail = "\n".join((r.stdout + "\n" + r.stderr).splitlines()[-35:])
        return {"ok": False, "error": f"Forge failed (rc={r.returncode}):\n{tail}"}
    return json.loads(res_file.read_text(encoding="utf-8"))


def autorig_mesh_mia_v2(
    mesh_path: str | Path,
    out_dir: str | Path,
    *,
    animation_fbx: str | Path | None = None,
    no_fingers: bool = True,
    rest_pose_type: str = "A-pose",
    reset_to_rest: bool = True,
    retarget: bool = True,
    inplace: bool = True,
    gpu_id: int = 0,
    use_cpu: bool = False,
    timeout_s: int = 300,
) -> dict[str, Any]:
    """Auto-rig a 3D character mesh with Make-It-Animatable v2 and export .blend + .fbx."""
    py = DEFAULT_3D_VENV / "bin" / "python"
    mia_dir = DEFAULT_3D_TOOLS / "Make-It-Animatable-v2"
    if not py.is_file() or not mia_dir.is_dir():
        return {"ok": False, "error": f"MIA v2 or venv missing ({py}, {mia_dir})"}

    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cfg = {
        "mesh_path": str(Path(mesh_path).resolve()),
        "out_dir": str(out),
        "mia_dir": str(mia_dir.resolve()),
        "animation_fbx": str(Path(animation_fbx).resolve()) if animation_fbx else "",
        "no_fingers": bool(no_fingers),
        "rest_pose_type": rest_pose_type,
        "reset_to_rest": bool(reset_to_rest),
        "retarget": bool(retarget),
        "inplace": bool(inplace),
    }
    cfg_path = out / "_mia_cfg.json"
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    worker_py = out / "_run_mia_v2.py"
    worker_code = r'''
import json, os, sys, time
from argparse import Namespace
from pathlib import Path
import numpy as np
import torch

cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
mia_dir = cfg["mia_dir"]
out_dir = Path(cfg["out_dir"])
os.chdir(mia_dir)
sys.path.insert(0, mia_dir)

t0 = time.perf_counter()
import app_v2
from app_blender import main as blender_export_main
from util.dataset_mixamo import BONES_IDX_DICT, TEMPLATE_PATH

# Provide headless dummy keys expected by Gradio callback return dicts in app_v2
for _k in (
    "state", "output_joints_coarse", "output_normed_input", "output_sample",
    "output_joints", "output_bw", "output_rest_lbs", "output_rest_vis",
    "output_anim", "output_anim_vis",
):
    setattr(app_v2, _k, _k)

# Avoid CUDA autocast crash when running cleanly on CPU
if not torch.cuda.is_available():
    _orig_autocast = torch.amp.autocast
    def _safe_autocast(device_type, *a, **kw):
        if device_type == "cuda":
            kw["enabled"] = False
            return _orig_autocast("cpu", *a, **kw)
        return _orig_autocast(device_type, *a, **kw)
    torch.amp.autocast = _safe_autocast

app_v2.init_models()
if not torch.cuda.is_available():
    for _m in (app_v2.model_bw, app_v2.model_joints, app_v2.model_coarse, app_v2.model_pose):
        if _m is not None:
            _m.float()
db = app_v2.DB()

# Run MIA v2 stages cleanly without Gradio UI
app_v2.prepare_input(cfg["mesh_path"], is_gs=False, opacity_threshold=0.0, db=db, export_temp=False)
app_v2.preprocess(db)
app_v2.infer(input_normal=True, db=db)

# Extract smoothed blend weights, joints, and rest pose
verts = db.verts
bw = db.bw.clone()
joints = db.joints.clone()
pose = db.pose.clone() if db.pose is not None else None

bw = app_v2.bw_post_process(
    bw,
    BONES_IDX_DICT,
    no_fingers=cfg["no_fingers"],
    verts=verts,
    faces=db.faces,
)

transform_inv = db.global_transform.inverse()
if pose is not None:
    pose_rot, _ = app_v2.pose_rot_to_global(
        pose,
        db.joints[..., :3],
        torch.tensor(app_v2.KINEMATIC_TREE.parent_indices),
    )
    pose_rot[..., 0, :, :] = torch.eye(4)
    pose_np = pose_rot.squeeze(0).cpu().numpy()
    T_mat = db.global_transform.get_matrix().transpose(-1, -2).squeeze(0).cpu().numpy()
    T_inv_mat = transform_inv.get_matrix().transpose(-1, -2).squeeze(0).cpu().numpy()
    pose_np = np.einsum("ij,kjl,lm->kim", T_inv_mat, pose_np, T_mat)
else:
    pose_np = None

verts_restored = transform_inv.transform_points(verts).squeeze(0).cpu().numpy()
joints_head = transform_inv.transform_points(joints[..., :3]).squeeze(0).cpu().numpy()
joints_tail = transform_inv.transform_points(joints[..., 3:]).squeeze(0).cpu().numpy()
bw_np = bw.squeeze(0).cpu().numpy()

mesh_copy = db.mesh.copy()
mesh_copy.vertices = verts_restored

data = dict(
    mesh=mesh_copy,
    gs=None,
    joints=joints_head,
    joints_tail=joints_tail,
    bw=bw_np,
    pose=pose_np,
    bones_idx_dict=dict(BONES_IDX_DICT),
    pose_ignore_list=app_v2.get_pose_ignore_list(cfg["rest_pose_type"], ["Fingers"] if cfg["no_fingers"] else None),
)

# 1. Export clean rigged rest-pose .blend (keep_raw=True preserves exact original orientation/scale)
# When reset_to_rest=False, pass pose=None so the sculpted A-pose mesh is NEVER warped into a T-pose!
rest_data = dict(data)
if not cfg["reset_to_rest"]:
    rest_data["pose"] = None
rest_blend = str(out_dir / "rigged_rest.blend")
blender_export_main(Namespace(
    input_path=rest_data,
    output_path=rest_blend,
    template_path=TEMPLATE_PATH,
    keep_raw=True,
    rest_path=str(out_dir / "rigged_rest.glb"),
    pose_local=False,
    reset_to_rest=cfg["reset_to_rest"],
    remove_fingers=cfg["no_fingers"],
    animation_path=None,
    retarget=False,
    inplace=True,
))

# 2. If Mixamo animation FBX provided, also export retargeted animated .blend
anim_blend = ""
if cfg["animation_fbx"] and Path(cfg["animation_fbx"]).is_file():
    anim_blend = str(out_dir / "rigged_animated.blend")
    blender_export_main(Namespace(
        input_path=data,
        output_path=anim_blend,
        template_path=TEMPLATE_PATH,
        keep_raw=True,
        rest_path=None,
        pose_local=False,
        reset_to_rest=cfg["reset_to_rest"],
        remove_fingers=cfg["no_fingers"],
        animation_path=cfg["animation_fbx"],
        retarget=cfg["retarget"],
        inplace=cfg["inplace"],
    ))

res = {
    "ok": True,
    "rest_blend": rest_blend,
    "rest_glb": str(out_dir / "rigged_rest.glb"),
    "anim_blend": anim_blend,
    "joints_count": int(joints_head.shape[0]),
    "verts_count": int(verts_restored.shape[0]),
    "wall_s": round(time.perf_counter() - t0, 2),
}
(out_dir / "_mia_result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
print("MIA_OK:", json.dumps(res), flush=True)
os._exit(0)
'''
    worker_py.write_text(worker_code, encoding="utf-8")
    env = dict(os.environ)
    env["CUDA_VISIBLE_DEVICES"] = "" if use_cpu else str(gpu_id)
    r = subprocess.run([str(py), str(worker_py), str(cfg_path)], capture_output=True, text=True, env=env, timeout=timeout_s)
    res_file = out / "_mia_result.json"
    if not res_file.exists():
        tail = "\n".join((r.stdout + "\n" + r.stderr).splitlines()[-35:])
        return {"ok": False, "error": f"MIA v2 failed (rc={r.returncode}):\n{tail}"}
    return json.loads(res_file.read_text(encoding="utf-8"))
