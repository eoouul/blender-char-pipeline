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
| build  | `build_game.py` | bakes an A-pose as rest pose, builds the outfit listed in `outfit.garments` from the garment library, cloth-simulates it layer by layer against collision proxies, skins garments to the armature (k-nearest body weights), parents rigid accessories to bones -> `work/game/character_game.blend` |
| polish | `polish.py` | hair strand streaks + angel ring, blush painted into the face texture, tinted outline -> `character_polished.blend` |
| views  | `project_views.py render` | six ortho views (0, ±45, ±90, 180): colour, normalized depth (ControlNet), raw 16-bit depth + `cameras.json` |
| ai     | `ai/comfy_client.py` | per view: img2img of the render, depth + canny ControlNet, IP-Adapter style from the reference -> `work/ai/view_<az>.png` |
| bake   | `project_views.py bake` | rasterizes each material's UV triangles to texel world positions, projects into every AI view with a depth test and silhouette mask, weights by facing^3, dilates seams -> per-material textures in `character_textured.blend` |
| pose   | `pose_render.py` | poses like the reference and renders side-by-side comparison + turnarounds |
| export | `export_game.py` | `character_textured.blend` -> `work/export/`: engine-ready FBX (Unity + Unreal), GLB, VRM (if the VRM add-on is installed), albedo PNGs, `report.json`, `unity_toon_materials.json` |

Shared helpers live in `bkit.py` (materials, sweeps, cloth, skinning, render helpers, `char_config()`).
Per-character values come from the JSON config via the `CHAR_CONFIG` env var.

## Game export

`export_game.py <blend> <export_dir> [key=value ...]` undoes the EEVEE-only tricks so engines get plain data:

- `Outline` solidifiers and their outline material slots are removed (outline width/colour go to `unity_toon_materials.json`).
- Every other modifier except `Armature` is applied with shape keys preserved: garment `Thick` (lining kept), `FaceNormals`
  (radial face normals become custom normals), `Subsurf` per the triangle budget.
- Object transforms are applied, bone-parented accessories become skinned to their bone, bone weights are limited to 4.
- Each material's lit colour (toon ramp forced to "lit") is baked with Cycles to `textures/<material>_albedo.png`
  (alpha kept, MASK/BLEND detected); the shade colour is measured with the ramp forced to "shade". Materials are rewired
  to Principled BSDF + albedo so FBX/glTF carry them; flat-colour materials keep a base-colour parameter.
- `report.json`: triangles per object/total vs budget, bones, shape keys, materials, texture sizes, warnings.
- `unity_toon_materials.json`: per material lilToon / UTS2 starting values (main texture/colour, shade colour,
  half-lambert shade border converted from the ramp threshold under the scene's sun, outline width/colour).

`"export"` config block (all optional): `subsurf` (`"auto"` keeps it while total tris <= `max_tris`, `0` drops, `n` = levels),
`max_tris` (80000), `join` (false), `max_texture` (2048), `max_influences` (4), `fbx` (`["unity", "unreal"]`),
`gltf`, `vrm`, `face_normals`, `save_blend` (true). The Unity FBX bakes the axis conversion (no -90 X root rotation) and
unit scale; the Unreal FBX keeps FBX units and names the armature `Armature` so UE does not add a root bone.

## Garment library (`garments/`)

One module per garment type, each with `build(ctx, params) -> list[objects]` (plus optional `finish()` for
thickness/trims after every sim settled). `ctx` (`garments.Ctx`) is the measured rest-pose body: bone heads,
radial envelopes (`ENV_T` torso, `ENV_C` torso + upper arms, `env_at()`), collision proxies/collections,
cached toon materials from the palette, the outline material, plus anchors garments leave for each other
(`waist`, `collar_front`) and the attach list (`ctx.skin()` k-nearest weights / `ctx.bone()` rigid parent).

```json
"outfit": {
  "colors": {"coat": ["#f7f7fb", "#c6c8dc"], "...": "palette roles: [base, shade]"},
  "garments": [
    {"type": "open_coat", "params": {"length": 0.07, "off_shoulder": true}},
    {"type": "hood_down", "layer": 2},
    {"type": "ribbon_tie", "params": {"colors": {"ribbon": ["#c8344a", "#86192e"]}}}
  ]
}
```

| type | kind | params (all optional) |
|---|---|---|
| `open_coat` | cloth, layer 0 | `length` (hem below knee, m), `gap` [top, hem] front opening deg, `off_shoulder`, `ease`, `flare`, `button` |
| `bell_sleeves` | cloth, layer 0 | `radii` [4 min radii], `start`, `overhang`, `cuff` (fraction), `gems`, `seams` |
| `hood_down` | cloth, layer 1 | `depth`, `opening`, `rim`, `bulge` |
| `cape` | cloth, layer 1 | `length`, `side_length`, `max_slant`, `gap`, `clearance`, `trim` |
| `long_skirt_overlay` | cloth, layer 0 | `length` (fraction waist -> floor), `pleats`, `pleat_depth`, `ease`, `flare`, `rise`, `hem_trim` |
| `stand_collar` | rigid (neck) | `below`, `above`, `trim`, `button` |
| `brooch_bolo` | rigid (upper chest) | `drop`, `cords`, `cord_length` |
| `ribbon_tie` | rigid (neck / upper chest) | `size`, `tail_length`, `tilt` |
| `belt_chain` | rigid (spine) | `width`, `chain`, `charms`, `sag` |
| `thigh_highs` | shell (body weights) | `top` (knee 0 .. hip 1), `offset`, `band` |

Every garment also takes `colors` ({role: palette key or [base, shade]}). Layers: each layer's cloth settles
before the next is built; higher layers collide with the body plus all settled cloth, so put a garment on a
higher `layer` to wear it over another (e.g. a coat over `long_skirt_overlay`). Rigid garments default to layer 2.
Without `outfit.garments` the silver_coat outfit is built.

Skinning: `ctx.skin(ob, 'torso')` (coat body, hood, cape, skirt, trims: k=12 nearest body vertices with no arm/hair
weight) or `ctx.skin(ob, 'arm')` (sleeves, cuff gems: arm vertices only). Every gridded cloth garment stores
`ob['grid'] = [rows, cols]` (row 0 = pinned edge) for the pose-time re-drape in `pose_render.py`.

Check renders without a GPU: `PIPE_RENDER_ENGINE=BLENDER_WORKBENCH` (default `BLENDER_EEVEE`) switches
`toonify_base.py`, `style_ref.py` and `build_game.py` renders to Workbench; saved .blend files keep EEVEE.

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
