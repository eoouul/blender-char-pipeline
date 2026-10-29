# character.json 필드 설명 (템플릿)

이 폴더를 통째로 복사해서 새 캐릭터를 만듭니다.

```
cp -r characters/_template characters/내캐릭터
python3 run_pipeline.py characters/내캐릭터/character.json --check   # 설정 검사만
python3 run_pipeline.py characters/내캐릭터/character.json           # 전체 실행
```

결과물은 `characters/내캐릭터/work/` 에 생깁니다 (git에는 올라가지 않음).
각 단계의 전체 로그는 `work/logs/<단계>.log` 에 있습니다.

JSON에는 주석을 쓸 수 없습니다. 메모를 남기고 싶으면 `"_메모": "..."` 처럼 **밑줄(_)로 시작하는 키**를 쓰세요.
파이프라인은 이런 키를 무시합니다. 모든 키는 `schema/character.schema.json` 에 정의되어 있고,
실행 전에 자동으로 검사됩니다. 오타가 있으면 한국어/영어로 어디가 틀렸는지 알려 줍니다.

---

## 기본 경로

| 키 | 예시 | 설명 |
|---|---|---|
| `name` | `"my_character"` | 캐릭터 이름 (참고용, 생략 가능). |
| `base` | `"base/Sendagaya_Shino.glb"` | **베이스 모델** 경로 (저장소 폴더 기준). VRoid에서 내보낸 `.vrm` / `.glb`, VRM 1.0 모델, BOOTH·VRChat 아바타의 `.fbx`, 또는 `.blend` 를 `base/` 폴더에 넣고 그 경로를 적습니다. **필수.** |
| `reference` | `"ref/reference.webp"` | **참고 그림** 경로 (`.png` / `.jpg` / `.webp`). 그림체(AI 스타일), 비교 렌더에 쓰입니다. **필수.** |

> VRoid 모델은 이 템플릿 그대로 쓰면 됩니다 (`Body`, `Face`, `Hair001` 오브젝트, `J_Bip_*` 뼈를 자동으로 알아봄).
> **BOOTH 에서 산 VRChat 아바타(FBX)나 다른 모델**은 [`characters/_booth_template`](../_booth_template/README.ko.md) 을
> 복사하세요. 그쪽의 `import` 블록이 크기(cm → m)·방향·몸/얼굴/머리 메시·텍스처·뼈 이름을 맞춰 줍니다.
> 뼈 이름은 VRoid, Unity/VRChat(`Hips`, `LeftUpperArm`, `UpperArm.L`), Mixamo, MMD(`頭`, `首`, `腕`, `ひじ`, `足` …),
> Bip001 을 자동으로 알아보고, 모르는 이름이면 뼈 구조와 위치로 찾습니다 (`rig_map.py`).

---

## 색상 쓰는 법

모든 색은 `"#RRGGBB"` 형식입니다 (예: 흰색 `"#ffffff"`, 검정 `"#000000"`, 하늘색 `"#87ceeb"`).
`"white"` 같은 색 이름이나 3자리 `"#fff"` 는 안 됩니다. 색상 코드는 아무 그림 프로그램의 스포이드나
구글 "color picker" 로 얻을 수 있습니다.

---

## `toon` — 툰 재질 / 색 바꾸기 (toon 단계)

| 키 | 예시 | 설명 |
|---|---|---|
| `delete` | `["AccessoryNeck"]` | 지우고 싶은 부분. **재질 이름에 이 글자가 들어간 면을 모두 삭제**합니다. 예: 목 장식(`AccessoryNeck`), 두 번째 머리 재질(`HAIR_02`). 재질 이름은 `work/logs/toon.log` 또는 Blender 에서 확인. |
| `arm` | `0` | toon 미리보기에서 팔을 T포즈에서 내리는 각도(도). **0 권장** — build 단계가 직접 A포즈를 만듭니다. 생략하면 68. |
| `shade_tint` | `[0.80, 0.82, 0.94]` | 그림자 쪽에 곱하는 색 (R, G, B 각각 0~1). 1에 가까울수록 그림자가 옅고, B를 높이면 푸른 그림자. |
| `palette` | 아래 참고 | 원래 텍스처의 명암은 살리고 **색만 바꾸기**. |
| `no_outline` | `["(?i)eye\|cheek"]` | 외곽선을 넣지 않을 재질 (정규식 목록). VRoid 눈·얼굴 장식은 자동. |
| `face_center` | `[0, 0.01, 0.075]` | 얼굴 음영용 둥근 법선의 중심 (머리 관절에서의 거리, m). VRoid 기본값; 다른 모델은 눈 높이 + 1 cm 쯤으로. |

