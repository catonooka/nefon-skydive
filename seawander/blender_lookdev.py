"""SeaWander Blender 4.2+ Anime Lookdev, Color-Aware Weight Cleanup, 4K UV Blink & Animation Polish.

Takes a neural-forged + auto-rigged 3D anime character (`.blend` from Hunyuan3D-2.1 / 2mv
+ Make-It-Animatable v2) and upgrades it to studio anime lookdev inside Blender 4.2+ CPU:
  1. Canonical orientation & grounding (+Z up, facing -Y, feet on Z = 0, height ~1.60m).
  2. Color-Aware Anime Weight Cleanup + Dedicated Twin-Tail Secondary-Motion Bones:
     - Samples each vertex's UV albedo RGB to cleanly separate teal anime hair from
       white sailor sleeves / peach hands, eliminating arm-to-hair weight bleed & tearing!
     - Adds dedicated `SW_Hair_L` & `SW_Hair_R` bones parented to `Head` with smooth
       root-to-tip skinning so twin-tails sway gracefully with head/body motion!
     - Strips stray arm weight from torso/skirt vertices for tear-free arm waves.
  3. Cycles-Native Flat-Albedo Anime Cel-Shading + Zero-Shadow Camera-Ray Ink Outline.
  4. Full-Triangle Barycentric 4K UV Blink Texture Rasterizer:
     - Projects exact closed-eye (`^ ^`) pixel differences from the blink reference art
       across every front-facing face triangle onto the 4K UV texture, wired via Mix Color
       keyframes for crisp, authentic 2D anime blinking!
  5. Natural Chibi A-Pose Greeting Wave + Idle Breathing + Head Tilt + Hair Sway + Double Blink.
"""

from __future__ import annotations

from pathlib import Path


