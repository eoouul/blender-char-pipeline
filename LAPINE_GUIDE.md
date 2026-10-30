# Lapine 기반 캐릭터 만들기 (2026-10-30 자동 작업 결과)

베이스: WARPSTORE "Lapine" (무료, 상업·게임·개변 허가, 크레딧 불필요, 미개변 재배포 금지 → `base/Lapine/`은 git 제외)

## 실행
```
B="/mnt/c/Program Files (x86)/Steam/steamapps/common/Blender/blender.exe"; W(){ wslpath -w "$PWD/$1"; }
M=base/Lapine/Assets/Models
"$B" -b --factory-startup --python lapine_style.py -- "$(W $M/FBX/White_Lapine.fbx)" "$(W $M/Textures)" "$(W characters/lapine/dressed)" hair_len=1
"$B" -b --factory-startup --python lapine_pose.py  -- "$(W characters/lapine/dressed/lapine_style.blend)" "$(W ref/reference.webp)" "$(W characters/lapine/pose)"
"$B" -b --factory-startup --python export_game.py  -- "$(W characters/lapine/dressed/lapine_style.blend)" "$(W characters/lapine/export)"
```

## lapine_style.py 가 하는 일 (옵션 key=value)
| 단계 | 내용 | 옵션 |
|---|---|---|
| 재색 | 머리 은발, 눈 회청색, 재킷 흰색+보라 포인트, 드레스 검정 | — |
| 앞머리 | 눈썹 위 일자 히메컷, 관자놀이 쪽은 서서히 | `blunt=1`, `bang_gap=0.012` |
| 뒤통수 | 단발 뒤쪽 볼륨 | `volume=0.06` |
| 뒷머리 | 헤어카드(바깥 11, 안쪽 9, 잔머리 10, 옆머리 6), 결·그라데이션·하이라이트 | `cards=1`, `cards_len=0.58`, `wisps=1`, `sidelocks=1`, `converge=0.22` |
| 코트 | 재킷 아래 무릎길이 코트 자락(흰색·보라 안감·금 테두리, 주름) | `coat2_hem=0.42` |
| 칼라 | 어깨를 덮는 큰 칼라 + 보라 안감 띠 + 금 테두리 | `collar=1`, `collar_lining_rows=3` |
| 치마 | 허리 아래 칼주름 음영 | `pleats=1` |
| 소품 | 파란 보석 브로치·끈, 벨트 체인 | `acc=1` |
| 정리 | 토끼귀·목줄 제거, 옷 안 가슴 피부 검정 처리 | `cover_skin=1` |
| 자세 | A포즈 | `arm=60` |

## 남은 과제
- 게임 탑재용 경량화: 16.4만 삼각형 → 8만 이하, VRChat 물리본 포함 696개 본 정리
- 코트를 오프숄더(어깨에서 흘러내림)로
- 단발–헤어카드 경계를 더 자연스럽게 (단발 메시 자체 수정 필요)
- 실패/성공 기록: `LEARNINGS.md`