`palette` 는 `"재질 이름 일부": [어두운색, ..., 밝은색]` 입니다. 색은 2개 이상, **어두운 것부터 밝은 것 순서**로 적습니다.
키는 세 가지로 쓸 수 있습니다:

- `"HAIR"` — 재질 이름에 이 글자가 들어가면 (VRoid 방식, 대소문자 구분)
- `"material:(?i)skirt|pants"` — 재질 이름이 정규식에 맞으면
- `"object:(?i)^hair"` — 그 재질을 쓰는 **모든** 메시의 이름이 정규식에 맞으면 (BOOTH 아바타처럼 메시가 나뉜 모델)

```json
"palette": {
  "HAIR": ["#a9b0cc", "#d5dae9", "#eff1f8", "#ffffff"],   // 머리: 은발
  "Tops": ["#121216", "#1b1b22", "#272730", "#363642"],   // 상의: 검정
  "FaceBrow": ["#9d8f9c", "#b8acb6", "#cfc5cc"]           // 눈썹
}
```
(위의 `//` 설명은 이 문서에서만 쓴 것입니다. 실제 JSON 파일에는 넣지 마세요.)

VRoid 재질 이름에 자주 쓰이는 글자: `HAIR`(머리), `Tops`(상의), `Bottoms`(하의), `Shoes`(신발),
`Body_00_SKIN`(피부), `FaceEyeline`(아이라인), `FaceEyelash`(속눈썹), `FaceBrow`(눈썹), `EyeIris`(눈동자).

---

## `face` — 눈과 표정 (style 단계)

### `iris` — 눈동자 색

위에서 아래로 그라데이션으로 칠해집니다. 빠진 키는 기본값을 씁니다.
**`iris` (또는 `iris_texture` / `iris_material`) 가 있을 때만** 다시 칠합니다. 없으면 원래 눈을 그대로 둡니다.

| 키 | 예시 | 설명 |
|---|---|---|
| `iris_texture` | `"EyeIris"` | 다시 칠할 눈동자 **이미지 이름** (정규식). 기본 `EyeIris` (VRoid). |
| `iris_material` | `"(?i)eye"` | 대신 이 재질의 첫 텍스처를 눈동자로 씀. |
| `highlight_texture` / `highlight_material` | `"EyeHighlight"` | 눈 하이라이트 이미지 (없으면 건너뜀). |
| `iris_layout` | `"auto"` | `pair` = 한 장에 두 눈(VRoid), `single` = 한 장에 눈 하나, `auto` = 투명도로 판단. |

| 키 | 위치 |
|---|---|
| `dark` | 눈동자 위쪽 (가장 어두운 부분) |
| `mid` | 위-가운데 |
| `light` | 아래-가운데 |
| `pale` | 눈동자 아래쪽 (가장 밝은 부분) |
| `ring` | 눈동자 테두리 |
| `pupil` | 동공 |

### `expression` — 표정

`"표정 이름": 세기(0~1)` 입니다. 여러 개를 섞을 수 있습니다. 0 = 없음, 1 = 최대.

```json
"expression": {"MTH_A": 0.3, "EYE_Joy": 0.2}
```

사용 가능한 이름 (VRoid `Fcl_` 표정, 앞의 `Fcl_` 는 빼고 적기):

| 분류 | 이름 |
|---|---|
| 전체(ALL) | `ALL_Angry` 화남, `ALL_Fun` 즐거움, `ALL_Joy` 기쁨, `ALL_Sorrow` 슬픔, `ALL_Surprised` 놀람 |
| 눈썹(BRW) | `BRW_Angry`, `BRW_Fun`, `BRW_Joy`, `BRW_Sorrow`, `BRW_Surprised` |
| 눈(EYE) | `EYE_Natural`, `EYE_Angry`, `EYE_Close` 감기, `EYE_Close_R`, `EYE_Close_L` 윙크, `EYE_Joy`, `EYE_Joy_R`, `EYE_Joy_L`, `EYE_Sorrow`, `EYE_Surprised`, `EYE_Extra` |
| 입(MTH) | `MTH_Up`, `MTH_Down`, `MTH_Angry`, `MTH_Neutral`, `MTH_Fun`, `MTH_Joy`, `MTH_Sorrow`, `MTH_Surprised`, 입모양 `MTH_A` 아, `MTH_I` 이, `MTH_U` 우, `MTH_E` 에, `MTH_O` 오 |
| 송곳니(HA) | `HA_Fung1`, `HA_Fung1_Low`, `HA_Fung1_Up`, `HA_Fung2`, `HA_Fung2_Low`, `HA_Fung2_Up` |
| 기타 | `EyeExtra_On` |

