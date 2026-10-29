#!/usr/bin/env python3
"""Character pipeline runner (WSL side): VRoid/VRM base + reference illustration -> styled, rigged game model.

  python3 run_pipeline.py characters/<name>/character.json            # all stages
  python3 run_pipeline.py characters/<name>/character.json --from ai  # resume at a stage
  python3 run_pipeline.py characters/<name>/character.json --only bake,pose
  python3 run_pipeline.py characters/<name>/character.json --check    # only validate the config

Stages: toon -> style -> build -> polish -> views -> ai -> bake -> parts -> pose -> export
Requires Blender (Windows exe from WSL, or a native Linux build) and, for the ai stage, a running
ComfyUI at 127.0.0.1:8188. Full Blender output of each stage goes to <work>/logs/<stage>.log.

Environment overrides:
  BLENDER             Blender executable (default: the Steam install on Windows)
  COMFY_PY            Python that runs ai/comfy_client.py (default: ComfyUI's Windows venv)
  PIPE_RENDER_ENGINE  BLENDER_EEVEE (default) | BLENDER_WORKBENCH (CPU-only machines) | CYCLES
  PROJ_TEX            projected texture size for the bake stage (default 1024)
"""
import argparse, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from config_check import ConfigError, validate_file

BLENDER = os.environ.get('BLENDER', '/mnt/c/Program Files (x86)/Steam/steamapps/common/Blender/blender.exe')
COMFY_PY = os.environ.get('COMFY_PY', '/mnt/c/Users/aaewo/AI/ComfyUI/.venv/Scripts/python.exe')
STAGES = ['toon', 'style', 'build', 'polish', 'views', 'ai', 'bake', 'parts', 'pose', 'export']
# env vars forwarded from WSL into Windows processes (/p = translate the path)
WSLENV = ':'.join(['CHAR_CONFIG/p', 'PIPE_RENDER_ENGINE', 'PROJ_TEX', 'COMFY_DIR', 'COMFY_URL'])


def to_host(path, exe):
    """Paths handed to a Windows .exe must be Windows paths; native Linux tools take them as-is."""
    if exe.lower().endswith('.exe'):
        return subprocess.check_output(['wslpath', '-w', os.path.abspath(path)], text=True).strip()
    return os.path.abspath(path)


def win(path):
    return to_host(path, BLENDER)


