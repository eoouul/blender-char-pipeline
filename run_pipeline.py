#!/usr/bin/env python3
"""Character pipeline runner (WSL side): VRoid/VRM base + reference illustration -> styled, rigged game model.

  python3 run_pipeline.py characters/<name>/character.json            # all stages
  python3 run_pipeline.py characters/<name>/character.json --from ai  # resume at a stage
  python3 run_pipeline.py characters/<name>/character.json --only bake,pose

Stages: toon -> style -> build -> polish -> views -> ai -> bake -> pose -> export
Requires Blender (Windows) and, for the ai stage, a running ComfyUI at 127.0.0.1:8188.
"""
import argparse, json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.abspath(__file__))
BLENDER = '/mnt/c/Program Files (x86)/Steam/steamapps/common/Blender/blender.exe'
COMFY_PY = '/mnt/c/Users/aaewo/AI/ComfyUI/.venv/Scripts/python.exe'
STAGES = ['toon', 'style', 'build', 'polish', 'views', 'ai', 'bake', 'parts', 'pose', 'export']


def win(path):
    return subprocess.check_output(['wslpath', '-w', os.path.abspath(path)], text=True).strip()


def blender(script, *args, env=None):
    cmd = [BLENDER, '-b', '--factory-startup', '--python', win(os.path.join(ROOT, script)), '--', *args]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, encoding='utf-8', errors='replace')
    tail = [l for l in r.stdout.splitlines() + r.stderr.splitlines()
            if l.startswith('[') and not l.startswith('[INFO]') or 'Error' in l or 'Traceback' in l]
    for l in tail[-12:]:
        print('   ', l)
    if r.returncode != 0 or any('Traceback' in l for l in tail):
        sys.exit(f'stage failed: {script} ({time.time() - t0:.0f}s)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('config')
    ap.add_argument('--from', dest='start', choices=STAGES)
    ap.add_argument('--only')
    a = ap.parse_args()
    cfg_path = os.path.abspath(a.config)
    cfg = json.load(open(cfg_path, encoding='utf-8'))
    char_dir = os.path.dirname(cfg_path)
    work = os.path.join(char_dir, 'work')
    os.makedirs(work, exist_ok=True)
    base = os.path.join(ROOT, cfg['base'])
    ref = os.path.join(ROOT, cfg['reference'])
    env = dict(os.environ, CHAR_CONFIG=cfg_path, WSLENV=os.environ.get('WSLENV', '') + ':CHAR_CONFIG/p:PIPE_RENDER_ENGINE')
    W = lambda *p: win(os.path.join(work, *p))

    run = STAGES[STAGES.index(a.start):] if a.start else STAGES
    if a.only:
        run = [s for s in STAGES if s in a.only.split(',')]
    for st in run:
        print(f'== {st}')
        if st == 'toon':
            blender('toonify_base.py', win(base), W(), env=env)
        elif st == 'style':
            blender('style_ref.py', W('base_toon.blend'), W(), win(ref), env=env)
        elif st == 'build':
            blender('build_game.py', W('character_ref.blend'), W('game'), win(ref), env=env)
        elif st == 'polish':
            blender('polish.py', W('game', 'character_game.blend'), W('game'), env=env)
        elif st == 'views':
            blender('project_views.py', 'render', W('game', 'character_polished.blend'), W('views'), env=env)
        elif st == 'ai':
            ai = cfg['ai']
            os.makedirs(os.path.join(work, 'ai'), exist_ok=True)
            for az, vp in ai['view_prompts'].items():
                cmd = [COMFY_PY, win(os.path.join(ROOT, 'ai', 'comfy_client.py')),
                       '--control', W('views', f'depth_{az}.png'), '--init', W('views', f'init_{az}.png'),
                       '--style', win(ref), '--edges', '--out', W('ai'), '--width', '832', '--height', '1216',
                       '--prompt', f"{ai['prompt']}, {vp}", '--denoise', str(ai['denoise']),
                       '--cn-strength', str(ai['cn_strength']), '--cn-end', str(ai['cn_end']),
                       '--edge-strength', str(ai['edge_strength']), '--ip-weight', str(ai['ip_weight']),
                       '--seeds', str(ai['seed']), '--name', f'view_{az}.png']
                out = subprocess.run(cmd, capture_output=True, text=True).stdout.strip().splitlines()
                print('   ', out[-1] if out else f'no output for view {az}')
        elif st == 'bake':
            blender('project_views.py', 'bake', W('game', 'character_polished.blend'), W('views'), W('ai'),
                    W('game', 'character_textured.blend'), ','.join(cfg['project']), env=env)
        elif st == 'parts':
            blender('split_parts.py', W('game', 'character_textured.blend'), W('game', 'character_parts.blend'),
                    W('renders', 'parts'), env=env)
        elif st == 'pose':
            blender('pose_render.py', W('game', 'character_parts.blend'), W('renders'), win(ref), 'final', env=env)
        elif st == 'export':
            blender('export_game.py', W('game', 'character_parts.blend'), W('export'), env=env)
    print('done ->', work)


if __name__ == '__main__':
    main()