> 같은 부위(예: `EYE_Close` 와 `EYE_Surprised`)를 둘 다 크게 주면 얼굴이 깨질 수 있습니다. 0.2~0.5 정도로 조금씩 섞으세요.

### `shape_keys` — 셰이프키 이름으로 표정 (VRoid 가 아닌 모델)

`"셰이프키 이름": 세기(0~1)`. 그 셰이프키가 있는 **모든 메시**에 적용됩니다. VRChat 아바타는 보통
`vrc.v_aa`(아), `vrc.v_ih`, `vrc.v_ou`, `vrc.blink` 같은 이름, MMD 모델은 `あ`, `まばたき` 같은 이름입니다.
이름은 Blender 의 셰이프키 목록이나 `work/logs/style.log` 에서 확인하세요 (없는 이름이면 경고가 남습니다).

```json
"shape_keys": {"vrc.v_aa": 0.35, "eye_smile": 0.25}
```

### `skin_material` — 볼터치를 칠할 얼굴 피부 재질

정규식. 기본은 VRoid `Face_00_SKIN`, 없으면 볼 위치를 가장 많이 덮는 얼굴 메시의 재질을 자동으로 고릅니다.

---

## `outfit` — 입힐 옷과 옷 색 (build 단계)

VRoid 기본 옷 위에 **옷 라이브러리(`garments/`)** 의 옷을 입힙니다. 천으로 된 옷(코트, 소매, 후드, 망토, 긴 치마)은
물리 시뮬레이션으로 몸에 자연스럽게 걸치고, 장식(칼라, 브로치, 벨트, 리본)은 뼈에 붙습니다.

### `colors` — 색 이름표 (팔레트)

`"이름": [밝은 쪽 색, 그림자 쪽 색]` (**정확히 2개**). 옷들은 기본으로 아래 이름을 씁니다. 빠진 이름은 기본색을 씁니다.
새 이름(예: `"navy": ["#2c3550", "#1b2136"]`)을 만들어 두고 옷의 `params.colors` 에서 그 이름으로 부를 수도 있습니다.

| 이름 | 기본으로 쓰는 곳 |
|---|---|
| `coat` | 코트·망토 겉감, 소매, 후드 겉면 |
| `lining` | 코트·후드·망토 안감, 소매 끝동 |
| `lining_dark` | 소매 안쪽 |
| `trim` | 금색 테두리, 브로치 테, 버클, 체인 |
| `gem` | 브로치·소매 보석 |
| `black` | 스탠드 칼라, 벨트, 코트 단추, 긴 치마·니삭스 기본색 |

### `garments` — 입힐 옷 목록

순서대로 만들어집니다. 각 항목은 `{"type": "옷 종류", "params": {...}}` 이고 `params` 는 생략할 수 있습니다
(생략한 값은 기본값). `garments` 를 아예 빼면 silver_coat 의 옷(코트·소매·후드·칼라·브로치·벨트)이 만들어집니다.

```json
"garments": [
  {"type": "cape", "params": {"length": 0.17, "colors": {"outer": "navy", "lining": ["#b7344a", "#7a1f31"]}}},
  {"type": "stand_collar", "params": {"button": false}},
  {"type": "ribbon_tie"}
]
```

길이 단위는 **미터**(0.1 = 10 cm), 각도는 **도**입니다. `true`/`false` 는 켜기/끄기.
모든 옷은 `colors`(아래 "색 역할")와 `frames`(천 시뮬레이션 프레임 수, 클수록 오래 늘어짐)를 받습니다.
`"layer": 0/1/2` 로 겹치는 순서를 바꿀 수 있습니다 (0 = 몸 위의 천, 1 = 0층 천 위에 걸치는 천, 2 = 장식).

