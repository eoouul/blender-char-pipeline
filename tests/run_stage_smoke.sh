#!/usr/bin/env bash
# Config tests (no Blender) + headless smoke test of every stage on base/Sendagaya_Shino.glb.
#
#   BLENDER=/opt/blender/blender tests/run_stage_smoke.sh                 # EEVEE (needs GPU/OpenGL)
#   BLENDER=... PIPE_RENDER_ENGINE=BLENDER_WORKBENCH tests/run_stage_smoke.sh   # CPU-only
#   PIPE_TEST_AI=1 ...                                                    # also run the real ai stage (ComfyUI)
#
# Extra arguments go to tests/run_smoke.py (--work DIR, --keep, --from STAGE).
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== config + rig tests (schema, validator, bone-role mapping)"
python3 -m unittest -v tests/test_config.py tests/test_rig_map.py

echo
echo "== stage smoke test"
python3 tests/run_smoke.py "$@"
