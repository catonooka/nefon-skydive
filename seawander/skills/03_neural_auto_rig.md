# Skill 03: Neural Auto-Rigging & Skinning (Chibi & Anime Safe)

## Primary Engine: `Make-It-Animatable v2` (CVPR 2025 Highlight)
- Built directly on the `Hunyuan3D-2.1` ShapeVAE backbone (`ae_type="hy3d2.1"`).
- Predicts coarse joints -> refined Mixamo bone hierarchy + tail positions -> per-vertex blend weights -> rest-pose canonicalization (`ortho6d`) in seconds.
- Runs 6-ring graph adjacency voting (`bw_post_process`) to suppress weight bleeding across tight anime gaps (hair/shoulders, sleeves/skirt).
- Works reliably on stylized/chibi proportions (~1:3.5 head-to-body ratio) where template riggers fail.

## Secondary Engine: `UniRig` (SIGGRAPH 2025, MIT)
- Autoregressive Skeleton Tree + Bone-Point Cross-Attention trained on VRoid anime meshes; supports arbitrary extra bones (hair twin-tails, skirts, tails).

## Blender Post-Rig Hygiene Rules
1. Apply clean canonical orientation: character upright along `+Z`, facing `-Y`, feet resting cleanly at `Z = 0.0`, normalized height `~1.60m`.
2. Preserve all UV maps and packed albedo textures across `.glb -> .fbx -> .blend` import/export.
3. Keep Mixamo bone names intact (`mixamorig:Hips`, `Spine`, `Chest`/`Spine2`, `Neck`, `Head`, `LeftArm`, `RightArm`, etc.) so downstream Mixamo/BVH animations and procedural scripts bind deterministically.
4. For twin-tail hair or skirt bleed, isolate stray vertex weights on upper-arm/thigh groups and clamp head/hair vertices cleanly to `mixamorig:Head` (or dedicated hair bones).