| `type` | 만드는 것 (오브젝트) | `params` | 색 역할 (`colors`) |
|---|---|---|---|
| `open_coat` | 앞이 열린 코트 (`Coat`, `CoatButton`) | `length` 무릎 아래로 내려오는 길이, `gap` [위, 밑단] 앞트임 각도, `off_shoulder` 어깨 드러내기, `ease` 몸과의 간격, `flare` 밑단 퍼짐, `button` 단추 | `coat`, `lining`, `trim`, `button` |
| `bell_sleeves` | 끝이 넓은 소매 (`Sleeve.L`, `Sleeve.R`, `CuffGems`) | `radii` 소매 굵기 4개 [시작, 35%, 70%, 끝], `start` 윗팔 어디서 시작(0~1), `overhang` 손끝 너머 길이, `cuff` 끝동 비율(0~1), `gems` 보석, `seams` 솔기 위치들 | `sleeve`, `cuff`, `inner`, `trim`, `gem` |
| `hood_down` | 등 뒤로 넘긴 후드 (`Hood`) | `depth` 등으로 늘어지는 길이, `opening` 앞 벌어짐 각도, `rim` 목에서 떨어진 거리, `bulge` 부풀기 | `inner`, `outer`, `trim` |
| `stand_collar` | 세운 칼라 (`StandCollar`, `CollarTrim`, `CollarButton`) | `below` / `above` 목 관절 아래/위 높이, `button` 단추, `trim` 테두리 | `cloth`, `trim` |
| `brooch_bolo` | 가슴 브로치 + 끈 (`BroochFrame`, `BroochGem`, `BroochShine`, `BoloCords`) | `drop` 목에서 내려온 거리, `cords` 끈, `cord_length` 끈 길이 | `frame`, `gem` |
| `belt_chain` | 벨트 + 버클 + 체인 (`Belt`, `Buckle`, `Chain`) | `width` 벨트 폭(절반), `chain` 체인, `charms` 장식 달 구슬 번호(0~25), `sag` 체인 처짐 | `belt`, `metal` |
| `cape` | 짧은 어깨 망토 (`Cape`) | `length` 앞뒤 길이, `side_length` 팔 위 길이, `max_slant` 최대 경사 길이, `gap` 앞트임 각도, `clearance` 몸과의 여유, `trim` 금테 | `outer`, `lining`, `trim` |
| `long_skirt_overlay` | 기본 치마 위 긴 주름치마 (`Skirt`) | `length` 허리~바닥 중 비율(0~1), `pleats` 주름 수, `pleat_depth` 주름 깊이, `ease`, `flare`, `rise` 허리선 높이, `hem_trim` 밑단 금테 | `skirt`, `inner`, `trim` |
| `ribbon_tie` | 목 리본 (`RibbonTie`) | `size` 크기 배율, `tail_length` 꼬리 길이, `tilt` 리본 각도 | `ribbon` |
| `thigh_highs` | 니삭스 (`ThighHighs`) | `top` 높이 (0 = 무릎, 1 = 엉덩이), `offset` 피부와의 간격, `band` 윗단 밴드 폭 | `sock`, `band` |

**색 역할(`colors`)** 에는 위 `colors` 표의 이름(예: `"coat"`) 또는 직접 `["#밝은색", "#그림자색"]` 을 넣습니다.

```json
{"type": "thigh_highs", "params": {"top": 0.35, "colors": {"sock": ["#f2f2f6", "#b9bccc"], "band": "coat"}}}
```

> 옷 이름이나 `params` 이름이 틀리면 `--check` 가 "혹시 이것? / did you mean" 으로 알려 줍니다.
> 망토 위에 코트처럼 **겹쳐 입는 옷**은 `layer` 가 더 큰 쪽이 바깥입니다.

### `proportions` — 체형 조정

| 키 | 기본값 | 설명 |
|---|---|---|
| `skirt_scale` | `1.75` | VRoid 기본 치마 길이를 몇 배로 늘릴지 (1 = 그대로) |
| `hair_scale` | `1.5` | 어깨 아래 머리카락 길이를 몇 배로 늘릴지 (1 = 그대로) |
| `skirt_material` | `"Bottoms"` | `skirt_scale` 이 늘릴 치마 재질 (정규식). VRoid 가 아닌 모델은 보통 두 배율 모두 1 로 두세요. |

옷은 **몸 메시**(`import.body_mesh`, VRoid 는 `Body`)를 재서 맞춥니다. 뼈 이름은 상관없습니다.

---

## `polish` — 머리 결 / 볼터치 (polish 단계)

