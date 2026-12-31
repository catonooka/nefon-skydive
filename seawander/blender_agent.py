"""SeaWander Closed-Loop Blender 3D Modeling, Rigging, Visual Self-Critique & Animation Agent.

Autonomous pipeline driven 100% by Nefon `DeepSeek-V4.1-Flash` Vision + Blender 4.x (`bpy`):
  1. Visual Blueprint Analysis: inspects the target 2D anime reference image (`detail="high"`)
     and extracts proportions, color palette, hair geometry, facial layers, outfit silhouette,
     rigging skeleton, and animation choreography.
  2. Iterative 3D Build + Auto-Error Repair: generates & runs clean Blender 4.2 `bpy` code with
     Cycles-native Anime Cel-Shading (Normal-dot-Light + ColorRamp + Rim) + Inverted-Hull Dark Ink
     Outlines + full Armature Rig + Keyframed Animation (wave, blink, head tilt, hair sway, idle).
  3. Multi-Round Visual Self-Critique Loop: renders a composite Diagnostic Plate (Target Anime Ref
     side-by-side with Front / 3-4 Hero / Side / Back 3D views), feeds it back to DeepSeek-V4.1-Flash
     Vision Forensics to spot every structural, color, alignment, or clipping defect, and refines
     the Blender scene across multiple rounds!
  4. Animation Motion Audit + Final MP4 Render: renders a 6-frame Animation Strip across the timeline,
     visually verifies skinning & motion integrity, fixes any deformation bug, and compiles an H.264 MP4!
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .blender_qa import evaluate_front_fidelity
from .blender_session import SeaWanderBlenderSession
from .dsh_config import resolve_connection


BLENDER_42_TECHNICAL_GUIDE = """
MANDATORY BLENDER 4.2+ CYCLES CPU TECHNICAL RULES (NEVER VIOLATE THESE):
1. Start EVERY full build script with a clean scene reset:
   `bpy.ops.wm.read_factory_settings(use_empty=True)`
2. NEVER use deprecated Blender 3.x / 4.x APIs (MUST run cleanly on BOTH Blender 4.2 AND Blender 5.2+ LTS!):
   - NO `mesh.use_auto_smooth = True` (removed in Blender 4.1+ — simply use `bpy.ops.object.shade_smooth()` or set `poly.use_smooth = True` on faces!).
   - NO `ShaderNodeShaderToRGB` (EEVEE-only — renders broken in Cycles!).
   - **CRITICAL BLENDER 5.0/5.2+ LAYERED ACTIONS RULE:** `action.fcurves` WAS REMOVED in Blender 5.x! NEVER write `for fc in action.fcurves:` directly! Instead, `keyframe_insert(...)` already defaults to smooth Bezier interpolation; if you want to iterate fcurves safely across Blender 4.x & 5.x, ALWAYS use a safe helper:
     ```python
     def iter_action_fcurves(act):
         if act is None: return []
         if hasattr(act, "fcurves"): return list(act.fcurves)
         out = []
         for lyr in getattr(act, "layers", []):
             for st in getattr(lyr, "strips", []):
                 for cb in getattr(st, "channelbags", []):
                     out.extend(getattr(cb, "fcurves", []))
         return out
     ```
   - In `Principled BSDF`, use `bsdf.inputs["Base Color"]`, `bsdf.inputs["Roughness"]`, `bsdf.inputs["Specular IOR Level"]`, `bsdf.inputs["Emission Color"]`, `bsdf.inputs["Emission Strength"]`.