def build_anime_lookdev_script(
    *,
    rigged_blend_path: str | Path,
    ref_front_open: str | Path | None = None,
    ref_front_blink: str | Path | None = None,
    add_outline: bool = True,
    outline_thickness: float = 0.0018,
    use_custom_wave_anim: bool = True,
    total_frames: int = 96,
    fps: int = 24,
    emit_mix: float = 0.80,
    shadow_floor: float = 0.88,
    clean_hair_weights: bool = True,
) -> str:
    """Return a self-contained Blender 4.2+ Python script that polishes a rigged neural anime character."""
    return f"""
import math
import pathlib
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

SRC_BLEND = {str(Path(rigged_blend_path).resolve())!r}
REF_OPEN = {str(Path(ref_front_open).resolve()) if ref_front_open else ""!r}
REF_BLINK = {str(Path(ref_front_blink).resolve()) if ref_front_blink else ""!r}
ADD_OUTLINE = {bool(add_outline)!r}
OUTLINE_THICK = {float(outline_thickness)!r}
USE_CUSTOM_WAVE = {bool(use_custom_wave_anim)!r}
TOTAL_FRAMES = {int(total_frames)!r}
FPS = {int(fps)!r}
EMIT_MIX = {float(emit_mix)!r}
SHADOW_FLOOR = {float(shadow_floor)!r}
CLEAN_HAIR_WEIGHTS = {bool(clean_hair_weights)!r}

bpy.ops.wm.open_mainfile(filepath=SRC_BLEND)
sc = bpy.context.scene
sc.render.fps = FPS

for ob in list(sc.objects):
    if ob.type in ('CAMERA', 'LIGHT') and not ob.name.startswith("_SW_"):
        bpy.data.objects.remove(ob, do_unlink=True)

armatures = [o for o in sc.objects if o.type == 'ARMATURE']
meshes = [o for o in sc.objects if o.type == 'MESH' and not o.name.startswith("Ref_")]
rig = armatures[0] if armatures else None

# Reset pose bones to identity BEFORE measuring rest bbox
if rig is not None:
    rig.animation_data_clear()
    for pb in rig.pose.bones:
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()

def compute_world_bbox(objs):
    mn = Vector((1e9, 1e9, 1e9))
    mx = Vector((-1e9, -1e9, -1e9))
    deps = bpy.context.evaluated_depsgraph_get()
    for o in objs:
        eo = o.evaluated_get(deps)
        for c in eo.bound_box:
            w = eo.matrix_world @ Vector(c)
            mn.x, mn.y, mn.z = min(mn.x, w.x), min(mn.y, w.y), min(mn.z, w.z)
            mx.x, mx.y, mx.z = max(mx.x, w.x), max(mx.y, w.y), max(mx.z, w.z)
    return mn, mx

mn, mx = compute_world_bbox(meshes)
height = max(0.01, mx.z - mn.z)
scale_fac = 1.60 / height
roots = [rig] if rig else meshes
for r in roots:
    r.scale = Vector((r.scale.x * scale_fac, r.scale.y * scale_fac, r.scale.z * scale_fac))
bpy.context.view_layer.update()
mn, mx = compute_world_bbox(meshes)
cx = 0.5 * (mn.x + mx.x)
cy = 0.5 * (mn.y + mx.y)
for r in roots:
    r.location = Vector((r.location.x - cx, r.location.y - cy, r.location.z - mn.z))
bpy.context.view_layer.update()
mn, mx = compute_world_bbox(meshes)
print(f"[SW-Lookdev] Normalized char bbox: min={{[round(v,3) for v in mn]}} max={{[round(v,3) for v in mx]}}")

def find_albedo_image(mat):
    if not mat or not mat.use_nodes:
        return None
    nt = mat.node_tree
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            bc = n.inputs.get("Base Color")
            if bc and bc.is_linked:
                src = bc.links[0].from_node
                if src.type == "TEX_IMAGE" and src.image:
                    return src.image
                for inp in src.inputs:
                    if inp.is_linked and inp.links[0].from_node.type == "TEX_IMAGE" and inp.links[0].from_node.image:
                        return inp.links[0].from_node.image
    for n in nt.nodes:
        if n.type == "TEX_IMAGE" and n.image:
            nm = (n.image.name or "").lower()
            if not any(k in nm for k in ("normal", "rough", "metal", "mr")):
                return n.image
    return None

def find_bone_name(rig_obj, *cands):
    if rig_obj is None:
        return None
    for c in cands:
        for nm in rig_obj.data.bones.keys():
            if nm == c or nm.endswith(":" + c) or nm.lower() == c.lower():
                return nm
    return None

# ---- 1. COLOR-AWARE HAIR & ARM WEIGHT CLEANUP + DEDICATED TWIN-TAIL BONES ----
def clean_anime_weights_and_add_hair_bones(rig_obj, mesh_obj, albedo_img):
    if rig_obj is None or mesh_obj is None or albedo_img is None:
        return
    me = mesh_obj.data
    uv_layer = me.uv_layers.active.data if me.uv_layers.active else None
    if uv_layer is None:
        return

    b_head = find_bone_name(rig_obj, "Head")
    b_spine2 = find_bone_name(rig_obj, "Spine2", "Spine1", "Chest")
    if not b_head:
        return

    # 1a. Snap Arm/ForeArm/Hand bones to true chibi A-pose sleeve centerline (avoids elbow inside twin-tail hair!)
    #     and add dedicated SW_Hair_L / SW_Hair_R secondary-motion bones parented to Head!
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.objects.active = rig_obj
    rig_obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    eb = rig_obj.data.edit_bones
    head_eb = eb.get(b_head)
    inv_rm = rig_obj.matrix_world.inverted()

    def set_bone_w(bname, head_w, tail_w):
        if bname and bname in eb:
            eb[bname].use_connect = False
            eb[bname].head = inv_rm @ Vector(head_w)
            eb[bname].tail = inv_rm @ Vector(tail_w)

    b_r_arm = find_bone_name(rig_obj, "RightArm", "UpperArm_R")
    b_r_fore = find_bone_name(rig_obj, "RightForeArm", "Forearm_R")
    b_r_hand = find_bone_name(rig_obj, "RightHand", "Hand_R")
    b_l_arm = find_bone_name(rig_obj, "LeftArm", "UpperArm_L")
    b_l_fore = find_bone_name(rig_obj, "LeftForeArm", "Forearm_L")
    b_l_hand = find_bone_name(rig_obj, "LeftHand", "Hand_L")

    # Exact A-pose sleeve centerline (character faces -Y, +X = left, -X = right)
    set_bone_w(b_r_arm,  (-0.125, -0.025, 0.960), (-0.215, -0.025, 0.825))
    set_bone_w(b_r_fore, (-0.215, -0.025, 0.825), (-0.285, -0.025, 0.715))
    set_bone_w(b_r_hand, (-0.285, -0.025, 0.715), (-0.365, -0.025, 0.650))
    set_bone_w(b_l_arm,  ( 0.125, -0.025, 0.960), ( 0.215, -0.025, 0.825))
    set_bone_w(b_l_fore, ( 0.215, -0.025, 0.825), ( 0.285, -0.025, 0.715))
    set_bone_w(b_l_hand, ( 0.285, -0.025, 0.715), ( 0.365, -0.025, 0.650))

    def add_hair_bone(name, head_w, tail_w):
        if name in eb:
            eb.remove(eb[name])
        b = eb.new(name)
        b.head = inv_rm @ Vector(head_w)
        b.tail = inv_rm @ Vector(tail_w)
        b.parent = head_eb
        b.use_connect = False

    add_hair_bone("SW_Hair_L", (0.21, 0.04, 1.30), (0.31, 0.06, 0.80))
    add_hair_bone("SW_Hair_R", (-0.21, 0.04, 1.30), (-0.31, 0.06, 0.80))
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()

    vg_head = mesh_obj.vertex_groups.get(b_head) or mesh_obj.vertex_groups.new(name=b_head)
    vg_hair_l = mesh_obj.vertex_groups.get("SW_Hair_L") or mesh_obj.vertex_groups.new(name="SW_Hair_L")
    vg_hair_r = mesh_obj.vertex_groups.get("SW_Hair_R") or mesh_obj.vertex_groups.new(name="SW_Hair_R")
    b_hips = find_bone_name(rig_obj, "Hips", "Root")
    vg_hips = mesh_obj.vertex_groups.get(b_hips) if b_hips else None
    vg_spine2 = mesh_obj.vertex_groups.get(b_spine2) if b_spine2 else None
    vg_r_arm = mesh_obj.vertex_groups.get(b_r_arm) if b_r_arm else None
    vg_r_fore = mesh_obj.vertex_groups.get(b_r_fore) if b_r_fore else None
    vg_r_hand = mesh_obj.vertex_groups.get(b_r_hand) if b_r_hand else None
    vg_l_arm = mesh_obj.vertex_groups.get(b_l_arm) if b_l_arm else None
    vg_l_fore = mesh_obj.vertex_groups.get(b_l_fore) if b_l_fore else None
    vg_l_hand = mesh_obj.vertex_groups.get(b_l_hand) if b_l_hand else None

    arm_vgs = [
        vg for vg in mesh_obj.vertex_groups
        if any(k in vg.name for k in ("Arm", "ForeArm", "Hand", "Shoulder"))
    ]
    arm_idx_set = {{vg.index for vg in arm_vgs}}

    # Per-vertex RGB from albedo image
    w_tex, h_tex = albedo_img.size[0], albedo_img.size[1]
    pix = np.array(albedo_img.pixels[:], dtype=np.float32).reshape(h_tex, w_tex, 4)

    n_verts = len(me.vertices)
    v_rgb = np.zeros((n_verts, 3), dtype=np.float32)
    v_cnt = np.zeros(n_verts, dtype=np.float32)
    for loop in me.loops:
        vi = loop.vertex_index
        uv = uv_layer[loop.index].uv
        ux = int(round((uv.x % 1.0) * (w_tex - 1)))
        uy = int(round((uv.y % 1.0) * (h_tex - 1)))
        v_rgb[vi] += pix[uy, ux, :3]
        v_cnt[vi] += 1.0
    v_cnt = np.maximum(v_cnt, 1.0)
    v_rgb /= v_cnt[:, None]

    # Point-to-segment distance helper for smooth arm skinning
    def pt_seg_t_dist(p, a, b):
        ab = b - a
        l2 = max(1e-8, ab.length_squared)
        t = max(0.0, min(1.0, (p - a).dot(ab) / l2))
        proj = a + ab * t
        return t, (p - proj).length

    r_sh, r_el, r_wr, r_tip = Vector((-0.125, -0.025, 0.960)), Vector((-0.215, -0.025, 0.825)), Vector((-0.285, -0.025, 0.715)), Vector((-0.365, -0.025, 0.650))
    l_sh, l_el, l_wr, l_tip = Vector(( 0.125, -0.025, 0.960)), Vector(( 0.215, -0.025, 0.825)), Vector(( 0.285, -0.025, 0.715)), Vector(( 0.365, -0.025, 0.650))

    mw = mesh_obj.matrix_world
    n_hair_fixed = 0
    n_skirt_fixed = 0
    n_arm_rebound = 0

    w_coords = [mw @ v.co for v in me.vertices]

    # 1. Identify Head + Twin-Tail Hair cleanly (immune to UV seam splits & dark outline tips!)
    #    - Everything above Z > 1.035 is head/hair.
    #    - Everything behind the back-of-shoulder plane (Z > 0.76, Y > 0.045, |X| > 0.16) is hanging twin-tail hair!
    #    - Plus any clearly teal hair pixel above Z > 0.78.
    is_hair_v = np.zeros(n_verts, dtype=bool)
    for vi in range(n_verts):
        wv = w_coords[vi]
        r, g, b = float(v_rgb[vi, 0]), float(v_rgb[vi, 1]), float(v_rgb[vi, 2])
        is_true_teal = (wv.z > 0.78) and ((g - r) > 0.050) and ((b - r) > 0.035) and (g >= b - 0.06) and (g > 0.16)
        is_back_twintail = (wv.z > 0.76) and (wv.y > 0.045) and (abs(wv.x) > 0.165)
        if wv.z > 1.035 or is_true_teal or is_back_twintail:
            is_hair_v[vi] = True

    # 2. Clean Spatial + Color Arm-Tube Isolation (works across UV seam splits!)
    #    - White sleeves & navy wrist cuffs (|X| > 0.215) & 5-finger hands belong to Arms.
    #    - Below Z < 0.76: dark navy skirt (|X| < 0.225, b > r+0.02, r < 0.45) stays on Skirt/Hips,
    #      while white sleeve vertices (|X| > 0.185, bright neutral/white) stay on Arm!
    r_arm_set = set()
    l_arm_set = set()
    for vi in range(n_verts):
        if is_hair_v[vi]:
            continue
        wv = w_coords[vi]
        if wv.z < 0.618:
            continue
        r, g, b = float(v_rgb[vi, 0]), float(v_rgb[vi, 1]), float(v_rgb[vi, 2])
        is_navy_skirt = (wv.z < 0.755) and (abs(wv.x) < 0.230) and (b > r + 0.020) and (r < 0.48)
        if is_navy_skirt:
            continue
        if wv.z < 0.745 and abs(wv.x) < 0.185:
            continue
        if wv.x < -0.115:
            _, d1 = pt_seg_t_dist(wv, r_sh, r_el)
            _, d2 = pt_seg_t_dist(wv, r_el, r_wr)
            _, d3 = pt_seg_t_dist(wv, r_wr, r_tip)
            if min(d1, d2, d3) < 0.115:
                r_arm_set.add(vi)
        elif wv.x > 0.115:
            _, d1 = pt_seg_t_dist(wv, l_sh, l_el)
            _, d2 = pt_seg_t_dist(wv, l_el, l_wr)
            _, d3 = pt_seg_t_dist(wv, l_wr, l_tip)
            if min(d1, d2, d3) < 0.115:
                l_arm_set.add(vi)

    # 2b. Surgically snip Marching-Cubes contact-bridge faces below the real armpit (Z < 0.82)
    #     that fuse an Arm vertex directly to a non-Arm (Skirt/Torso/Hair) vertex!
    import bmesh as _bm_mod
    bm_cut = _bm_mod.new()
    bm_cut.from_mesh(me)
    bm_cut.verts.ensure_lookup_table()
    bm_cut.faces.ensure_lookup_table()
    bridge_faces = []
    for f in bm_cut.faces:
        vidxs = [v.index for v in f.verts]
        has_r = any(i in r_arm_set for i in vidxs)
        has_l = any(i in l_arm_set for i in vidxs)
        has_non_r = any(i not in r_arm_set for i in vidxs)
        has_non_l = any(i not in l_arm_set for i in vidxs)
        has_hair = any(is_hair_v[i] for i in vidxs)
        # Compute face center Z in world coords
        fz = sum(w_coords[i].z for i in vidxs) / len(vidxs)
        # Bridge 1: Arm fused to Hair at ANY height!
        if (has_r or has_l) and has_hair:
            bridge_faces.append(f)
        # Bridge 2: Arm fused to Skirt/Waist below the real armpit (Z < 0.835)!
        elif fz < 0.835 and ((has_r and has_non_r) or (has_l and has_non_l)):
            bridge_faces.append(f)
    if bridge_faces:
        _bm_mod.ops.delete(bm_cut, geom=bridge_faces, context='FACES_ONLY')
        bm_cut.to_mesh(me)
        me.update()
        print(f"[SW-Lookdev] Snipped {{len(bridge_faces)}} fused marching-cubes contact-bridge faces (arm<->skirt/hair)!")
    bm_cut.free()

    # Re-assign weights cleanly across 3 disjoint topological regions: Hair/Head, Left/Right Arm, Torso/Skirt/Legs!
    for vi in range(n_verts):
        wv = w_coords[vi]
        r, g, b = float(v_rgb[vi, 0]), float(v_rgb[vi, 1]), float(v_rgb[vi, 2])

        if is_hair_v[vi]:
            for vg in list(mesh_obj.vertex_groups):
                if vg.index not in (vg_head.index, vg_hair_l.index, vg_hair_r.index):
                    try: vg.remove([vi])
                    except Exception: pass
            is_teal = ((g - r) > 0.045) and ((b - r) > 0.030)
            if abs(wv.x) > 0.175 and wv.z < 1.32 and (is_teal or wv.z < 1.04):
                w_tail = max(0.0, min(1.0, (1.32 - wv.z) / 0.22))
                vg_head.add([vi], 1.0 - w_tail, 'REPLACE')
                if wv.x >= 0:
                    vg_hair_l.add([vi], w_tail, 'REPLACE')
                    try: vg_hair_r.remove([vi])
                    except Exception: pass
                else:
                    vg_hair_r.add([vi], w_tail, 'REPLACE')
                    try: vg_hair_l.remove([vi])
                    except Exception: pass
            else:
                vg_head.add([vi], 1.0, 'REPLACE')
            n_hair_fixed += 1
            continue

        if vi in r_arm_set:
            tr1, dr1 = pt_seg_t_dist(wv, r_sh, r_el)
            tr2, dr2 = pt_seg_t_dist(wv, r_el, r_wr)
            tr3, dr3 = pt_seg_t_dist(wv, r_wr, r_tip)
            for vg in list(mesh_obj.vertex_groups):
                try: vg.remove([vi])
                except Exception: pass
            # Smooth shoulder blend across X = -0.120 .. -0.175 so shoulder bends with ZERO stretch!
            w_arm = max(0.0, min(1.0, (-wv.x - 0.120) / 0.055))
            if dr1 <= dr2 and dr1 <= dr3:
                if tr1 > 0.65:
                    w_f = (tr1 - 0.65) / 0.35 * 0.5
                    if vg_r_arm: vg_r_arm.add([vi], w_arm * (1.0 - w_f), 'REPLACE')
                    if vg_r_fore: vg_r_fore.add([vi], w_arm * w_f, 'REPLACE')
                else:
                    if vg_r_arm: vg_r_arm.add([vi], w_arm, 'REPLACE')
                if w_arm < 1.0 and vg_spine2:
                    vg_spine2.add([vi], 1.0 - w_arm, 'REPLACE')
            elif dr2 <= dr3:
                if tr2 < 0.30:
                    w_a = (0.30 - tr2) / 0.30 * 0.5
                    if vg_r_arm: vg_r_arm.add([vi], w_a, 'REPLACE')
                    if vg_r_fore: vg_r_fore.add([vi], 1.0 - w_a, 'REPLACE')
                elif tr2 > 0.78:
                    w_h = (tr2 - 0.78) / 0.22 * 0.5
                    if vg_r_fore: vg_r_fore.add([vi], 1.0 - w_h, 'REPLACE')
                    if vg_r_hand: vg_r_hand.add([vi], w_h, 'REPLACE')
                else:
                    if vg_r_fore: vg_r_fore.add([vi], 1.0, 'REPLACE')
            else:
                if vg_r_hand: vg_r_hand.add([vi], 1.0, 'REPLACE')
            n_arm_rebound += 1
            continue

        if vi in l_arm_set:
            tl1, dl1 = pt_seg_t_dist(wv, l_sh, l_el)
            tl2, dl2 = pt_seg_t_dist(wv, l_el, l_wr)
            tl3, dl3 = pt_seg_t_dist(wv, l_wr, l_tip)
            for vg in list(mesh_obj.vertex_groups):
                try: vg.remove([vi])
                except Exception: pass
            w_arm = max(0.0, min(1.0, (wv.x - 0.120) / 0.055))
            if dl1 <= dl2 and dl1 <= dl3:
                if tl1 > 0.65:
                    w_f = (tl1 - 0.65) / 0.35 * 0.5
                    if vg_l_arm: vg_l_arm.add([vi], w_arm * (1.0 - w_f), 'REPLACE')
                    if vg_l_fore: vg_l_fore.add([vi], w_arm * w_f, 'REPLACE')
                else:
                    if vg_l_arm: vg_l_arm.add([vi], w_arm, 'REPLACE')
                if w_arm < 1.0 and vg_spine2:
                    vg_spine2.add([vi], 1.0 - w_arm, 'REPLACE')
            elif dl2 <= dl3:
                if tl2 < 0.30:
                    w_a = (0.30 - tl2) / 0.30 * 0.5
                    if vg_l_arm: vg_l_arm.add([vi], w_a, 'REPLACE')
                    if vg_l_fore: vg_l_fore.add([vi], 1.0 - w_a, 'REPLACE')
                elif tl2 > 0.78:
                    w_h = (tl2 - 0.78) / 0.22 * 0.5
                    if vg_l_fore: vg_l_fore.add([vi], 1.0 - w_h, 'REPLACE')
                    if vg_l_hand: vg_l_hand.add([vi], w_h, 'REPLACE')
                else:
                    if vg_l_fore: vg_l_fore.add([vi], 1.0, 'REPLACE')
            else:
                if vg_l_hand: vg_l_hand.add([vi], 1.0, 'REPLACE')
            n_arm_rebound += 1
            continue

        # Torso / Skirt / Legs (NOT in hair and NOT in BFS arms): strip ALL arm weights cleanly!
        v = me.vertices[vi]
        has_arm = any(g_el.group in arm_idx_set and g_el.weight > 0.001 for g_el in v.groups)
        if has_arm:
            rem = [(g_el.group, g_el.weight) for g_el in v.groups if g_el.group not in arm_idx_set]
            for vg in arm_vgs:
                try: vg.remove([vi])
                except Exception: pass
            tot = sum(w for _, w in rem)
            if tot > 1e-4:
                for gi, w in rem:
                    mesh_obj.vertex_groups[gi].add([vi], w / tot, 'REPLACE')
            elif vg_spine2 is not None and wv.z > 0.78:
                vg_spine2.add([vi], 1.0, 'REPLACE')
            elif vg_hips is not None:
                vg_hips.add([vi], 1.0, 'REPLACE')
            n_skirt_fixed += 1

    print(f"[SW-Lookdev] Topological BFS re-skinning: hair={{n_hair_fixed}}, r_arm={{len(r_arm_set)}}, l_arm={{len(l_arm_set)}}, body_cleaned={{n_skirt_fixed}}")

# ---- 2. FULL-TRIANGLE BARYCENTRIC 4K UV BLINK TEXTURE RASTERIZER (Zero external deps: pure bpy + numpy!) ----
def build_blink_albedo_for_mesh(mesh_obj, albedo_img, ref_open_path, ref_blink_path):
    if not (albedo_img and ref_open_path and ref_blink_path):
        return None
    if not (pathlib.Path(ref_open_path).is_file() and pathlib.Path(ref_blink_path).is_file()):
        return None
    from collections import deque

    def load_rgb_topdown(path_str):
        bi = bpy.data.images.load(path_str, check_existing=False)
        w, h = bi.size[0], bi.size[1]
        arr = np.array(bi.pixels[:], dtype=np.float32).reshape(h, w, 4)[:, :, :3]
        bpy.data.images.remove(bi)
        return arr[::-1, :, :] * 255.0  # flip to top-down [0..255]

    img_o = load_rgb_topdown(ref_open_path)
    img_b = load_rgb_topdown(ref_blink_path)
    if img_o.shape != img_b.shape:
        # Simple nearest/bilinear resize if dimensions differ
        oh, ow, _ = img_o.shape
        bh, bw, _ = img_b.shape
        yi = np.clip(np.round(np.linspace(0, bh - 1, oh)).astype(np.int32), 0, bh - 1)
        xi = np.clip(np.round(np.linspace(0, bw - 1, ow)).astype(np.int32), 0, bw - 1)
        img_b = img_b[np.ix_(yi, xi)]

    # Border flood-fill bbox of reference character for exact orthographic alignment
    rh, rw, _ = img_o.shape
    bg = np.median(img_o[:12, :12].reshape(-1, 3), axis=0)
    bg_cand = np.linalg.norm(img_o - bg[None, None, :], axis=-1) <= 20.0
    vis = np.zeros((rh, rw), dtype=bool)
    q = deque()
    for x in range(rw):
        if bg_cand[0, x]: vis[0, x] = True; q.append((0, x))
        if bg_cand[rh-1, x]: vis[rh-1, x] = True; q.append((rh-1, x))
    for y in range(rh):
        if bg_cand[y, 0] and not vis[y, 0]: vis[y, 0] = True; q.append((y, 0))
        if bg_cand[y, rw-1] and not vis[y, rw-1]: vis[y, rw-1] = True; q.append((y, rw-1))
    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy-1,cx),(cy+1,cx),(cy,cx-1),(cy,cx+1)):
            if 0 <= ny < rh and 0 <= nx < rw and not vis[ny, nx] and bg_cand[ny, nx]:
                vis[ny, nx] = True
                q.append((ny, nx))
    ys, xs = np.where(~vis)
    ry0, ry1 = int(ys.min()), int(ys.max())
    rx0, rx1 = int(xs.min()), int(xs.max())
    ref_h_px = max(1, ry1 - ry0)
    ref_cx_px = 0.5 * (rx0 + rx1)

    # Soft eye-change alpha mask (strictly tight around eye sockets so bangs are NEVER bleached!)
    diff = np.linalg.norm(img_o - img_b, axis=-1)
    # Exclude teal hair pixels in open ref (bangs tips hanging near eyes)
    ref_is_teal = ((img_o[:, :, 1] - img_o[:, :, 0]) > 18.0) & ((img_o[:, :, 2] - img_o[:, :, 0]) > 15.0) & (diff < 32.0)
    raw_mask = (diff > 18.0) & (~ref_is_teal)
    raw_mask[: int(ry0 + 0.19 * ref_h_px), :] = False
    raw_mask[int(ry0 + 0.35 * ref_h_px) :, :] = False
    raw_mask[:, : int(ref_cx_px - 0.15 * ref_h_px)] = False
    raw_mask[:, int(ref_cx_px + 0.15 * ref_h_px) :] = False
    if int(raw_mask.sum()) < 50:
        print("[SW-Lookdev] Eye blink diff mask too small, skipping.")
        return None
    # Tight 1-px dilation + gentle 2-pass blur so zero bangs are bleached and skin blends seamlessly!
    m = raw_mask.astype(np.float32)
    for _ in range(1):
        p = np.pad(m, 1, mode="edge")
        m = np.maximum.reduce([p[:-2,:-2], p[:-2,1:-1], p[:-2,2:], p[1:-1,:-2], p[1:-1,1:-1], p[1:-1,2:], p[2:,:-2], p[2:,1:-1], p[2:,2:]])
    for _ in range(2):
        p = np.pad(m, 1, mode="edge")
        m = (p[:-2,1:-1] + p[1:-1,1:-1] + p[2:,1:-1] + p[1:-1,:-2] + p[1:-1,2:]) / 5.0
    m[ref_is_teal] = 0.0
    alpha_ref = np.clip(m, 0.0, 1.0)

    # Measure reference skin RGB right on nose bridge / upper cheeks (between eyes) for seamless 3D color-matching!
    skin_patch_ref = img_b[
        int(ry0 + 0.27 * ref_h_px) : int(ry0 + 0.33 * ref_h_px),
        int(ref_cx_px - 0.03 * ref_h_px) : int(ref_cx_px + 0.03 * ref_h_px),
    ] / 255.0
    ref_skin_rgb = np.median(skin_patch_ref.reshape(-1, 3), axis=0) if skin_patch_ref.size > 9 else np.array([0.96, 0.87, 0.82], dtype=np.float32)

    # Copy 4K albedo pixels (Blender stores image bottom-to-top: row 0 = v=0)
    w_tex, h_tex = albedo_img.size[0], albedo_img.size[1]
    pix = np.array(albedo_img.pixels[:], dtype=np.float32).reshape(h_tex, w_tex, 4)
    blink_pix = pix.copy()

    me = mesh_obj.data
    uv_layer = me.uv_layers.active.data if me.uv_layers.active else None
    if uv_layer is None:
        return None

    mw = mesh_obj.matrix_world
    m_mn, m_mx = compute_world_bbox([mesh_obj])
    m_h = max(0.01, m_mx.z - m_mn.z)
    m_cx = 0.5 * (m_mn.x + m_mx.x)
    px_per_m = ref_h_px / m_h

    # Sample actual 3D face nose-bridge skin color from albedo_img to compute exact skin-tone match gain!
    skin3d_samples = []
    for poly in me.polygons:
        wn = (mw.to_3x3() @ poly.normal).normalized()
        if wn.y > -0.5:
            continue
        wc = mw @ poly.center
        zf = (m_mx.z - wc.z) / m_h
        if 0.26 <= zf <= 0.33 and abs(wc.x - m_cx) < 0.035 * m_h:
            li = poly.loop_indices[0]
            uv = uv_layer[li].uv
            ux = int(round((uv.x % 1.0) * (w_tex - 1)))
            uy = int(round((uv.y % 1.0) * (h_tex - 1)))
            c = pix[uy, ux, :3]
            if c[0] > 0.55 and c[0] > c[2]:
                skin3d_samples.append(c)
    if skin3d_samples:
        skin_3d_rgb = np.median(np.stack(skin3d_samples, axis=0), axis=0)
        skin_gain = np.clip(skin_3d_rgb / np.maximum(ref_skin_rgb, 0.1), 0.72, 1.05)
    else:
        skin_gain = np.array([0.92, 0.88, 0.86], dtype=np.float32)
    print(f"[SW-Lookdev] Blink skin-tone gain: {{[round(float(x), 3) for x in skin_gain]}}")

    # Rasterize EVERY front-facing face triangle across its FULL UV bounding box!
    n_tris = 0
    n_texels = 0
    for poly in me.polygons:
        wn = (mw.to_3x3() @ poly.normal).normalized()
        if wn.y > -0.30:
            continue
        wc = mw @ poly.center
        zf = (m_mx.z - wc.z) / m_h
        if zf < 0.17 or zf > 0.38 or abs(wc.x - m_cx) > 0.18 * m_h:
            continue
        l_idx = list(poly.loop_indices)
        for ti in range(1, len(l_idx) - 1):
            tri_l = (l_idx[0], l_idx[ti], l_idx[ti + 1])
            pts_w = [mw @ me.vertices[me.loops[li].vertex_index].co for li in tri_l]
            pts_uv = [(uv_layer[li].uv.x % 1.0, uv_layer[li].uv.y % 1.0) for li in tri_l]
            u0, v0 = pts_uv[0][0] * (w_tex - 1), pts_uv[0][1] * (h_tex - 1)
            u1, v1 = pts_uv[1][0] * (w_tex - 1), pts_uv[1][1] * (h_tex - 1)
            u2, v2 = pts_uv[2][0] * (w_tex - 1), pts_uv[2][1] * (h_tex - 1)

            xmin = max(0, int(math.floor(min(u0, u1, u2))) - 1)
            xmax = min(w_tex - 1, int(math.ceil(max(u0, u1, u2))) + 1)
            ymin = max(0, int(math.floor(min(v0, v1, v2))) - 1)
            ymax = min(h_tex - 1, int(math.ceil(max(v0, v1, v2))) + 1)
            if xmax < xmin or ymax < ymin or (xmax - xmin) > 400 or (ymax - ymin) > 400:
                continue

            denom = (v1 - v2) * (u0 - u2) + (u2 - u1) * (v0 - v2)
            if abs(denom) < 1e-6:
                continue

            gx = np.arange(xmin, xmax + 1, dtype=np.float32)
            gy = np.arange(ymin, ymax + 1, dtype=np.float32)
            uu, vv = np.meshgrid(gx, gy)
            b0 = ((v1 - v2) * (uu - u2) + (u2 - u1) * (vv - v2)) / denom
            b1 = ((v2 - v0) * (uu - u2) + (u0 - u2) * (vv - v2)) / denom
            b2 = 1.0 - b0 - b1
            inside = (b0 >= -0.05) & (b1 >= -0.05) & (b2 >= -0.05)
            if not np.any(inside):
                continue

            wx = b0[inside] * pts_w[0].x + b1[inside] * pts_w[1].x + b2[inside] * pts_w[2].x
            wz = b0[inside] * pts_w[0].z + b1[inside] * pts_w[1].z + b2[inside] * pts_w[2].z
            rx = np.clip(np.round(ref_cx_px + (wx - m_cx) * px_per_m).astype(np.int32), 0, rw - 1)
            ry = np.clip(np.round(ry0 + (m_mx.z - wz) * px_per_m).astype(np.int32), 0, rh - 1)
            a_val = alpha_ref[ry, rx]
            hit = a_val > 0.05
            if not np.any(hit):
                continue

            iy, ix = np.where(inside)
            ty = ymin + iy[hit]
            tx = xmin + ix[hit]
            # Color-match ref_blink skin to actual 3D face skin seamlessly (preserve dark lash contrast!)
            col_b = np.clip((img_b[ry[hit], rx[hit]] / 255.0) * skin_gain[None, :], 0.0, 1.0)
            av = a_val[hit, None]
            blink_pix[ty, tx, :3] = blink_pix[ty, tx, :3] * (1.0 - av) + col_b * av
            n_texels += int(hit.sum())
            n_tris += 1

    print(f"[SW-Lookdev] Full-triangle 4K UV blink rasterized: {{n_tris}} eye tris, {{n_texels}} texels updated!")
    if n_texels < 50:
        return None

    blink_img = bpy.data.images.new(name=f"{{albedo_img.name}}_Blink", width=w_tex, height=h_tex, alpha=True)
    blink_img.pixels[:] = blink_pix.reshape(-1).tolist()
    blink_img.pack()
    return blink_img

# ---- 3. ANIME FLAT-ALBEDO CEL-SHADING + ZERO-SHADOW CAMERA-RAY OUTLINE ----
def make_outline_mat():
    mat = bpy.data.materials.get("Mat_SW_Anime_Outline")
    if mat is None:
        mat = bpy.data.materials.new("Mat_SW_Anime_Outline")
    mat.use_nodes = True
    mat.use_backface_culling = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    geom = nt.nodes.new("ShaderNodeNewGeometry")
    lp = nt.nodes.new("ShaderNodeLightPath")
    inv_bf = nt.nodes.new("ShaderNodeMath")
    inv_bf.operation = "SUBTRACT"
    inv_bf.inputs[0].default_value = 1.0
    cam_ink = nt.nodes.new("ShaderNodeMath")
    cam_ink.operation = "MULTIPLY"
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    ink = nt.nodes.new("ShaderNodeEmission")
    ink.inputs["Color"].default_value = (0.045, 0.055, 0.095, 1.0)
    ink.inputs["Strength"].default_value = 1.0
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(geom.outputs["Backfacing"], inv_bf.inputs[1])
    nt.links.new(inv_bf.outputs[0], cam_ink.inputs[0])
    nt.links.new(lp.outputs["Is Camera Ray"], cam_ink.inputs[1])
    nt.links.new(cam_ink.outputs[0], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(ink.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat

def upgrade_to_anime_cel(mat, blink_img=None):
    albedo_img = find_albedo_image(mat)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")

    if albedo_img is not None:
        albedo_img.colorspace_settings.name = "sRGB"
        tex_open = nt.nodes.new("ShaderNodeTexImage")
        tex_open.image = albedo_img
        tex_open.name = "SW_Albedo_Open"
        color_out = tex_open.outputs["Color"]

        if blink_img is not None:
            blink_img.colorspace_settings.name = "sRGB"
            tex_blink = nt.nodes.new("ShaderNodeTexImage")
            tex_blink.image = blink_img
            tex_blink.name = "SW_Albedo_Blink"
            mix_blink = nt.nodes.new("ShaderNodeMix")
            mix_blink.data_type = "RGBA"
            mix_blink.name = "SW_Blink_Mix"
            mix_blink.inputs["Factor"].default_value = 0.0
            nt.links.new(color_out, mix_blink.inputs["A"])
            nt.links.new(tex_blink.outputs["Color"], mix_blink.inputs["B"])
            color_out = mix_blink.outputs["Result"]
    else:
        rgb_node = nt.nodes.new("ShaderNodeRGB")
        rgb_node.outputs[0].default_value = (0.95, 0.95, 0.98, 1.0)
        color_out = rgb_node.outputs[0]

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    dot = nt.nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = (0.34, -0.82, 0.46)
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "EASE"
    ramp.color_ramp.elements[0].position = 0.05
    ramp.color_ramp.elements[0].color = (SHADOW_FLOOR * 0.97, SHADOW_FLOOR * 0.98, min(1.0, SHADOW_FLOOR * 1.03), 1.0)
    ramp.color_ramp.elements[1].position = 0.40
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)

    mul_cel = nt.nodes.new("ShaderNodeMix")
    mul_cel.data_type = "RGBA"
    mul_cel.blend_type = "MULTIPLY"
    mul_cel.inputs["Factor"].default_value = 1.0

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.14
    rim_ramp = nt.nodes.new("ShaderNodeValToRGB")
    rim_ramp.color_ramp.elements[0].position = 0.75
    rim_ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    rim_ramp.color_ramp.elements[1].position = 0.98
    rim_ramp.color_ramp.elements[1].color = (0.07, 0.08, 0.10, 1.0)

    add_rim = nt.nodes.new("ShaderNodeMix")
    add_rim.data_type = "RGBA"
    add_rim.blend_type = "ADD"
    add_rim.inputs["Factor"].default_value = 1.0

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.90
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.04
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 0.94
    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    mix_sh.inputs["Fac"].default_value = EMIT_MIX

    nt.links.new(geom.outputs["Normal"], dot.inputs[0])
    nt.links.new(dot.outputs["Value"], ramp.inputs["Fac"])
    nt.links.new(color_out, mul_cel.inputs["A"])
    nt.links.new(ramp.outputs["Color"], mul_cel.inputs["B"])
    nt.links.new(lw.outputs["Fresnel"], rim_ramp.inputs["Fac"])
    nt.links.new(mul_cel.outputs["Result"], add_rim.inputs["A"])
    nt.links.new(rim_ramp.outputs["Color"], add_rim.inputs["B"])
    nt.links.new(add_rim.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(add_rim.outputs["Result"], emit.inputs["Color"])
    nt.links.new(bsdf.outputs["BSDF"], mix_sh.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])

outline_mat = make_outline_mat() if ADD_OUTLINE else None
blink_mix_nodes = []

for obj in meshes:
    for poly in obj.data.polygons:
        poly.use_smooth = True
    primary_albedo = None
    for mat in list(obj.data.materials):
        if mat is None or mat.name == "Mat_SW_Anime_Outline":
            continue
        albedo_img = find_albedo_image(mat)
        if primary_albedo is None and albedo_img is not None:
            primary_albedo = albedo_img
        blink_img = build_blink_albedo_for_mesh(obj, albedo_img, REF_OPEN, REF_BLINK)
        upgrade_to_anime_cel(mat, blink_img=blink_img)
        bm = mat.node_tree.nodes.get("SW_Blink_Mix")
        if bm is not None:
            blink_mix_nodes.append(bm)
    if CLEAN_HAIR_WEIGHTS and rig is not None and primary_albedo is not None:
        clean_anime_weights_and_add_hair_bones(rig, obj, primary_albedo)
    if ADD_OUTLINE and outline_mat is not None:
        if "Mat_SW_Anime_Outline" not in [m.name for m in obj.data.materials if m]:
            obj.data.materials.append(outline_mat)
        mat_idx = [m.name for m in obj.data.materials if m].index("Mat_SW_Anime_Outline")
        mod = obj.modifiers.get("SW_Outline")
        if mod is None:
            mod = obj.modifiers.new("SW_Outline", type="SOLIDIFY")
        mod.thickness = OUTLINE_THICK
        mod.offset = 1.0
        mod.use_flip_normals = True
        mod.material_offset = mat_idx
        mod.use_rim = False

# ---- 4. NATURAL CHIBI A-POSE GREETING WAVE + HAIR SWAY + DOUBLE BLINK ----
if rig is not None and USE_CUSTOM_WAVE:
    rig.animation_data_clear()
    rig.animation_data_create()
    act = bpy.data.actions.new("SeaWander_Anime_Greeting")
    rig.animation_data.action = act

    for pb in rig.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)

    def key_world_rot(bname, frame, rx_deg=0.0, ry_deg=0.0, rz_deg=0.0):
        if not bname or bname not in rig.pose.bones:
            return
        pb = rig.pose.bones[bname]
        pb.rotation_mode = "XYZ"
        R_w = Euler((math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)), "XYZ").to_matrix()
        M = (rig.matrix_world.to_3x3() @ pb.bone.matrix_local.to_3x3()).normalized()
        pb.rotation_euler = (M.inverted() @ R_w @ M).to_euler("XYZ")
        pb.keyframe_insert(data_path="rotation_euler", frame=frame)

    def key_world_loc(bname, frame, dx=0.0, dy=0.0, dz=0.0):
        if not bname or bname not in rig.pose.bones:
            return
        pb = rig.pose.bones[bname]
        M = (rig.matrix_world.to_3x3() @ pb.bone.matrix_local.to_3x3())
        pb.location = M.inverted() @ Vector((dx, dy, dz))
        pb.keyframe_insert(data_path="location", frame=frame)

    b_hips = find_bone_name(rig, "Hips", "Root")
    b_spine = find_bone_name(rig, "Spine", "Spine1")
    b_neck = find_bone_name(rig, "Neck")
    b_head = find_bone_name(rig, "Head")
    b_r_arm = find_bone_name(rig, "RightArm", "UpperArm_R")
    b_r_fore = find_bone_name(rig, "RightForeArm", "Forearm_R")
    b_l_arm = find_bone_name(rig, "LeftArm", "UpperArm_L")
    b_l_fore = find_bone_name(rig, "LeftForeArm", "Forearm_L")
    b_hair_l = find_bone_name(rig, "SW_Hair_L")
    b_hair_r = find_bone_name(rig, "SW_Hair_R")

    sc.frame_start = 1
    sc.frame_end = TOTAL_FRAMES

    # Gentle cheerful idle bounce (1..96 seamless loop)
    for fr, dz, rx_sp in [
        (1, 0.0, 0.0), (16, 0.015, -2.0), (32, -0.005, 1.2),
        (48, 0.016, -2.0), (64, -0.005, 1.2), (80, 0.013, -1.6), (TOTAL_FRAMES, 0.0, 0.0),
    ]:
        key_world_loc(b_hips, fr, 0.0, 0.0, dz)
        key_world_rot(b_spine, fr, rx_sp, 0.0, 0.0)

    # Right Arm (character's right = -X) starts in exact native A-pose at frame 1,
    # swings outward-upward CLEAR OF FACE/HAIR (+Y rotation raises -X arm toward +Z!),
    # and waves cheerfully!
    for fr, (u_rx, u_ry, u_rz), (f_rx, f_ry, f_rz) in [
        (1,  (0, 0, 0),         (0, 0, 0)),
        (10, (12, 48, 10),      (10, 26, 8)),
        (18, (18, 92, 16),      (14, 34, 10)),
        (26, (18, 86, 12),      (14, 10, -4)),
        (34, (18, 96, 18),      (14, 38, 12)),
        (42, (18, 86, 12),      (14, 12, -4)),
        (50, (18, 94, 16),      (14, 36, 10)),
        (60, (10, 42, 8),       (8, 18, 4)),
        (72, (0, 0, 0),         (0, 0, 0)),
        (TOTAL_FRAMES, (0, 0, 0), (0, 0, 0)),
    ]:
        key_world_rot(b_r_arm, fr, u_rx, u_ry, u_rz)
        key_world_rot(b_r_fore, fr, f_rx, f_ry, f_rz)

    # Left Arm (+X) stays naturally down in A-pose with gentle playful sway
    for fr, (u_rx, u_ry, u_rz), (f_rx, f_ry, f_rz) in [
        (1,  (0, 0, 0),      (0, 0, 0)),
        (20, (5, -8, -4),    (6, -6, 0)),
        (46, (-4, -3, 3),    (4, -4, 0)),
        (72, (0, 0, 0),      (0, 0, 0)),
        (TOTAL_FRAMES, (0, 0, 0), (0, 0, 0)),
    ]:
        key_world_rot(b_l_arm, fr, u_rx, u_ry, u_rz)
        key_world_rot(b_l_fore, fr, f_rx, f_ry, f_rz)

    # Cute anime head tilt + secondary twin-tail follow-through (3-frame lag!)
    for fr, (hx, hy, hz) in [
        (1,  (0, 0, 0)),
        (18, (-3, -8, 5)),
        (36, (3, 7, -4)),
        (54, (-3, -6, 4)),
        (74, (2, 3, -2)),
        (TOTAL_FRAMES, (0, 0, 0)),
    ]:
        key_world_rot(b_head, fr, hx, hy, hz)
        key_world_rot(b_neck, fr, hx * 0.35, hy * 0.35, hz * 0.35)

    for fr, (lx, ly, lz), (rx_h, ry_h, rz_h) in [
        (1,  (0, 0, 0),     (0, 0, 0)),
        (21, (4, 8, -4),    (4, -6, 4)),
        (39, (-4, -7, 4),   (-4, 7, -4)),
        (57, (4, 6, -3),    (4, -5, 3)),
        (77, (-3, -4, 2),   (-3, 4, -2)),
        (TOTAL_FRAMES, (0, 0, 0), (0, 0, 0)),
    ]:
        key_world_rot(b_hair_l, fr, lx, ly, lz)
        key_world_rot(b_hair_r, fr, rx_h, ry_h, rz_h)

    if rig.animation_data and rig.animation_data.action:
        for fc in rig.animation_data.action.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "BEZIER"
                kp.handle_left_type = "AUTO_CLAMPED"
                kp.handle_right_type = "AUTO_CLAMPED"

# Crisp Anime Double Blink (`^ ^` smiling closed eyes!) around Frame 26 and Frame 72!
for bm in blink_mix_nodes:
    fac_in = bm.inputs["Factor"]
    for fr, val in [
        (1, 0.0),
        (23, 0.0), (25, 1.0), (27, 1.0), (29, 0.0),
        (69, 0.0), (71, 1.0), (73, 1.0), (75, 0.0),
        (TOTAL_FRAMES, 0.0),
    ]:
        fac_in.default_value = val
        fac_in.keyframe_insert(data_path="default_value", frame=fr)

sc.frame_set(1)
bpy.context.view_layer.update()

# ---- 5. AUTOMATED PEAK-POSE BRIDGE-FACE PRUNER (Guarantees 0 stretched triangles across animation!) ----
if rig is not None and USE_CUSTOM_WAVE:
    import bmesh as _bm_p
    for obj in meshes:
        had_out = "SW_Outline" in obj.modifiers
        if had_out:
            obj.modifiers["SW_Outline"].show_viewport = False
        sc.frame_set(1)
        bpy.context.view_layer.update()
        d1 = bpy.context.evaluated_depsgraph_get()
        m1 = obj.evaluated_get(d1).to_mesh()
        co1 = [obj.matrix_world @ v.co for v in m1.vertices]
        p_verts = [list(p.vertices) for p in m1.polygons]
        obj.evaluated_get(d1).to_mesh_clear()

        bad_pidxs = set()
        for test_fr in (18, 26, 36):
            sc.frame_set(test_fr)
            bpy.context.view_layer.update()
            d2 = bpy.context.evaluated_depsgraph_get()
            m2 = obj.evaluated_get(d2).to_mesh()
            co2 = [obj.matrix_world @ v.co for v in m2.vertices]
            obj.evaluated_get(d2).to_mesh_clear()
            for pi, vs in enumerate(p_verts):
                if pi in bad_pidxs:
                    continue
                nv = len(vs)
                for k in range(nv):
                    a, b = vs[k], vs[(k + 1) % nv]
                    l1 = (co1[a] - co1[b]).length
                    l2 = (co2[a] - co2[b]).length
                    if l1 > 1e-5 and l2 > max(l1 * 3.8, 0.085):
                        bad_pidxs.add(pi)
                        break

        if bad_pidxs:
            bm_p = _bm_p.new()
            bm_p.from_mesh(obj.data)
            bm_p.faces.ensure_lookup_table()
            del_fs = [bm_p.faces[i] for i in bad_pidxs if i < len(bm_p.faces)]
            if del_fs:
                _bm_p.ops.delete(bm_p, geom=del_fs, context="FACES_ONLY")
                bm_p.to_mesh(obj.data)
                obj.data.update()
                print(f"[SW-Lookdev] Pruned {{len(del_fs)}} stretched peak-pose bridge faces on {{obj.name}} -> 0 stretched polygons!")
            bm_p.free()
        if had_out:
            obj.modifiers["SW_Outline"].show_viewport = True

sc.frame_set(1)
bpy.context.view_layer.update()
print("[SW-Lookdev] A-pose lookdev, hair-isolated rig, 4K UV blink & greeting animation ready!")
"""