| 키 | 기본값 | 설명 |
|---|---|---|
| `hair` | `true` | 머리 재질에 가는 결 + 천사의 고리 하이라이트 |
| `blush` | `0.30` | 얼굴 피부 텍스처에 칠하는 볼터치 세기 (0 = 끄기) |
| `cheek_offset` | `[0.045, 0.005]` | 볼터치 중심: 머리 관절에서 [옆, 위] 거리(m). VRoid 기본값; 다른 모델은 `face_sheet.png` 를 보고 조정 |

---

## `ai` — AI 다시 그리기 (ai 단계, ComfyUI 필요)

6방향으로 렌더한 그림을 AI(ComfyUI)가 참고 그림의 그림체로 다시 그립니다.

| 키 | 예시 | 설명 |
|---|---|---|
| `prompt` | `"masterpiece, ..., white coat, ..."` | 모든 방향에 공통으로 쓰는 **영어 태그** (Danbooru 스타일, 쉼표로 구분). 머리색·옷·색을 캐릭터에 맞게 바꾸세요. |
| `view_prompts` | `{"0": "from front", ...}` | 방향별로 덧붙이는 태그. 키는 `"0"`(정면), `"45"`, `"-45"`(3/4), `"90"`, `"-90"`(옆), `"180"`(뒤) 만 가능. **적은 방향만** 다시 그립니다. |
| `seed` | `1` | 난수 번호. 같은 번호 = 같은 그림. 결과가 마음에 안 들면 바꿔 보세요. |
| `denoise` | `0.6` | AI가 렌더를 얼마나 바꿀지 (0 = 그대로, 1 = 완전히 새로). 보통 0.5~0.65. 높으면 그림체는 강해지지만 모양이 어긋남. |
| `cn_strength` | `0.7` | 깊이(형태) 유지 강도 (0~2). 높을수록 모델 모양을 잘 따름. |
| `cn_end` | `0.8` | 형태 가이드를 그리는 과정의 몇 %까지 쓸지 (0~1). |
| `edge_strength` | `0.5` | 윤곽선 유지 강도 (0~2). 높을수록 옷 경계·실루엣이 정확. |
| `ip_weight` | `0.55` | 참고 그림 그림체를 얼마나 따라 할지 (0~2). 너무 높으면 참고 그림의 구도까지 따라 함. |

---

## `project` — AI 그림을 입힐 오브젝트 (bake 단계)

AI가 다시 그린 그림을 **텍스처로 입힐 오브젝트 이름 목록**입니다. 목록에 없는 오브젝트는 원래 색을 유지합니다.
이름은 대소문자까지 정확해야 하고, **`outfit.garments` 에 그 옷이 있어야** 합니다 (예: `Cape` 는 `cape` 옷이 있을 때만).
`import` 블록이 있는 설정(VRoid 가 아닌 모델)은 아래 표 밖의 이름(베이스의 메시 이름)도 쓸 수 있습니다.

| 이름 | 무엇 |
|---|---|
| `Body` | 몸 (피부 + VRoid 기본 옷) |
| `Face` | 얼굴 (보통 넣지 않음 — 눈·입이 번질 수 있음) |
| `Hair001` | 머리카락 |
| `Coat`, `Hood`, `Sleeve.L`, `Sleeve.R` | 코트, 후드, 왼/오른 소매 |
| `Cape`, `Skirt`, `ThighHighs` | 망토, 긴 치마, 니삭스 |
| `GoldTrim`, `Trim_<재질>` | 금 테두리 (여러 옷의 테두리를 합친 것) |
| `CuffGems`, `CoatButton` | 소매 보석, 코트 단추 |
| `StandCollar`, `CollarTrim`, `CollarButton` | 스탠드 칼라와 장식 |
| `BroochFrame`, `BroochGem`, `BroochShine`, `BoloCords` | 브로치, 끈 |
| `Belt`, `Buckle`, `Chain`, `RibbonTie` | 벨트, 버클, 체인, 리본 |

추천: 큰 천 부분(`Coat`, `Hood`, `Sleeve.L`, `Sleeve.R`, `Cape`, `Skirt`)과 `Hair001`, `Body`.
작은 장식은 AI 그림에서 뭉개지기 쉬우니 넣지 않는 편이 깔끔합니다.

---

## `parts` — 부품 나누기 (parts 단계)