3. HOW TO BUILD GORGEOUS CYCLES ANIME TOON SHADING (100% Cycles-native!):
   - Create a helper `make_anime_toon_mat(name, base_rgb, shadow_rgb=None, rim_strength=0.18, emit_mix=0.45)`:
     * `ShaderNodeNewGeometry` (Normal) -> `ShaderNodeVectorMath` (`DOT_PRODUCT`) with normalized key light direction `(0.40, -0.78, 0.48)` -> `ShaderNodeValToRGB` (ColorRamp with `interpolation='EASE'` or `'LINEAR'`, stop 0 at `0.15` = `shadow_rgb`, stop 1 at `0.38` = `base_rgb`)!
     * Blend a subtle bright rim highlight using `ShaderNodeLayerWeight` (`Fresnel` 0.15 -> `ColorRamp` 0.65..0.95) for lively anime sheen.
     * Feed the cel-shaded color into BOTH `Principled BSDF` (`Base Color`, `Roughness=0.82`, `Specular IOR Level=0.15`) AND `Emission` (`Strength=0.58`), mixed with `Mix Shader` (`Fac=0.52`), so colors look vibrant, clean, soft-cel-shaded with gentle grounded shadows and ZERO muddy gray darkness!
   - Create ONE shared Cycles Inverted-Hull Ink Outline material `Mat_Anime_Outline` (**CRITICAL: MUST NOT CAST SHADOWS onto the inner mesh!**):
     * Because `SOLIDIFY` with `offset = 1.0` (expands outward) + `use_flip_normals = True` encloses the character, any shadow ray hitting the outline shell would darken the skin and white shirt gray unless we gate the ink strictly to Camera Rays!
     * Node graph for `Mat_Anime_Outline`:
       - `geom = ShaderNodeNewGeometry`, `lp = ShaderNodeLightPath`
       - `inv_bf = ShaderNodeMath(operation='SUBTRACT')` -> `1.0 - geom.outputs['Backfacing']` (1 on silhouette edge, 0 on front shell)
       - `cam_ink = ShaderNodeMath(operation='MULTIPLY')` -> `inv_bf * lp.outputs['Is Camera Ray']` (1 ONLY on silhouette edge seen by camera; 0 for all shadow/diffuse rays -> ZERO dark self-shadowing!)
       - `Mix Shader`: `Fac = cam_ink`, Input 1 = `ShaderNodeBsdfTransparent`, Input 2 = `ShaderNodeEmission(Color=(0.06, 0.08, 0.14, 1.0), Strength=1.0)`
     * Add outline cleanly to major character meshes (head, hair, jacket, skirt, boots, limbs — NOT tiny eyeballs/blush/highlights!) using a helper `add_outline(obj, thickness=0.0075)`:
       - Append `Mat_Anime_Outline` as material slot 1 (after slot 0 base mat), add `SOLIDIFY` modifier with `thickness = thickness` (POSITIVE!), `offset = 1.0`, `use_flip_normals = True`, `material_offset = 1`, `use_rim = False`.
       - Also set `mat.use_backface_culling = True` for Blender GUI viewport cleanliness!
   - **BRIGHT VIBRANT ANIME CEL-SHADING RULE:**
     * In `make_anime_toon_mat`, mix `Principled BSDF` (`Roughness=0.85, Specular IOR Level=0.10`) with `Emission` (`Strength=0.82`) at `Mix Fac = 0.72` (emission-dominant anime cel-shading so white garments render crisp snow-white `(0.97, 0.98, 1.0)`, skin renders bright warm anime peach `(1.0, 0.88, 0.81)`, and hair/outfit colors match the exact Target Anime Reference palette — NEVER dim gray or unintended color tint!).
