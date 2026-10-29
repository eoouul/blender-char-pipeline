# blender-char pipeline

Turns a VRoid/VRM base model plus one reference illustration into a styled, rigged, game-ready anime
character. Blender (headless) does geometry, cloth, rigging and rendering; a local ComfyUI
(Illustrious-XL + ControlNet union + IP-Adapter) repaints rendered views in the reference's art style,
and those paintings are projected back onto the model's UV textures.

```
python3 run_pipeline.py characters/<name>/character.json [--from <stage>] [--only a,b]
```

## Stages

| stage  | script | in -> out |
|---|---|---|
| toon   | `toonify_base.py` | `.glb/.vrm/.fbx` base -> `work/base_toon.blend`: toon materials (palette recolor), radial face normals, inverted-hull outlines, deletes unwanted parts. VRM 0.x is auto-rotated to face -Y. |
| style  | `style_ref.py` | repaints iris + highlight textures in the reference style, sets VRoid `Fcl_*` expression -> `work/character_ref.blend` |
| build  | `build_game.py` | bakes an A-pose as rest pose, cloth-simulates the outfit (coat body, bell sleeves, fallen hood) against collision proxies, skins garments to the armature (k-nearest body weights), adds accessories parented to bones -> `work/game/character_game.blend` |
| polish | `polish.py` | hair strand streaks + angel ring, blush painted into the face texture, tinted outline -> `character_polished.blend` |
| views  | `project_views.py render` | six ortho views (0, ±45, ±90, 180): colour, normalized depth (ControlNet), raw 16-bit depth + `cameras.json` |
| ai     | `ai/comfy_client.py` | per view: img2img of the render, depth + canny ControlNet, IP-Adapter style from the reference -> `work/ai/view_<az>.png` |
| bake   | `project_views.py bake` | rasterizes each material's UV triangles to texel world positions, projects into every AI view with a depth test and silhouette mask, weights by facing^3, dilates seams -> per-material textures in `character_textured.blend` |
| pose   | `pose_render.py` | poses like the reference and renders side-by-side comparison + turnarounds |

Shared helpers live in `bkit.py` (materials, sweeps, cloth, skinning, render helpers, `char_config()`).
Per-character values come from the JSON config via the `CHAR_CONFIG` env var.

## Conventions

- Blender 5.2, run as `blender -b --factory-startup --python <script> -- <args>`; scripts must not rely on UI context.
- Character faces -Y, +Z up, metres. VRoid bones: `J_Bip_C_*`, `J_Bip_L_*`, `J_Bip_R_*`.
- glTF-imported bone tails are guesses: aim limbs with the *child joint's head*, never `pb.tail`.
- Toon look = Diffuse -> Shader to RGB -> constant ColorRamp -> Emission (EEVEE). Outlines = Solidify with
  flipped normals + material offset to an `Outline` material with backface culling.
- Depth images that carry data must be read with `colorspace_settings.name = 'Non-Color'`.

## Licenses of bundled/used assets

- `base/Sendagaya_Shino.glb`, `Vita.glb`, `Victoria_Rubin.glb`, `HairSample_Female.glb`: VRoid sample models, CC0.
- `base/Seed-san.glb`: VRM Public License 1.0 (VirtualCast).
- Illustrious-XL v1.0: SDXL (CreativeML Open RAIL++-M) licence, outputs usable commercially.
  NoobAI-XL was rejected: its licence forbids commercial use of generated output.
- xinsir controlnet-union-sdxl-1.0 and h94 IP-Adapter: Apache 2.0.
- Extracted commercial game assets may be studied locally but are never committed or used as a base (`refmodel/` is git-ignored).
