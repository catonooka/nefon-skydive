# Skill 01: Character Intake & Multi-View Turnaround

## Purpose
Prepare any 2D character or anime reference image so downstream 3D mesh generation, rigging, and lookdev match the source artwork with >= 85% geometric and color fidelity.

## Mandatory Checklist
1. **Clean Studio Backdrop:** Ensure foreground character is cleanly isolated on a solid white or alpha-transparent background (`RGBA`) with zero background clutter, text, or cropped limbs.
2. **Neutral Canonical Pose (A-Pose / T-Pose):** Arms angled cleanly ~25–35° away from torso and legs separated slightly so arms, skirt, and twin-tails never fuse into a single solid block during 3D reconstruction.
3. **Multi-View Turnaround (Recommended for Hero Anime Characters):**
   - When using `Hunyuan3D-2mv`, supply orthographic height-matched **Front**, **Left Side**, and **Back** views so back hair, sailor collar back-flaps, and side profiles are reconstructed faithfully instead of hallucinated.
4. **Closed-Eye Blink Variant:** Prepare a pixel-aligned closed-eye (`^ ^` curved anime lashes) front variant for clean Texture-Swap facial blinking without distorting 3D mesh geometry.
5. **Palette Anchor Sampling:** Record exact sRGB values of hair, skin, eyes, primary outfit, accent bow, socks, and footwear for automated `BlenderGym` Color Delta-E verification.
