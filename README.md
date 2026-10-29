# blender-char pipeline

Turns a VRoid/VRM base model plus one reference illustration into a styled, rigged, game-ready anime
character. Blender (headless) does geometry, cloth, rigging and rendering; a local ComfyUI
(Illustrious-XL + ControlNet union + IP-Adapter) repaints rendered views in the reference's art style,
and those paintings are projected back onto the model's UV textures.

```
python3 run_pipeline.py characters/<name>/character.json [--from <stage>] [--only a,b] [--check]
```

The config is validated against `schema/character.schema.json` before any stage runs (stdlib validator in
`config_check.py`, Korean + English messages). Each stage's full Blender output is written to
`characters/<name>/work/logs/<stage>.log`.

| env var | default | meaning |
|---|---|---|
| `BLENDER` | Steam `blender.exe` on Windows (via WSL) | Blender 5.x executable; a native Linux build works too |
| `COMFY_PY` | ComfyUI's Windows venv python | python that runs `ai/comfy_client.py` |
| `COMFY_DIR`, `COMFY_URL` | `C:\Users\aaewo\AI\ComfyUI`, `http://127.0.0.1:8188` | ComfyUI install folder / server |
| `PIPE_RENDER_ENGINE` | `BLENDER_EEVEE` | engine for check renders: `BLENDER_WORKBENCH` on CPU-only machines (textured, no toon ramp; the depth/albedo projection passes fall back to 1-sample Cycles), or `CYCLES`. Saved `.blend` files keep EEVEE |
| `PROJ_TEX` | `1024` | projected texture size in the bake stage |

## 새 캐릭터 만들기 (한국어 안내)

프로그래밍을 몰라도 아래 순서대로 하면 됩니다. 명령어는 WSL(우분투) 터미널에서 이 저장소 폴더로 이동한 뒤 입력합니다.

1. **VRoid Studio 로 캐릭터 만들기.** 머리 모양, 얼굴, 체형을 정합니다. 옷은 기본 옷이면 충분합니다
   (코트·후드·소매·망토·긴 치마 같은 겉옷은 설정의 `outfit.garments` 목록대로 파이프라인이 만듭니다). 파이프라인은 VRoid 모델 구조(`Body`, `Face`, `Hair001`,
   `J_Bip_*` 뼈)를 기준으로 하므로 **VRoid 로 만든 모델**을 쓰세요.
2. **VRM 으로 내보내기.** VRoid Studio 오른쪽 위 *공유/내보내기* → *VRM 내보내기* → VRM 0.0 또는 1.0 아무거나.
   폴리곤 줄이기·텍스처 아틀라스 옵션은 끄는 것을 권장합니다 (재질 이름이 바뀌면 `palette`/`delete` 가 안 맞을 수 있음).
3. **`base/` 폴더에 넣기.** 예: `base/my_girl.vrm`. 파일 이름에 공백·한글이 없으면 더 안전합니다.
4. **참고 그림 넣기.** 원하는 그림체/의상이 담긴 전신 일러스트 1장을 `ref/` 에 넣습니다 (예: `ref/my_girl.png`).
   AI 단계가 이 그림의 그림체를 따라 그립니다. 상업적으로 쓸 거라면 사용 권한이 있는 그림만 쓰세요.
5. **템플릿 복사하기.**
   ```
   cp -r characters/_template characters/my_girl
   ```
6. **`characters/my_girl/character.json` 고치기.** 메모장/VS Code 로 열어서
   - `"base": "base/my_girl.vrm"`, `"reference": "ref/my_girl.png"`
   - 머리·옷 색(`toon.palette`), 눈 색(`face.iris`), 표정(`face.expression`)
   - 입힐 옷 목록(`outfit.garments` — 코트, 소매, 후드, 망토, 치마, 리본, 니삭스 …)과 옷 색(`outfit.colors`)
   - AI 프롬프트(`ai.prompt` — 머리색·옷 설명을 영어 태그로)
   - AI 그림을 입힐 부위(`project`) — 목록의 옷이 실제로 만드는 오브젝트만 가능
   - 게임 엔진용 내보내기 설정(`export` — FBX/GLB/VRM, 폴리곤·텍스처 크기)

   각 항목의 뜻은 [`characters/_template/README.ko.md`](characters/_template/README.ko.md) 에 자세히 있습니다.
7. **설정 검사하기.**
   ```
   python3 run_pipeline.py characters/my_girl/character.json --check
   ```
   틀린 곳이 있으면 어느 줄/키가 왜 틀렸는지 한국어로 알려 줍니다. `OK` 가 나올 때까지 고치세요.
8. **실행하기.**
   ```
   python3 run_pipeline.py characters/my_girl/character.json
   ```
   ai 단계는 ComfyUI 가 켜져 있어야 합니다. ComfyUI 없이 모양만 먼저 보려면
   `--only toon,style,build,polish` 처럼 단계를 골라 실행하세요. 중간부터 다시 하려면 `--from bake`.
9. **결과 보기.** `characters/my_girl/work/` 아래:
   - `renders/` — 단계별 확인용 그림 (`base_contact.png`, `ref_compare.png`, `final_pose_compare.png` …)
   - `game/character_parts.blend` — 최종 모델, 부품별로 나뉨 (Blender 로 열기). `renders/parts/` 에 부품별 그림
   - `export/` — 게임 엔진용 파일: `<이름>.fbx`(Unity), `<이름>_unreal.fbx`, `<이름>.glb`, `<이름>.vrm`(VRM 애드온이 있을 때),
     `textures/`, 결과 요약 `report.json`
   - `logs/` — 단계별 전체 로그 (문제가 생기면 여기부터 확인)

## 문제 해결

