# Skill 02: Smart 3D Mesh Forge (Neural Image-to-3D vs Procedural `bpy`)

## Golden Rule (Learned from `mcp-for-blender`, `LL3M`, and `BlenderGym`)
**NEVER ask an LLM to hand-code organic anime faces, flowing hair strands, 5-finger hands, or sculpted clothing using raw `bmesh.ops.create_uvsphere` / `create_cone` primitives.** Primitive stacking hits a hard "Roblox/Playmobil" ceiling.

## Automatic Asset Router
- **Organic Characters, Anime Mascots, Creatures, Sculpted Props** -> Route to **Neural Image-to-3D Forge**:
  1. **`Hunyuan3D-2.1` (3.3B Shape + 2B PBR Paint):** Production-grade single-view geometry + crisp UV textures (`~10 GB` shape, `~21 GB` paint sequentially on 1x 24 GB GPU).
  2. **`Hunyuan3D-2mv` + `Hunyuan3D-Paint-2.1`:** Multi-view (Front + Left + Back) shape reconstruction paired with high-res PBR texture synthesis for accurate 360° anime characters.
  3. **`TRELLIS.2` (4B O-Voxel 1024^3) / External APIs (`Tripo 3D`, `Meshy`):** Optional pluggable backends when configured.
- **Architecture, Environments, Mechanical CAD, Lighting Rigs, Stage Props** -> Route to **Procedural `bpy` (`bmesh`, SubSurf, Bezier curves, Geometry Nodes)**.

## GPU Time-Share Discipline (Shared Inference Servers)
On servers where `nefon-serve` occupies all GPU VRAM:
1. Verify inference server is idle (`active_batch == 0`, `busy == false`).
2. Wrap GPU forge + auto-rig burst in a strict `try / finally` supervisor that pauses `nefon-dsv41.service`, runs CUDA generation + rigging in 1–3 minutes, saves canonical `.glb`/`.fbx`/`.blend`, and **unconditionally restarts `nefon-dsv41.service`** and verifies `/health`.
3. Hand off all Blender Lookdev, Animation, QA, and Rendering to CPU Cycles (0 MiB VRAM).
