# 클라우드 세션 작업 목록

claude.ai/code 에서 이 저장소(eoouul/blender-char-pipeline)를 고르고 아래처럼 입력하면 됩니다.

> `CLOUD_TASKS.md 의 N번 작업을 해줘`

각 작업은 서로 독립적이라 여러 세션을 동시에 열어도 됩니다. 클라우드에는 GPU와 Windows가 없으므로
모든 작업은 Linux Blender 5.x 헤드리스(필요하면 `PIPE_RENDER_ENGINE=BLENDER_WORKBENCH`)로 테스트합니다.
공통 규칙: README.md 먼저 읽기, .blend·렌더 결과물 커밋 금지, 작업마다 새 브랜치 + PR, 추출된 상용 게임 에셋 사용 금지.

---

## 1. 텍스처 아틀라스 + LOD (브랜치 `feat/export-atlas-lod`)
`export_game.py` 확장:
- `export.atlas: true`, `export.atlas_size: 2048|4096` 이면 불투명 툰 재질들을 1~2장의 아틀라스로 합침
  (재질별 UV 섬을 아틀라스 영역으로 재배치, 알베도 복사, 알파 모드별(opaque/cutout/blend)로 재질 1개씩).
  얼굴·눈 오버레이처럼 블렌딩이 필요한 재질은 분리 유지.
- LOD 생성: LOD0=원본, LOD1≈50%, LOD2≈20% 삼각형 (Decimate collapse, UV 경계 보호).
  표정 셰이프키가 있는 얼굴은 LOD0 형상을 유지하거나 셰이프키를 깨지 않게 처리(선택 근거 문서화).
  모든 LOD는 같은 아마추어에 스키닝, `_LOD0/_LOD1/_LOD2` 접미사로 FBX 내보내기(Unity LODGroup).
- `report.json`에 LOD별 삼각형 수, 아틀라스 전후 드로우콜 추정치 추가.
- 테스트: `toonify_base.py base/Sendagaya_Shino.glb <work> arm=0` → `export_game.py` → FBX/GLB 재임포트 검증.

## 2. 스프링 본(흔들림) 설정 추출·생성 (브랜치 `feat/spring-bones`)
- 새 스크립트 `springs.py` + `run_pipeline.py`의 `springs` 단계(export 다음).
- 베이스 VRM(.glb)의 JSON에서 VRM0 `secondaryAnimation`(boneGroups: stiffness, gravity, dragForce, hitRadius,
  colliderGroups)을 읽어 내보낸 아마추어의 본 이름에 매핑.
- 출력: `springs.json`(엔진 중립), Unity VRM SpringBone / VRChat PhysBone / Magica Cloth 2 각각의 설정 힌트 JSON.
- 의상(코트 밑단·소매·후드)용 흔들림 본 체인 제안: 의상 메시의 격자 정보(`ob['grid']`, 0행=고정 가장자리)를 이용해
  열 방향으로 본 체인을 만들고 가중치를 주는 함수(옵션, 기본 꺼짐). Blender 내 포즈 테스트 렌더로 검증.

## 3. MV-Adapter 연동 준비 (브랜치 `feat/mvadapter-prep`)
로컬에서 사용자 승인 후 설치할 ComfyUI-MVAdapter(huanngzh) 노드용 코드를 미리 작성:
- `project_views.py`에 MV-Adapter가 요구하는 카메라 규약(방위각, 직교/원근, 해상도 768)으로
  위치맵(position map)·노멀맵을 렌더하는 `render_mv` 모드 추가. 규약은 MV-Adapter 공식 저장소의
  geometry-guided 예제(ig2mv/tg2mv SDXL)에서 확인해 주석으로 출처 표기.
- `ai/comfy_client.py`에 MV-Adapter 워크플로우(이미지+기하 → 6뷰 동시 생성) 모드 추가, 노드 이름·입력은
  해당 커스텀 노드 저장소 소스 기준으로 작성.
- `bake` 단계가 MV-Adapter 6뷰 결과를 기존 `view_<az>.png` 규약으로 받을 수 있게 어댑터 함수 추가.
- GPU가 없으므로 실행 테스트는 불가: 대신 카메라 행렬·맵 렌더는 Blender로 검증하고, 워크플로우 JSON은 스키마 수준으로 검증.

## 4. 의상 라이브러리 알려진 문제 수정 (PR #3 병합 후, 브랜치 `fix/garment-issues`)
- 망토 가장자리가 A포즈 팔 위에서 구겨짐 → 팔 충돌 두께/핀 조정
- 롱스커트 주름이 부드러운 접힘 → 칼주름(knife pleat): 단면 지그재그 초기 형상 + 굽힘 강성 조정
- 입은 코트의 소매 윗부분이 어깨에서 뚫고 나옴 → 소매 상단 링을 코트 진동둘레에 맞춰 생성
- 단단한 장신구(벨트·체인)가 닫힌 코트와 충돌하지 않음 → 장신구를 충돌체로 먼저 생성
- 각 수정 전후를 같은 각도 Workbench/EEVEE 렌더로 비교해서 PR에 설명

## 5. 표정·립싱크 세트 (브랜치 `feat/expressions`)
- VRoid `Fcl_*` 셰이프키(bkit.VROID_FCL)를 조합한 표정 프리셋(기쁨/슬픔/분노/놀람/부끄러움/졸림 등)과
  모음 립싱크(A/I/U/E/O) 프리셋을 `character.json`의 `face.presets`로 정의할 수 있게 하고,
  `export_game.py`가 Unity BlendShape 클립/VRM BlendShapeGroup 매핑 JSON을 같이 내보내게 함.
- 각 프리셋 얼굴 클로즈업 렌더 시트로 검증.
