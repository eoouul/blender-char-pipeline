# BOOTH / VRChat 아바타용 템플릿

BOOTH 에서 산 VRChat 아바타(Unity 용 FBX, lilToon / UTS 재질, Unity 휴머노이드 뼈 이름)를 베이스로 쓸 때 이 폴더를
복사합니다. 나머지 키(`toon`, `face`, `outfit`, `ai`, `project`, `parts`, `export`)의 뜻은
[`characters/_template/README.ko.md`](../_template/README.ko.md) 와 같습니다. 여기서는 **`import` 블록**과
VRoid 와 다르게 잡아야 하는 값만 설명합니다.

```
cp -r characters/_booth_template characters/my_avatar
python3 run_pipeline.py characters/my_avatar/character.json --check
python3 run_pipeline.py characters/my_avatar/character.json --only toon      # 먼저 toon 만 돌려서 확인
```

> 구매한 아바타의 이용 약관(재배포·개변·상업 이용 범위)을 먼저 확인하세요. 아바타 파일은 `base/` 아래에만 두고
> git 에 올리지 마세요 (`.gitignore` 에 `base/<이름>/` 을 추가하는 것을 권장).

## 1. 파일 준비

Unity 패키지(.unitypackage)를 Unity 로 열거나 압축을 풀어 다음을 꺼냅니다.

- 아바타 **FBX** (예: `Assets/<아바타>/FBX/<아바타>.fbx`) → `base/my_avatar/my_avatar.fbx`
- **텍스처 폴더** (예: `Assets/<아바타>/Texture/`) → `base/my_avatar/Texture/`

Blender 로 직접 정리한 `.blend` 도 됩니다 (`import.collection` 에 아바타가 든 컬렉션 이름).
VRM(.vrm / VRM 1.0 .glb) 은 그대로 넣으면 됩니다.

## 2. `import` 블록

| 키 | 예시 | 설명 |
|---|---|---|
| `scale` | `"auto"` | `auto`: 키가 0.5~3 m 가 되도록 10의 거듭제곱으로 맞춤 (cm 로 내보낸 FBX → m). 숫자를 적으면 그 배율. |
| `forward` | `"auto"` | 모델이 보는 방향. 파이프라인은 -Y 방향을 정면으로 씁니다. `auto` 는 왼쪽 뼈(`.L`, `Left…`)가 +X 쪽에 있는지로 판단. 틀리면 `"+Y"`, `"+X"`, `"-X"` 로 지정. |
| `delete` | `["(?i)armature\\.001"]` | 가져오자마자 지울 오브젝트 (이름 정규식, 전체 일치). 여분 아마추어, 소품, 다른 의상 세트 등. |
| `hide` | `["(?i)^(tops\|skirt)$"]` | 지우지 않고 숨길 오브젝트. 숨긴 메시는 렌더·내보내기에서 빠지고, **옷 맞추기 측정에도 안 쓰입니다.** 파이프라인 옷으로 갈아입힐 기본 의상을 여기에. |
| `separate` | `{"Body": {"(?i)cloth": "Body_Clothes"}}` | 몸과 기본 옷이 **한 메시**로 붙어 있을 때, 재질 정규식에 맞는 면을 새 메시로 떼어 냄 (떼어 낸 것을 `hide` 할 수 있음). |
| `body_mesh` | `"Body"` | **옷을 맞출 몸 메시** (이름 또는 정규식, 여러 개면 목록). 맨몸 메시가 따로 있으면 꼭 그걸 지정하세요 — 기존 옷 메시는 측정에서 빠집니다. 생략하면 가장 큰 스킨 메시. |
| `face_mesh` | `"Body"` | 표정 셰이프키가 있는 메시. VRChat 아바타는 얼굴이 `Body` 에 들어 있는 경우가 많습니다. 생략하면 셰이프키가 가장 많은 메시. |
| `hair_mesh` | `["(?i)^hair.*"]` | 머리카락 메시들. 코트·후드 위로 밀어 내기, 머리 결 하이라이트에 쓰입니다. |
| `hair_materials` | `"(?i)hair"` | 머리 재질 이름 정규식. |
| `skin_materials` | `"(?i)body\|skin\|face"` | 피부 재질 정규식 (얼굴 음영 법선, 니삭스가 덮을 다리 피부). |
| `texture_dir` | `"base/my_avatar/Texture"` | FBX 가 이름만 가리키고 넣지 않은 텍스처를 이 폴더에서 파일 이름으로 찾아 연결. |
| `textures` | `{"(?i)^body": "base/.../body.png"}` | **재질 정규식 → 기본색 텍스처.** Unity FBX 는 lilToon/UTS 텍스처를 담지 않는 경우가 많으니(재질은 Unity `.mat` 에 있음), 재질마다 메인 텍스처(`_MainTex`)를 직접 적어 주세요. 투명한 텍스처는 알파도 연결합니다. |
| `bones` | `{"upper_chest": "Spine2"}` | 뼈 역할을 잘못 찾았을 때만: `역할: 뼈 이름`. 역할 이름은 `hips, spine, chest, upper_chest, neck, head, eye.L, shoulder.L, upper_arm.L, lower_arm.L, hand.L, thumb.L … little.L, thumb_tip.L …, upper_leg.L, lower_leg.L, foot.L, toes.L` (오른쪽은 `.R`). |
| `fbx_options` | `{"automatic_bone_orientation": false}` | Blender FBX 가져오기 옵션 그대로. |
| `collection` | `"Avatar"` | `.blend` 베이스일 때 가져올 컬렉션 (생략하면 파일의 모든 오브젝트). |
| `armature` | `"Armature"` | 아마추어가 여러 개일 때 쓸 것 (생략하면 뼈가 가장 많은 것). |