게임에서 옷을 갈아입힐 수 있도록 모델을 **부품별 오브젝트**(몸, 얼굴, 머리, 상의, 하의, 신발, 코트, 장식 …)로 나누고
규칙대로 이름을 붙입니다 (`Body`, `Top`, `Outer_Coat`, `Acc_Belt` …). 부품은 `Part_Body`, `Part_Outfit`, `Part_Accessory`
같은 컬렉션에 들어가고, `renders/parts/` 에 부품마다 그림이 생깁니다. 보통은 이 블록을 고칠 필요가 없습니다.

| 키 | 예시 | 설명 |
|---|---|---|
| `split_objects` | `["Body"]` | 여러 옷이 한 덩어리로 붙어 있는 오브젝트. **재질별로** 나눕니다 (기본 `["Body"]`). |
| `material_parts` | `[["Onepiece", "Top"], ["Socks", "Legwear"]]` | 추가 규칙 `["재질 이름 일부(정규식)", "부품 이름"]`. 기본 규칙보다 먼저 적용됩니다. 부품 이름은 영문자로 시작, 영문/숫자/`_` 만. |
| `object_parts` | `[["(?i)^kutsu", "Shoes"], ["(?i)ribbon", "Acc_{name}", "Accessory"]]` | 나누지 않는 메시(이미 따로 된 BOOTH 아바타의 메시 등)의 이름 규칙 `["오브젝트 이름 정규식", "부품 이름", (분류)]`. `{name}` 은 원래 이름으로 바뀝니다. 분류는 `Body`/`Face`/`Hair`/`Outfit`/`Accessory`/`Misc` (생략하면 이름 앞부분으로 판단). |

기본 규칙: `_SKIN`→`Body`, `Tops`→`Top`, `Bottoms`→`Bottom`, `Shoes`→`Shoes`, `HairBack`→`Hair_Back`, `Accessory`→`Acc_Base`.
따로 된 메시는 이름으로도 분류합니다: body/skin→`Body`, face/head→`Face`, hair→`Hair_…`, shoe/boot→`Shoes_…`,
sock/stocking→`Legwear_…`, skirt/pants→`Bottom_…`, top/shirt/jacket/dress/cloth→`Top_…`, ribbon/glasses/hat/tail…→`Acc_…`.
규칙이 없는 부품은 `Misc_<이름>` 이 됩니다. 그런 부품이 보이면 `material_parts` / `object_parts` 에 규칙을 추가하세요.
ai/bake 단계를 건너뛰면 parts 는 `character_polished.blend` 를 씁니다.

---

## `export` — 게임 엔진용 내보내기 (export 단계)

`work/export/` 에 Unity / Unreal / 웹·VRM 용 파일을 만듭니다. 툰 외곽선은 지우고(엔진 셰이더가 그림),
재질의 밝은 색을 텍스처로 구워 넣습니다. 결과 요약은 `report.json`, Unity 툰 셰이더 시작값은 `unity_toon_materials.json`.

| 키 | 기본값 | 설명 |
|---|---|---|
| `name` | 캐릭터 `name` | 파일 이름 (`<name>.fbx`, `<name>.glb` …) |
| `subsurf` | `"auto"` | 부드럽게 나누기: `"auto"` = 폴리곤 예산 안에서만, `0` = 끄기, `1`~`3` = 그 단계로 고정 |
| `max_tris` | `80000` | 폴리곤(삼각형) 예산. 모바일이면 30000 정도로 낮추세요. |
| `join` | `false` | `true` 면 모든 메시를 하나로 합침 (옷 갈아입히기 불가) |
| `max_texture` | `2048` | 텍스처 최대 크기(픽셀, 64~8192) |
| `fbx` | `["unity", "unreal"]` | 만들 FBX 종류. `[]` 이면 FBX 없음 |
| `gltf` | `true` | `<name>.glb` 만들기 |
| `vrm` | `true` | `<name>.vrm` 만들기 (Blender 에 VRM 애드온이 있어야 함; 없으면 건너뜀) |
| `face_normals` | `true` | 얼굴 음영용 법선 유지 |
| `save_blend` | `true` | 내보낸 상태의 `<name>_export.blend` 보관 |
| `max_influences` | `4` | 정점 하나에 영향을 주는 뼈 최대 수 (대부분 엔진은 4) |

---

## 기타

- `name` — 캐릭터 이름 (내보내기 파일 이름 기본값).
- `note` 또는 `_`로 시작하는 키 — 메모 (파이프라인은 무시).
