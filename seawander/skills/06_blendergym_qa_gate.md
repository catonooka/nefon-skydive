# Skill 06: Strict `BlenderGym` Quantitative QA Gate (Fail-Closed)

## Never Self-Congratulate — Measure First!
A 3D anime deliverable CANNOT be marked complete unless it passes BOTH objective metrics (`seawander/blender_qa.py`) AND an adversarial visual inspection:

### Quantitative Hard Gates (Front 3D Render vs 2D Target Reference)
1. **Silhouette IoU:** `>= 0.72` (target `>= 0.80` for Neural Image-to-3D meshes).
2. **Aspect Ratio Error:** `<= 0.18` (prevents squished or bloated chibi proportions).
3. **Regional CIELAB Color Delta-E (`head_hair`, `torso_skirt`, `legs_boots`):** mean `<= 24.0` (blocks neon color drift and crushed dark back shadows).
4. **Scene & Rig Integrity:** `verts >= 5,000`, valid `ARMATURE` with animated `Action`, and verified non-zero pose displacement across the animation strip.

### Adversarial Visual Veto List (ANY single defect = Automatic FAIL)
- Primitive/Roblox/Playmobil toy appearance (sphere head, comb/barcode bangs, sausage/banana twin-tails, nub hands, bowling-ball boots).
- Severe face blur, melted eyes, or creepy slit-blink distortion.
- Mesh clipping or skinning tearing during arm raise / wave / turn.
- Missing iconic reference details (star hairclips, ahoge, sailor collar stripes, coral bow, pleated skirt hem stripe, knee-high socks, buckled ankle boots).