toon 단계 로그(`work/logs/toon.log`)의 첫 줄들을 꼭 확인하세요:

```
[toon] scaled x0.01 (158.014 -> 1.580 m)
[toon] object rotation/scale applied (armature + meshes)
[toon] rig: hips=Hips, spine=Spine, chest=Chest, ..., upper_arm.L=UpperArm_L, ... | missing: [...]
[toon] roles: body=['Body'], face=['Body'], hair=['Hair_Front', 'Hair_Back']
[toon] base texture body.png -> material Body
```

`missing` 에 빠진 역할이 있거나 몸/얼굴/머리 메시가 틀렸으면 `import.bones` / `body_mesh` … 를 고치고 toon 부터 다시.
`renders/base_contact.png` 에서 정면을 보고 서 있는지, 텍스처가 보이는지 확인합니다.

## 3. VRoid 와 다르게 잡을 값

- `outfit.proportions`: `{"skirt_scale": 1, "hair_scale": 1}` — VRoid 용 치마/머리 늘이기를 끕니다.
- `face.shape_keys`: 셰이프키 **이름**으로 표정 (`"vrc.v_aa": 0.3`, `"vrc.blink": 0.0`, 아바타 고유 표정 키 …).
  `face.expression`(VRoid `Fcl_` 이름)은 쓰지 않습니다.
- `face.iris`: 넣지 않으면 원래 눈을 그대로 둡니다 (권장). 다시 칠하려면 `iris_material` 이나 `iris_texture` 로
  눈동자 텍스처를 지정하세요.
- `toon.palette`: `"object:(?i)^hair"` 처럼 **메시 이름**, `"material:(?i)skirt"` 처럼 **재질 이름 정규식**으로 색 바꾸기.
- `toon.no_outline`: 눈·볼·눈물 같은 겹친 장식 재질 (정규식).
- `toon.face_center`, `polish.cheek_offset`: 머리 관절 기준 거리라서 모델마다 다릅니다. `face_sheet.png` 를 보고 조정.
- `parts.split_objects`: 보통 `[]` (이미 메시가 나뉘어 있음). 이름 규칙은 `parts.object_parts`
  (`[["(?i)^kutsu", "Shoes"], ["(?i)^hair", "Hair_{name}"]]`). `Misc_…` 가 나오면 규칙을 추가하세요.
- `project`: 베이스 메시 이름을 그대로 쓸 수 있습니다 (`import` 블록이 있을 때).
- `export.subsurf`: 10만 폴리곤이 넘는 아바타는 `0`, `max_tris` 는 넉넉히.

## 4. 실행

```
python3 run_pipeline.py characters/my_avatar/character.json --only toon,style,build,polish,parts,pose,export
```

ComfyUI 가 켜져 있으면 전체 실행(`views`, `ai`, `bake` 포함)도 됩니다. 결과는 `characters/my_avatar/work/`:
`renders/` (확인용 그림), `game/character_parts.blend`, `export/` (`<이름>.fbx`, `humanoid.json` = Unity 휴머노이드
뼈 매핑, `report.json`).