def blender(script, *args, env=None, log=None):
    cmd = [BLENDER, '-b', '--factory-startup', '--python', win(os.path.join(ROOT, script)), '--', *args]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, encoding='utf-8', errors='replace')
    except FileNotFoundError:
        sys.exit(f'Blender을 찾을 수 없습니다 / Blender not found: {BLENDER}\n'
                 '  BLENDER 환경변수로 경로를 지정하세요 / set the BLENDER env var, e.g. BLENDER=/opt/blender/blender')
    if log:
        with open(log, 'w', encoding='utf-8') as f:
            f.write(' '.join(cmd) + '\n\n' + r.stdout + '\n--- stderr ---\n' + r.stderr)
    tail = [l for l in r.stdout.splitlines() + r.stderr.splitlines()
            if l.startswith('[') and not l.startswith('[INFO]') or 'Error' in l or 'Traceback' in l]
    for l in tail[-12:]:
        print('   ', l)
    if r.returncode != 0 or any('Traceback' in l for l in tail):
        sys.exit(f'stage failed: {script} ({time.time() - t0:.0f}s)' + (f'\n  전체 로그 / full log: {log}' if log else ''))
    print(f'    ok ({time.time() - t0:.0f}s)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('config')
    ap.add_argument('--from', dest='start', choices=STAGES)
    ap.add_argument('--only')
    ap.add_argument('--check', action='store_true', help='validate the config and exit')
    a = ap.parse_args()
    cfg_path = os.path.abspath(a.config)

    run = STAGES[STAGES.index(a.start):] if a.start else STAGES
    if a.only:
        bad = [s for s in a.only.split(',') if s not in STAGES]
        if bad:
            sys.exit(f'알 수 없는 단계 / unknown stage(s): {", ".join(bad)} (가능 / valid: {", ".join(STAGES)})')
        run = [s for s in STAGES if s in a.only.split(',')]
    try:
        cfg = validate_file(cfg_path, run, ROOT)
    except ConfigError as e:
        sys.exit(str(e))
    if a.check:
        print(f'OK: 설정이 올바릅니다 / config is valid: {a.config}')
        return

    char_dir = os.path.dirname(cfg_path)
    work = os.path.join(char_dir, 'work')
    logs = os.path.join(work, 'logs')
    os.makedirs(logs, exist_ok=True)
    base = os.path.join(ROOT, cfg['base'])
    ref = os.path.join(ROOT, cfg['reference'])
    env = dict(os.environ, CHAR_CONFIG=cfg_path, WSLENV=os.environ.get('WSLENV', '') + ':' + WSLENV)
    W = lambda *p: win(os.path.join(work, *p))
    L = lambda st: os.path.join(logs, f'{st}.log')

    for st in run:
        print(f'== {st}')
        if st == 'toon':
            blender('toonify_base.py', win(base), W(), env=env, log=L(st))
        elif st == 'style':
            blender('style_ref.py', W('base_toon.blend'), W(), win(ref), env=env, log=L(st))
        elif st == 'build':
            blender('build_game.py', W('character_ref.blend'), W('game'), win(ref), env=env, log=L(st))
        elif st == 'polish':
            blender('polish.py', W('game', 'character_game.blend'), W('game'), env=env, log=L(st))
        elif st == 'views':
            blender('project_views.py', 'render', W('game', 'character_polished.blend'), W('views'), env=env, log=L(st))
        elif st == 'ai':
            ai = cfg['ai']
            os.makedirs(os.path.join(work, 'ai'), exist_ok=True)
            C = lambda p: to_host(p, COMFY_PY)
            V = lambda *p: C(os.path.join(work, *p))
            for az, vp in ai['view_prompts'].items():
                cmd = [COMFY_PY, C(os.path.join(ROOT, 'ai', 'comfy_client.py')),
                       '--control', V('views', f'depth_{az}.png'), '--init', V('views', f'init_{az}.png'),
                       '--style', C(ref), '--edges', '--out', V('ai'), '--width', '832', '--height', '1216',
                       '--prompt', f"{ai['prompt']}, {vp}", '--denoise', str(ai['denoise']),
                       '--cn-strength', str(ai['cn_strength']), '--cn-end', str(ai['cn_end']),
                       '--edge-strength', str(ai['edge_strength']), '--ip-weight', str(ai['ip_weight']),
                       '--seeds', str(ai['seed']), '--name', f'view_{az}.png']
                r = subprocess.run(cmd, capture_output=True, text=True, env=env)
                with open(L(f'ai_{az}'), 'w', encoding='utf-8') as f:
                    f.write(r.stdout + '\n--- stderr ---\n' + r.stderr)
                out = r.stdout.strip().splitlines()
                print('   ', out[-1] if out else f'no output for view {az} (log: {L(f"ai_{az}")})')
        elif st == 'bake':
            blender('project_views.py', 'bake', W('game', 'character_polished.blend'), W('views'), W('ai'),
                    W('game', 'character_textured.blend'), ','.join(cfg['project']), env=env, log=L(st))
        elif st == 'parts':
            # the bake output when it is newer than the polish output, else the polished model (no ai/bake run)
            tex, pol = (os.path.join(work, 'game', f) for f in ('character_textured.blend', 'character_polished.blend'))
            src = 'character_textured.blend'
            if not os.path.exists(tex) or (os.path.exists(pol) and os.path.getmtime(tex) < os.path.getmtime(pol)):
                src = 'character_polished.blend'
                print('    (no bake output newer than polish: parts uses character_polished.blend)')
            blender('split_parts.py', W('game', src), W('game', 'character_parts.blend'),
                    W('renders', 'parts'), env=env, log=L(st))
        elif st == 'pose':
            blender('pose_render.py', W('game', 'character_parts.blend'), W('renders'), win(ref), 'final', env=env, log=L(st))
        elif st == 'export':
            blender('export_game.py', W('game', 'character_parts.blend'), W('export'), env=env, log=L(st))
    print('done ->', work)


if __name__ == '__main__':
    main()
