# Skill 05: Chibi Motion Retargeting, Keyframing & Deformation QA

## 1. Rotation-Only Retargeting for Chibi Proportions
Standard Mixamo human animations have long limbs. When retargeting onto a ~1:3.5 chibi skeleton:
- Transfer **bone rotations** cleanly, and scale `Hips` translation proportionally to chibi leg height (or enable `inplace=True`).
- Dampen extreme inward arm adduction so short chibi hands never clip into the oversized head or flared pleated skirt.

## 2. World-Axis Procedural Keyframing Helper
Never guess Pose Bone local axes (local `+Y` always runs along the bone). Always convert desired world-space Euler angles via `M.inverted() @ R_world @ M` or quaternion delta, and set smooth `BEZIER` (`AUTO_CLAMPED`) interpolation with seamless cyclic loop endpoints (`frame_start == frame_end`).

## 3. Mandatory Deformation Stress Test (Before Full MP4 Render!)
Following `EL4CTEO/blender-skills`, ALWAYS render and inspect **extreme pose check frames** (e.g., arm raised 90°, mid-wave, blink hold frame, back 3/4 view) before spending time rendering 72–96 frames:
- Verify zero shoulder collapse, zero twin-tail tearing into arms, zero skirt sticking to knees, and clean foot grounding at `Z = 0`.
