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
| hair   | `hair_gen.py` | `character_ref.blend` -> `work/character_hair.blend` + `work/hair_atlas.png`: procedural hair clumps (bangs / sidelocks / back / ahoge) with a painted strand atlas, skinned to the head + VRoid hair chains. Runs only when the config has a `hair` block. See [Hair](#hair). |
| build  | `build_game.py` | bakes an A-pose as rest pose, cloth-simulates the outfit (coat body, bell sleeves, fallen hood) against collision proxies, skins garments to the armature (k-nearest body weights), adds accessories parented to bones -> `work/game/character_game.blend` |
| polish | `polish.py` | hair strand streaks + angel ring (VRoid hair only; skips `hair_gen` materials), blush painted into the face texture, tinted outline -> `character_polished.blend` |
| views  | `project_views.py render` | six ortho views (0, ±45, ±90, 180): colour, normalized depth (ControlNet), raw 16-bit depth + `cameras.json` |
| ai     | `ai/comfy_client.py` | per view: img2img of the render, depth + canny ControlNet, IP-Adapter style from the reference -> `work/ai/view_<az>.png` |
| bake   | `project_views.py bake` | rasterizes each material's UV triangles to texel world positions, projects into every AI view with a depth test and silhouette mask, weights by facing^3, dilates seams -> per-material textures in `character_textured.blend` |
| pose   | `pose_render.py` | poses like the reference and renders side-by-side comparison + turnarounds |

Linux / cloud: `PIPE_BLENDER=/path/to/blender` runs a native Blender (no `wslpath`), and
`PIPE_RENDER_ENGINE=BLENDER_WORKBENCH` (or `BLENDER_EEVEE`) picks the render engine for every check render.

## Hair

`hair_gen.py` replaces VRoid's gradient hair with game-style hair: many swept clumps with a lens (crescent)
cross-section and a procedurally *painted* strand atlas (`hair_tex.py`, pure numpy): per-strand hue/value
variation, wobbly strand partitions, thin dark lines on strand boundaries + fine dark hairs, thin light
lines, dark roots / light tips gradients, clump-edge falloff, and a broken angel ring of pointed highlight
spikes with a shadow band under it.

- **Head measurement**: `J_Bip_C_Head` + Face mesh bounds give the head height `HH` (chin -> crown), the unit for
  all lengths/widths. A radial skull shell is ray-cast from the Face/head-weighted Body faces; a polar body
  envelope (arms excluded) keeps long hair outside the shoulders and back.
- **Clumps** grow from scalp roots: a small integrator follows the scalp tangent, bends under gravity
  (`gravity`, `stiff_len`), drapes back/front around the shoulders (`drape`, `fan`) and stops at the `tip`
  height; then the path is smoothed, waved (`wave`, `sway`, `curl`) and swept. Neighbouring clumps get staggered
  heights (`stack`) so overlaps stack instead of z-fighting. Blunt cuts: `tip_width` ~0.5 + short `taper`.
- **UVs**: u across the clump into one of N atlas slots, v along it. v is *ring locked*: a fixed world band
  around the angel-ring height maps to the painted ring, so every clump shows the ring at the same height.
  A scalp cap (replace mode) uses the periodic cap band of the atlas.
- **Skinning**: root -> `J_Bip_C_Head`, the rest -> the two nearest hair chains under the head
  (`J_Sec_Hair*`, `HairJoint-*`, ...), mapped by length fraction, so VRM spring bones still move it.
- **Material**: same toon graph as `toonify_base.py` (Diffuse -> ShaderToRGB -> constant ramp -> tex x shade_tint
  -> Emission) + inverted-hull `Outline`. Materials are tagged `hair_gen` so `polish.py` does not add its
  procedural streaks on top.
- **Modes** (`hair.mode`): `replace` hides the VRoid hair mesh and adds clumps + cap; `augment` keeps it and adds
  clumps on top (and repaints it, `repaint_base`); `texture_only` just repaints the VRoid hair textures with the
  same painter, following each UV island's own strand direction (VRoid's overlapping card layout is painted
  as one shared strip; the HairBack scalp texture gets a crown-radial mapping).

```jsonc
"hair": {
  "mode": "replace",            // replace | augment | texture_only
  "seed": 7,
  "palette": {"base": "#dfe3f0", "root": "#a4abc6", "tip": "#eef0f8", "shade": "#9ea6c4", "alt": "#d2d3ec",
              "line_dark": "#7d84a3", "line_light": "#fbfcff", "highlight": "#ffffff"},  // default: from toon.palette.HAIR
  "texture": {"strands": [7, 11], "ring": true, "line_w": [0.08, 0.14]},     // see hair_tex.DEFAULT_OPTS
  "atlas": {"size": 2048, "slots": 8},
  "bangs":     {"count": 17, "spread_az": 52, "width": 0.12, "tip": 0.5, "side_drop": 0.04, "taper": 0.12, "tip_width": 0.45},
  "sidelocks": {"count": 2, "tip": -1.4, "tip_width": 0.35},
  "back":      {"count": 26, "layers": 2, "tip": -2.3, "taper": 0.06, "tip_width": 0.55, "wave": 0.01},
  "ahoge":     {"count": 1, "length": 0.3},           // a group can be disabled with false
  "cap": {"offset": 0.035},
  "skin": {"max_dist": 0.2, "blend_chains": 2}
}
```
Widths, lengths, offsets and `tip` are in head heights; `tip` is measured from the chin (negative = below it).
All group keys and defaults are in `DEF_GROUP` / `GROUPS` at the top of `hair_gen.py`.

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
