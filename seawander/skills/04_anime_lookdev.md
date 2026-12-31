# Skill 04: Authentic Blender 4.2+ Anime Lookdev & Texture-Swap Blink

## 1. Preserve Crisp Anime Colors (Fix Dark PBR Back-Shadows)
Neural 3D painters output PBR maps (`Base Color`, `Metallic`, `Roughness`, `Normal`) tuned for realistic lighting, which makes anime characters look muddy or dark gray on the back under Cycles.
- **Anime Flat-Albedo Cel-Shading (Cycles-Native):**
  - Disconnect harsh bump/normal maps on stylized anime skin/hair unless subtle.
  - Drive a soft 2-tone cel ramp from `Geometry.Normal . KeyLightDir` (`0.10..0.42`) tinting only the shadow side by `0.86x` warm-cool shadow color (NEVER crush to black!).
  - Mix `Principled BSDF` (`Roughness=0.88`, `Specular IOR Level=0.08`) with `Emission` (`Strength=0.86`) at `Fac=0.78` so whites stay snow-white, skin stays bright pastel peach, and hair retains its exact reference teal across all 360° angles.
  - Add subtle `Layer Weight` fresnel rim sheen (`0.12`).

## 2. Proxy Face Normal Transfer (Industry Anime Trick)
For hard cel-shaded faces, transfer smooth custom vertex normals onto facial vertices from an enveloping smooth ellipsoid proxy using Blender's `DATA_TRANSFER` modifier (`use_loop_data=True`, `data_types_loops={'CUSTOM_NORMAL'}`).

## 3. Zero-Shadow Camera-Ray Outline (Optional Thin Anime Linework)
When adding a Solidify inverted-hull outline (`offset=1.0`, `use_flip_normals=True`, `thickness=0.0025..0.004`), ALWAYS gate ink strictly with `(1 - Backfacing) * LightPath.IsCameraRay` mixed with `Transparent BSDF` so the outline shell casts **ZERO shadow** onto the character.

## 4. Clean Anime Eye Blink on Neural Meshes (Texture-Swap Shader)
**NEVER squash eyeballs or deform painted mesh faces into white slits!**
- Project/composite a clean closed-eye (`^ ^` curved happy lashes) texture variant onto the UV albedo map (or render a paired closed-eye texture atlas from the blink reference image).
- Wire `Image Texture (Open)` and `Image Texture (Blink)` into a `ShaderNodeMix` (`RGBA`) before the Toon/Emission shader, and keyframe `Fac` (`0 -> 1 -> 0`) with crisp 2-frame hold for authentic 2D anime blinking!