4. CHARACTER COORDINATE SYSTEM & GROUNDING (CRITICAL!):
   - Character stands upright along `+Z`, facing **`-Y`** (Front camera looks from `-Y` toward `+Y`!), symmetric across `X = 0` (`+X` = character's left, `-X` = character's right).
   - Bottom of boots MUST rest cleanly on `Z = 0.0`! Total chibi-anime height ~ `1.60` meters (`Z = 0.0` to `Z = 1.62`).
   - Proportions for authentic stylized anime characters (match the Target Anime Reference image's exact head-to-body ratio, typically ~1:4.0 to 1:5.0 for full-body anime, or ~1:3.5 for chibi, total height ~1.60m, `Z = 0.0` to `Z = 1.60`):
     * Head: sculpted rounded anime head (NOT a bare sphere! Taper the lower jaw/chin gently, smooth cheeks, tiny cute nose bump, ears tucked neatly at sides of head).
     * Eyes: LARGE expressive multi-layered anime eyes sculpted flush to the curved front face (`-Y` surface, slightly curved/tilted to hug the cheek so they NEVER float or clip!):
       - Dark curved upper eyelash arch + subtle lower lash, white sclera curved backing, gradient iris matching the reference eye color, dark pupil, lower iris glow crescent, and crisp white catchlight dots!
       - Cute curved smile line + subtle cheek blush + expressive arched eyebrows!
     * Hair & Headgear: Faithfully reproduce the EXACT hairstyle, hair color, and hair ornaments shown in the Target Anime Reference image (do NOT invent twin-tails, ahoge, or star clips unless the reference actually has them!):
       - Base hair cap hugging upper/back skull + sculpted tapered curved front bangs ending ABOVE the eyes so eyes stay 100% visible + layered side/back strands + every hairpin/crown/ribbon/tassel clearly visible in Front view!
     * Outfit, Footwear & Held Props: Faithfully reproduce the EXACT silhouette, garment panels, trim lines, sleeves, skirt/pants, boots (resting cleanly at `Z = 0.0`), and any held weapon/staff in the EXACT pose, tilt angle, and proportions shown in the Target Anime Reference (keep held staves/weapons within the reference's vertical height `Z ≈ 0.15..1.55`, NEVER sticking way above the head and shrinking the camera framing!).
5. FULL ARMATURE RIG + CLEAN ANIMATION (`frame_start = 1`, `frame_end = 96`, `fps = 24`):
   - Create an Armature `Rig_SeaWander` with cleanly placed bones:
     * `Root` (0,0,0 -> 0,0,0.35), `Spine` -> `Chest` -> `Neck` -> `Head`
     * `Hair_L`, `Hair_R`, `Ahoge` (parented to `Head` for secondary hair bounce!)
     * `EyeLid_L`, `EyeLid_R` (or scale-Y blink on eyes/eyelids!)
     * `UpperArm_L` -> `Forearm_L` (parented to `Chest`), `UpperArm_R` -> `Forearm_R` (parented to `Chest`)
     * `Thigh_L` -> `Shin_L`, `Thigh_R` -> `Shin_R` (parented to `Root`)
   - **CRITICAL RIGGING RULE (ZERO MESH TEARING / ZERO DETACHED PARTS!):**
     * For clean stylized/chibi anime parts where each sub-mesh (head, eyes, hair cap, bangs, star clips, twin-tails, arms, hands, torso, skirt, legs, boots) is cleanly built:
       - Use **exact `parent = rig`, `parent_type = 'BONE'`, `parent_bone = '<bone_name>'`** with `matrix_parent_inverse = (rig.matrix_world @ rig.pose.bones[bone_name].matrix).inverted()` (or clean `bpy.ops.object.parent_set(type='BONE_RELATIVE')` / `VERTEX_GROUP` weights) so **NO rigid part (eyes, hairclips, bow, boots) ever stretches or melts**, while limbs, head, twin-tails, and torso articulate cleanly and reliably!
       - Remember: when parenting via `parent_type = 'BONE'`, compute `obj.matrix_parent_inverse = (rig.matrix_world @ rig.pose.bones[bname].matrix).inverted()` (or set `obj.parent = rig; obj.parent_type = 'BONE'; obj.parent_bone = bname; obj.matrix_world = orig_world_mat` AFTER `bpy.context.view_layer.update()`!) — ALWAYS verify `bpy.context.view_layer.update()` BEFORE capturing world transforms so nothing jumps to the origin!
   - **CRITICAL BLENDER 4.2 CONE & POSE-BONE GOTCHAS (NEVER MAKE THESE MISTAKES!):**
     * In `bmesh.ops.create_cone(..., radius1=..., radius2=...)`: `radius1` is the **BOTTOM (`-Z`)** and `radius2` is the **TOP (`+Z`)**! So a flared skirt MUST have `radius1 > radius2` (e.g. `radius1=0.26, radius2=0.14`)!
     * On Blender Pose Bones, the bone's local `+Y` axis ALWAYS points along the bone (head -> tail), so rotating local `Y` only twists/rolls the limb! To rotate any bone cleanly around a **world axis** (`'X'`, `'Y'`, `'Z'`) without axis confusion, ALWAYS use:
       ```python
       def key_bone_world_rot(rig, bname, frame, rx_deg=0.0, ry_deg=0.0, rz_deg=0.0):
           pb = rig.pose.bones[bname]
           pb.rotation_mode = 'XYZ'
           R_w = Euler((math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)), 'XYZ').to_matrix()
           M = pb.bone.matrix_local.to_3x3()
           pb.rotation_euler = (M.inverted() @ R_w @ M).to_euler('XYZ')
           pb.keyframe_insert(data_path='rotation_euler', frame=frame)
       ```
     * For eye blinks, ALWAYS multiply each eye object's saved original `base_scale_z` (`base_z * 1.0 -> base_z * 0.08 -> base_z * 1.0`) — NEVER overwrite with hardcoded `1.0`!
   - **Keyframed Animation (`1..96`, smooth cyclic loop `frame 1 == frame 96`!):**
     * Gentle breathing idle (`Root` subtle Z bob ±0.015m, `Chest` slight pitch) across `1..96`.
     * Cheerful **Right-Arm Greeting Wave** (`UpperArm_R` raises gracefully + `Forearm_R` waves side-to-side 3 times between frames `12..58`, then smoothly lowers back to A-pose by frame `72`).
     * Cute **Head Tilt & Nod** (`Head` tilts playfully during wave + looks around smoothly).
     * **Natural Double Eye Blink** around frames `28..34` and `74..80` (smooth Z-scale of eye/lid objects or dedicated blink eyelids closing & reopening cleanly!).
     * **Secondary Hair & Ahoge Bounce** (`Hair_L`, `Hair_R`, `Ahoge` swing smoothly with 3-frame lag behind head/body motion!).
     * Set all keyframes to smooth `'BEZIER'` interpolation (`AUTO_CLAMPED`) so motion is silky smooth!
6. Keep code clean, modular, deterministic, and self-contained (zero external file dependencies except standard `bpy`, `bmesh`, `math`, `mathutils`).
"""


def _extract_code_block(text: str) -> str:
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text.strip()


def _extract_json_block(text: str) -> dict[str, Any]:
    s = text.strip()
    m = re.search(r"```(?:json)?\s*\n(.*?)```", s, flags=re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    i = s.find("{")
    if i >= 0:
        depth, in_s, esc = 0, False, False
        for j in range(i, len(s)):
            c = s[j]
            if in_s:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_s = False
            else:
                if c == '"':
                    in_s = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        return json.loads(s[i : j + 1])
    return {}


@dataclass
class BlenderTaskResult:
    ok: bool
    goal: str
    reference_image: str
    blend_path: str
    final_plate_path: str
    anim_strip_path: str
    mp4_path: str
    rounds_completed: int
    final_score: float
    total_wall_s: float
    critiques: list[dict[str, Any]] = field(default_factory=list)
    scene_summary: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "goal": self.goal,
            "reference_image": self.reference_image,
            "blend_path": self.blend_path,
            "final_plate_path": self.final_plate_path,
            "anim_strip_path": self.anim_strip_path,
            "mp4_path": self.mp4_path,
            "rounds_completed": self.rounds_completed,
            "final_score": self.final_score,
            "total_wall_s": round(self.total_wall_s, 2),
            "critiques": self.critiques,
            "scene_summary": {
                "total_verts": self.scene_summary.get("total_verts", 0),
                "total_faces": self.scene_summary.get("total_faces", 0),
                "object_count": self.scene_summary.get("object_count", 0),
                "character_bbox": self.scene_summary.get("character_bbox"),
            },
            "error": self.error,
        }


class SeaWanderBlenderAgent:
    """Closed-loop Vision-Driven Blender 3D Modeling, Rigging & Animation Agent."""

    def __init__(
        self,
        session: SeaWanderBlenderSession,
        *,
        base_url: str = "",
        api_key: str = "",
        model: str = "",
        timeout_s: int = 300,
    ) -> None:
        self.session = session
        conn = resolve_connection(base_url_override=base_url, api_key_override=api_key)
        self.base_url = conn.base_url
        self.api_key = conn.api_key
        self.model = model or conn.s2_model or "deepseek-v4.1-flash"
        self.timeout_s = timeout_s

    def _call_nefon(
        self,
        messages: list[dict[str, Any]],
        *,
        reasoning_effort: str = "high",
        max_tokens: int = 14000,
        temperature: float = 0.15,
    ) -> tuple[str, dict[str, Any]]:
        # Always stream SSE so Cloudflare Tunnel never triggers a 100s HTTP 524 idle timeout on large bpy scripts!
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
            "thinking": {"type": "enabled"},
            "reasoning_effort": reasoning_effort,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": "seawander-blender/0.6",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
        )
        t0 = time.perf_counter()
        content_parts: list[str] = []
        usage: dict[str, Any] = {}
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_s = line[5:].strip()
                if not data_s or data_s == "[DONE]":
                    continue
                try:
                    ev = json.loads(data_s)
                except Exception:
                    continue
                if isinstance(ev.get("usage"), dict) and ev["usage"]:
                    usage = ev["usage"]
                choices = ev.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    c = delta.get("content")
                    if isinstance(c, str) and c:
                        content_parts.append(c)
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        meta = {
            "llm_ms": ms,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
        }
        return "".join(content_parts), meta

    def _img_part(self, path_or_b64: str, *, is_b64: bool = False, mime: str = "image/jpeg", detail: str = "high") -> dict[str, Any]:
        if is_b64:
            b64 = path_or_b64
        else:
            p = Path(path_or_b64)
            ext = p.suffix.lower()
            mime = "image/png" if ext == ".png" else "image/jpeg"
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{b64}", "detail": detail},
        }

    def run(
        self,
        *,
        reference_image: str,
        goal: str = "Model, toon-shade, rig, and animate this anime character faithfully in Blender 4.2.",
        max_rounds: int = 3,
        render_mp4: bool = True,
        mp4_frames: int = 72,
        mp4_resolution: int = 512,
        mp4_samples: int = 14,
        resume_script: str = "",
        verbose: bool = True,
    ) -> BlenderTaskResult:
        t_start = time.perf_counter()
        ref_path = str(Path(reference_image).resolve())
        if not Path(ref_path).exists():
            return BlenderTaskResult(
                ok=False, goal=goal, reference_image=ref_path, blend_path=str(self.session.blend_path),
                final_plate_path="", anim_strip_path="", mp4_path="", rounds_completed=0,
                final_score=0.0, total_wall_s=0.0, error=f"Reference image not found: {ref_path}",
            )

        def log(msg: str) -> None:
            if verbose:
                print(msg, flush=True)

        if resume_script and Path(resume_script).exists():
            log(f"[SeaWander-Blender] Resuming visual self-critique from existing script: {resume_script}")
            current_code = Path(resume_script).read_text(encoding="utf-8")
            exec_res = self._exec_with_repair(current_code, ref_path, log=log)
        else:
            # ---- PHASE 1: Visual Blueprint Extraction from Anime Reference Image ----
            log(f"[SeaWander-Blender] Phase 1: Inspecting anime reference image ({Path(ref_path).name})...")
            bp_msgs = [
                {
                    "role": "system",
                    "content": (
                        "You are SeaWander-3D-Director, an expert Japanese anime 3D character technical artist in Blender 4.2. "
                        "Analyze the provided 2D anime character reference image with forensic precision and output a concise "
                        "3D modeling blueprint: exact linear/sRGB hex colors, head-to-body ratio, hair silhouette & twin-tails/bangs/accessories, "
                        "eye anatomy & colors, outfit layers & trim colors, footwear details, and recommended chibi-anime Blender modeling dimensions (height 1.60m)."
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        self._img_part(ref_path, detail="high"),
                        {
                            "type": "text",
                            "text": (
                                f"GOAL: {goal}\n"
                                "Study EVERY visual detail of this anime character carefully and produce a structured, ultra-specific "
                                "3D Character Blueprint (<= 450 words) so a Blender 4.2 Python builder can reproduce her faithfully."
                            ),
                        },
                    ],
                },
            ]
            blueprint, meta_bp = self._call_nefon(bp_msgs, reasoning_effort="medium", max_tokens=2048)
            log(f"  Blueprint ready ({meta_bp['llm_ms']:.0f}ms, {meta_bp['completion_tokens']} tok)")
            (self.session.work_dir / "blueprint.txt").write_text(blueprint, encoding="utf-8")

            # ---- PHASE 2: Initial Full 3D Character Build + Rig + Animation ----
            log("[SeaWander-Blender] Phase 2 (Round 1): Building full 3D anime character + rig + animation in Blender 4.2...")
            build_msgs = [
                {
                    "role": "system",
                    "content": (
                        "You are SeaWander-Blender-Builder, a master Blender 4.2 Python (`bpy`) 3D anime character artist and rigger.\n"
                        "Write ONE complete, clean, self-contained Blender 4.2 Python script wrapped in ```python ... ```.\n"
                        f"{BLENDER_42_TECHNICAL_GUIDE}"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        self._img_part(ref_path, detail="high"),
                        {
                            "type": "text",
                            "text": (
                                f"GOAL: {goal}\n\n"
                                f"CHARACTER BLUEPRINT:\n{blueprint}\n\n"
                                "Write the COMPLETE Blender 4.2/5.2 `bpy` script to build THIS EXACT anime character from the reference image with high visual craftsmanship:\n"
                                "- Faithfully match the reference image's EXACT silhouette, hairstyle, hair accessories, outfit layers, color palette, footwear, and held props/weapons (do NOT invent unrelated outfits!).\n"
                                "- Sculpted rounded anime head with tapered chin, smooth cheeks, cute ears, nose bump, large multi-layer expressive anime eyes + eyelashes + catchlights + soft blush + gentle smile + eyebrows.\n"
                                "- Rich sculpted multi-strand hair matching the reference image (hair cap, tapered curved bangs ending ABOVE the eyes so eyes stay 100% open & visible, side face-framing locks, back hair volume, and ALL hair accessories/ornaments clearly visible from Front view).\n"
                                "- Crisp layered outfit & footwear matching the reference image's EXACT colors, trims, sleeves, skirt pleats, boots (resting cleanly at Z=0.0), and any held prop/staff accurately positioned in her hand.\n"
                                "- Cycles-native bright vibrant anime cel-shading + crisp zero-shadow inverted-hull dark ink outlines.\n"
                                "- Clean `Rig_SeaWander` Armature with bone-parented parts (ZERO stretched/detached geometry!) and smooth 96-frame (24fps) cyclic animation: breathing idle + expressive arm wave/staff flourish + playful head tilt + natural double eye blink + secondary hair bounce! Remember Blender 5.2+ removed `action.fcurves` (use `iter_action_fcurves`).\n"
                                "Output ONLY the ```python ... ``` script."
                            ),
                        },
                    ],
                },
            ]
            raw_code, meta_r1 = self._call_nefon(build_msgs, reasoning_effort="high", max_tokens=16000)
            current_code = _extract_code_block(raw_code)
            log(f"  Round 1 script generated ({len(current_code)} chars, {meta_r1['llm_ms']:.0f}ms)")
            exec_res = self._exec_with_repair(current_code, ref_path, log=log)
        if not exec_res.ok:
            return BlenderTaskResult(
                ok=False, goal=goal, reference_image=ref_path, blend_path=str(self.session.blend_path),
                final_plate_path="", anim_strip_path="", mp4_path="", rounds_completed=0,
                final_score=0.0, total_wall_s=time.perf_counter() - t_start,
                error=f"Initial Blender build failed after repair attempts: {exec_res.error}",
            )
        current_code = (self.session.work_dir / "_user_bpy.py").read_text(encoding="utf-8")
        (self.session.work_dir / "round1_build.py").write_text(current_code, encoding="utf-8")

        # ---- PHASE 3: Closed-Loop Multi-Angle Visual Self-Critique & Refinement ----
        critiques: list[dict[str, Any]] = []
        last_plate_path = ""
        last_score = 0.0
        rounds_done = 0

        for rd in range(1, max_rounds + 1):
            rounds_done = rd
            log(f"[SeaWander-Blender] Rendering 4-angle Diagnostic Plate (round {rd})...")
            rend = self.session.render_views(
                tag=f"round{rd}",
                reference_image=ref_path,
                resolution=512,
                samples=16,
                frame=1,
            )
            if not rend.ok:
                return BlenderTaskResult(
                    ok=False, goal=goal, reference_image=ref_path, blend_path=str(self.session.blend_path),
                    final_plate_path=last_plate_path, anim_strip_path="", mp4_path="",
                    rounds_completed=rd, final_score=last_score,
                    total_wall_s=time.perf_counter() - t_start, critiques=critiques,
                    scene_summary=exec_res.summary, error=rend.error,
                )
            last_plate_path = rend.composite_path
            log(f"  Plate rendered in {rend.wall_s}s -> {last_plate_path} (verts={rend.summary.get('total_verts')}, faces={rend.summary.get('total_faces')})")

            # Quantitative BlenderGym QA Gate BEFORE VLM critique (anti-hallucination hard floor!)
            qa_info = {}
            front_png = (rend.view_paths or {}).get("front", "")
            if front_png and Path(front_png).exists():
                qa_rep = evaluate_front_fidelity(
                    ref_path,
                    front_png,
                    overlay_out_path=self.session.work_dir / f"qa_overlay_round{rd}.jpg",
                    scene_summary=rend.summary,
                    require_rig=False,
                )
                qa_info = qa_rep.to_dict()
                log(f"  BlenderGym QA Round {rd}: passed={qa_rep.passed} IoU={qa_rep.silhouette_iou:.3f} DeltaE={qa_rep.mean_delta_e:.1f} AR_err={qa_rep.aspect_ratio_err:.3f}")

            # Visual Forensic Critique by Nefon DeepSeek-V4.1-Flash!
            crit_msgs = [
                {
                    "role": "system",
                    "content": (
                        "You are SeaWander-Visual-Critic, a RUTHLESS Japanese 3D anime character Art Director auditing "
                        "a Blender 4.2 character render against the Target Anime Reference on the left of the plate.\n"
                        "HARD SCORING CAPS (NEVER hallucinate features or tolerate primitive toy looks!):\n"
                        "- If the character looks like a Roblox/Playmobil primitive toy (sphere head, comb/barcode bangs, sausage twin-tails, nub hands, bowling-ball boots) -> score MUST be <= 4.0 and verdict MUST be 'refine'.\n"
                        "- If BlenderGym Silhouette IoU < 0.72 -> score MUST be <= 5.5 and verdict MUST be 'refine'.\n"
                        "- If bangs cover/overlap the eyes so irises & catchlights are NOT clearly visible -> score MUST be <= 4.5.\n"
                        "- If outfit colors are washed out or neon-shifted (Color Delta-E > 24) -> score MUST be <= 5.5.\n"
                        "- If key hair ornaments, headgear, outfit panels, footwear, or held props from TARGET ANIME REF are missing/wrong or oversized in Front view -> list explicitly as defects.\n"
                        "Inspect ALL 4 angles (Front, 3/4 Hero, Side, Back) honestly and return ONLY valid JSON:\n"
                        '{"score": number_1_to_10, "verdict": "pass"|"refine", "strengths": [string], "defects": [string], "concrete_fixes": [string]}'
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        self._img_part(rend.composite_b64, is_b64=True, mime="image/jpeg", detail="high"),
                        {
                            "type": "text",
                            "text": (
                                f"Round {rd}/{max_rounds} Diagnostic Plate.\n"
                                f"Scene Telemetry: verts={rend.summary.get('total_verts')}, faces={rend.summary.get('total_faces')}, "
                                f"bbox={json.dumps(rend.summary.get('character_bbox'))}.\n"
                                f"BlenderGym Quantitative QA: {json.dumps(qa_info)}\n"
                                "Audit the 3D model ruthlessly against TARGET ANIME REF on the left and return JSON."
                            ),
                        },
                    ],
                },
            ]
            crit_raw, meta_c = self._call_nefon(crit_msgs, reasoning_effort="high", max_tokens=2048)
            crit = _extract_json_block(crit_raw)
            score = float(crit.get("score") or 6.0)
            if qa_info and not qa_info.get("passed"):
                score = min(score, 5.5)
                crit["verdict"] = "refine"
            last_score = score
            crit["round"] = rd
            crit["plate_path"] = last_plate_path
            crit["qa_gate"] = qa_info
            crit["render_wall_s"] = rend.wall_s
            crit["critique_ms"] = meta_c["llm_ms"]
            critiques.append(crit)
            log(f"  Visual Critique Round {rd}: score={score}/10 | defects={len(crit.get('defects') or [])} | {crit.get('defects', [])[:3]}")

            if rd >= max_rounds or (score >= 8.7 and crit.get("verdict") == "pass"):
                break

            # Generate refined Blender script fixing ALL spotted visual defects!
            log(f"[SeaWander-Blender] Phase 3 (Round {rd + 1}): Applying visual self-critique fixes...")
            refine_msgs = [
                {
                    "role": "system",
                    "content": (
                        "You are SeaWander-Blender-Builder upgrading your Blender 4.2 anime character script based on "
                        "visual critique of your rendered 4-angle plate.\n"
                        "Output ONE complete, self-contained improved ```python ... ``` script that fixes EVERY listed defect "
                        "while keeping all existing strengths, clean `Rig_SeaWander` bone-parented rig, and smooth 96-frame animation.\n"
                        f"{BLENDER_42_TECHNICAL_GUIDE}"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        self._img_part(rend.composite_b64, is_b64=True, mime="image/jpeg", detail="high"),
                        {
                            "type": "text",
                            "text": (
                                f"VISUAL CRITIQUE OF ROUND {rd} (score {score}/10):\n"
                                f"Defects: {json.dumps(crit.get('defects') or [], ensure_ascii=False)}\n"
                                f"Concrete Fixes Required: {json.dumps(crit.get('concrete_fixes') or [], ensure_ascii=False)}\n\n"
                                f"YOUR PREVIOUS WORKING SCRIPT:\n```python\n{current_code}\n```\n\n"
                                "Upgrade the script to fix EVERY defect visibly and cleanly (better facial sculpting/eye curvature, "
                                "richer bangs & twin-tails, cleaner outfit/bow/collar/pleats, tighter color & proportion match to TARGET ANIME REF, "
                                "zero floating/clipping parts, clean Rig_SeaWander & smooth cyclic animation). Output ONLY the complete ```python ... ``` script."
                            ),
                        },
                    ],
                },
            ]
            ref_raw, meta_rf = self._call_nefon(refine_msgs, reasoning_effort="high", max_tokens=16000)
            cand_code = _extract_code_block(ref_raw)
            log(f"  Round {rd + 1} refined script generated ({len(cand_code)} chars, {meta_rf['llm_ms']:.0f}ms)")
            exec_res2 = self._exec_with_repair(cand_code, ref_path, log=log)
            if exec_res2.ok:
                exec_res = exec_res2
                current_code = (self.session.work_dir / "_user_bpy.py").read_text(encoding="utf-8")
                (self.session.work_dir / f"round{rd + 1}_build.py").write_text(current_code, encoding="utf-8")
            else:
                log(f"  [WARN] Round {rd + 1} refinement failed; keeping previous valid round {rd} scene.")
                # Restore previous working script so scene.blend stays valid
                self.session.exec_script(current_code, reset_scene=True, reference_image=ref_path, prefer_live_bridge=False)
                break

        # ---- PHASE 4: Animation Motion Visual Audit ----
        log("[SeaWander-Blender] Phase 4: Rendering 6-frame Animation Verification Strip...")
        strip = self.session.render_animation_strip(tag="final", resolution=384, samples=12)
        anim_strip_path = strip.composite_path if strip.ok else ""
        if strip.ok:
            log(f"  Animation strip rendered in {strip.wall_s}s -> {anim_strip_path}")
            anim_msgs = [
                {
                    "role": "system",
                    "content": (
                        "You are SeaWander-Animation-Auditor. Inspect this 6-frame animation contact strip of our rigged anime character strictly. "
                        "Check: (1) Does the character visibly raise an arm high (wave clearly above shoulder level) and change pose/head-tilt across frames? If arm barely moves (<30 deg), set anim_ok=false! "
                        "(2) Are any body parts detached, floating away, exploded, or severely clipping during animation? "
                        "(3) Is the 360-degree silhouette clean from every angle? "
                        'Return ONLY JSON: {"anim_ok": boolean, "motion_notes": string, "broken_parts": [string]}'
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        self._img_part(strip.composite_b64, is_b64=True, mime="image/jpeg", detail="high"),
                        {"type": "text", "text": "Audit this 6-frame animation strip and return JSON."},
                    ],
                },
            ]
            anim_raw, _ = self._call_nefon(anim_msgs, reasoning_effort="medium", max_tokens=1024)
            anim_audit = _extract_json_block(anim_raw)
            critiques.append({"phase": "animation_audit", **anim_audit})
            log(f"  Animation Audit: {anim_audit}")

        # ---- PHASE 5: Render Full Animated H.264 MP4 Showcase ----
        mp4_path = ""
        if render_mp4:
            log(f"[SeaWander-Blender] Phase 5: Rendering {mp4_frames}-frame animated MP4 ({mp4_resolution}x{mp4_resolution}, {mp4_samples} samples on CPU Cycles)...")
            mp4_res = self.session.render_animation_mp4(
                resolution=mp4_resolution,
                samples=mp4_samples,
                fps=24,
                frame_start=1,
                frame_end=mp4_frames,
                orbit_camera=True,
                timeout_s=600,
            )
            if mp4_res.get("ok"):
                mp4_path = str(mp4_res.get("mp4_path") or "")
                log(f"  MP4 ready in {mp4_res.get('wall_s')}s -> {mp4_path} ({mp4_res.get('size_bytes', 0) // 1024} KB)")
            else:
                log(f"  [WARN] MP4 render error: {mp4_res.get('error')}")

        return BlenderTaskResult(
            ok=True,
            goal=goal,
            reference_image=ref_path,
            blend_path=str(self.session.blend_path),
            final_plate_path=last_plate_path,
            anim_strip_path=anim_strip_path,
            mp4_path=mp4_path,
            rounds_completed=rounds_done,
            final_score=last_score,
            total_wall_s=time.perf_counter() - t_start,
            critiques=critiques,
            scene_summary=exec_res.summary,
        )

    def _exec_with_repair(
        self,
        code: str,
        ref_path: str,
        *,
        max_repairs: int = 3,
        log: Any = print,
    ) -> Any:
        cur = code
        for attempt in range(max_repairs + 1):
            res = self.session.exec_script(cur, reset_scene=True, reference_image=ref_path, prefer_live_bridge=False)
            if res.ok:
                log(f"  Blender exec OK ({res.wall_s}s): {res.summary.get('object_count')} objs, {res.summary.get('total_verts')} verts, {res.summary.get('total_faces')} faces")
                # Also push the updated scene LIVE into the open Blender GUI window if bridge is running!
                try:
                    self.session._call_bridge(
                        {"action": "open_and_frame", "blend_path": str(self.session.blend_path), "shading": "MATERIAL"},
                        timeout_s=30.0,
                    )
                except Exception:
                    pass
                return res
            log(f"  [Repair {attempt + 1}/{max_repairs}] Blender script error: {res.error[:200]}")
            if attempt >= max_repairs:
                return res
            fix_msgs = [
                {
                    "role": "system",
                    "content": (
                        "You are a Blender 4.2 Python (`bpy`) debugger. Fix the exact runtime error in this script "
                        "and return ONLY the complete fixed ```python ... ``` script.\n"
                        f"{BLENDER_42_TECHNICAL_GUIDE}"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"ERROR:\n{res.error}\n\nTRACEBACK:\n{res.traceback[-1800:]}\n\n"
                        f"FAILING SCRIPT:\n```python\n{cur}\n```\n\n"
                        "Fix the error completely and return ONLY the corrected ```python ... ``` script."
                    ),
                },
            ]
            fixed_raw, _ = self._call_nefon(fix_msgs, reasoning_effort="medium", max_tokens=16000)
            cur = _extract_code_block(fixed_raw)
        return res