| 증상 | 원인 / 해결 |
|---|---|
| `설정 파일에 문제가 N개 있습니다` | 메시지에 나온 키를 고치세요. 색은 `#RRGGBB`, 표정 이름은 `README.ko.md` 표에 있는 것만, JSON 에는 주석·마지막 쉼표 금지. |
| `Blender을 찾을 수 없습니다` | `BLENDER=/경로/blender python3 run_pipeline.py ...` 로 Blender 5.x 경로를 지정하세요. |
| `stage failed: ...` | 같이 출력되는 `전체 로그` 파일(`work/logs/<단계>.log`)의 `Traceback` 아래를 확인하세요. |
| `KeyError: 'Body'` / `'Hair001'` / `'J_Bip_C_Head'` | VRoid 모델이 아니거나 내보낼 때 오브젝트 이름이 바뀌었습니다. VRoid Studio 에서 다시 VRM 내보내기. |
| 캐릭터가 뒤를 보고 있음 | 캐릭터는 -Y 방향(정면)을 봐야 합니다. VRM 0.x 는 자동으로 돌려 주지만, 다른 경로로 변환한 glb/fbx 는 Blender 에서 Z축 180° 회전 후 다시 내보내세요. |
| 팔·옷이 이상하게 꺾임 | glTF 에서 가져온 뼈 끝(tail)은 추정값입니다. 코드를 고칠 때는 `pb.tail` 대신 **자식 관절의 head** 로 방향을 잡아야 합니다. |
| 렌더가 검거나 하얗게 나옴 / GPU 오류 | GPU 가 없는 PC 는 `PIPE_RENDER_ENGINE=BLENDER_WORKBENCH` 로 실행하세요 (툰 음영 없이 텍스처만 보임). 툰 느낌 확인은 EEVEE(기본값)에서. |
| 외곽선이 없음 / 안쪽이 검게 보임 | 외곽선은 뒤집힌 법선 Solidify + `Outline` 재질(뒷면 컬링)입니다. 재질 슬롯이나 모디파이어 순서를 손으로 바꾸지 마세요. |
| bake 결과 색이 엉뚱하게 번짐 | 깊이 이미지는 `Non-Color` 로 읽어야 합니다 (코드 수정 시 주의). `project` 에 `Face` 나 작은 장식을 넣었다면 빼 보세요. |
| ai 단계가 `no output for view ...` | ComfyUI 가 켜져 있는지(127.0.0.1:8188), 모델 파일 이름이 맞는지 `work/logs/ai_<방향>.log` 를 확인하세요. |
| `'Hood' is only built by the 'hood_down' garment ...` | `project` 에 넣은 오브젝트를 만드는 옷이 `outfit.garments` 에 없습니다. 옷을 추가하거나 `project` 에서 빼세요. |
| `unknown key — did you mean: length?` (garments) | 옷마다 쓸 수 있는 `params` 가 다릅니다. `README.ko.md` 의 옷 표를 보세요. |
| 부품 이름이 `Misc_...` 로 나옴 (parts) | 이름 규칙이 없는 오브젝트입니다. VRoid 재질이면 `parts.material_parts` 에 `["재질이름 일부", "부품이름"]` 규칙을 추가하세요. |
| `report.json` 의 `vrm` 이 `skipped` | VRM 내보내기는 Blender 에 VRM 애드온이 설치돼 있어야 합니다. FBX/GLB 는 그대로 만들어집니다. |
| 색 바꾸기(`palette`)가 적용 안 됨 | 키는 **재질 이름의 일부**여야 합니다 (`HAIR`, `Tops` …). `work/logs/toon.log` 에 `[toon] recolor ...` 줄이 있는지 보세요. |

## Tests

```
tests/run_stage_smoke.sh                                   # config tests + every stage on base/Sendagaya_Shino.glb
BLENDER=/opt/blender/blender PIPE_RENDER_ENGINE=BLENDER_WORKBENCH tests/run_stage_smoke.sh   # CPU-only
python3 -m unittest tests/test_config.py                  # schema/validator only, no Blender
```

`tests/run_smoke.py` runs each stage through `run_pipeline.py` on the template config and asserts outputs and
invariants: meshes have faces, one VRoid armature, `toon.delete` faces gone, expression shape keys set; every object
of every listed garment exists, skinned garments are bound to the armature with every vertex weighted and bone
garments are parented to their bone; `cameras.json` has the 6 views and depth/albedo passes are real; projected
textures exist, are used and cover the mesh; every part is named, in its `Part_<category>` collection, on the shared
armature and rendered, with no `Misc_*` leftovers; the export has no failures, valid FBX/GLB headers, textures within
`max_texture`, and the GLB re-imports with its meshes bound to one armature; renders are not empty. A second
build-only pass on `characters/capelet_demo` covers the remaining garment types (all 10 are built). The ai stage
is replaced by copying the `init_*.png` renders as fake AI views (bake round trip) unless `PIPE_TEST_AI=1`.
`PROJ_TEX` defaults to 128 and `export.max_texture` to 256 in the test. CI (`.github/workflows/smoke.yml`) runs the same script on every pull
request with Linux Blender 5.2 and `PIPE_RENDER_ENGINE=BLENDER_WORKBENCH`.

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
| parts  | `split_parts.py` | splits bundled meshes by material (`parts.split_objects`, `parts.material_parts`) and names every part by convention, one collection per category, per-part renders -> `character_parts.blend`, `renders/parts/` |
| pose   | `pose_render.py` | `character_parts.blend`: poses like the reference (cloth re-draped) and renders side-by-side comparison + turnarounds |
| export | `export_game.py` | `character_parts.blend` -> `work/export/` (settings: `export` block): engine-ready FBX (Unity + Unreal), GLB, VRM (if the VRM add-on is installed), albedo PNGs, `report.json`, `unity_toon_materials.json` |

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
