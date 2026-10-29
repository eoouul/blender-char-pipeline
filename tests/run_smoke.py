#!/usr/bin/env python3
"""Headless smoke test: run every pipeline stage on the bundled CC0 base (base/Sendagaya_Shino.glb)
through run_pipeline.py with characters/_template/character.json, and assert outputs + invariants.
A second, build-only pass uses characters/capelet_demo so every garment type in garments/ is built once.
A third pass runs characters/seed_test (Seed-san: VRM 1.0, non-VRoid bone and mesh names, import block) through
toon, style, build, polish, parts, pose and export to keep the pipeline base-agnostic.

  BLENDER=/path/to/blender python3 tests/run_smoke.py [--work DIR] [--keep] [--from STAGE] [--no-garments] [--no-seed]

Environment:
  BLENDER             Blender 5.x executable (default: `blender` on PATH)
  PIPE_RENDER_ENGINE  BLENDER_EEVEE (default) | BLENDER_WORKBENCH (CPU-only / CI) | CYCLES
  PROJ_TEX            bake texture size (default here: 128, tiny)
  PIPE_TEST_AI=1      run the real ai stage (needs ComfyUI); otherwise the init_*.png renders are
                      copied in as fake AI views, so bake is tested as a round trip
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from config_check import GARMENT_OBJECTS, DEFAULT_OUTFIT
import rig_map

TEMPLATE = os.path.join(ROOT, 'characters', '_template', 'character.json')
EXTRA_GARMENTS = os.path.join(ROOT, 'characters', 'capelet_demo', 'character.json')
SEED = os.path.join(ROOT, 'characters', 'seed_test', 'character.json')
SEED_STAGES = ['toon', 'style', 'build', 'polish', 'parts', 'pose', 'export']
STAGES = ['toon', 'style', 'build', 'polish', 'views', 'ai', 'bake', 'parts', 'pose', 'export']
VIEWS = ['0', '45', '-45', '90', '-90', '180']
# garments parented rigidly to a bone (None = depends on other garments); every other garment is skinned
# (bone roles, resolved through the armature's rig map: VRoid J_Bip_C_Neck, Seed-san neck, ...)
BONE_GARMENTS = {'stand_collar': 'neck', 'brooch_bolo': 'upper_chest', 'belt_chain': 'spine', 'ribbon_tie': None}
# objects a garment only builds when a boolean param is on (default on)
OPTIONAL = {'CoatButton': 'button', 'CuffGems': 'gems', 'CollarTrim': 'trim', 'CollarButton': 'button',
            'BoloCords': 'cords', 'Chain': 'chain'}
TINY = {'max_texture': 256}       # export settings for the smoke run


class Fail(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Fail(msg)


class Smoke:
    def __init__(self, blender, work_root, cfg_src=TEMPLATE, name='smoke_char'):
        self.blender = blender
        self.char = os.path.join(work_root, name)
        os.makedirs(self.char, exist_ok=True)
        self.cfg_path = os.path.join(self.char, 'character.json')
        if not os.path.exists(self.cfg_path):
            cfg = json.load(open(cfg_src, encoding='utf-8'))
            if 'export' in cfg:
                cfg['export'].update(TINY)
            json.dump(cfg, open(self.cfg_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        self.cfg = json.load(open(self.cfg_path, encoding='utf-8'))
        self.work = os.path.join(self.char, 'work')
        self.engine = os.environ.get('PIPE_RENDER_ENGINE', 'BLENDER_EEVEE')
        self.env = dict(os.environ, BLENDER=blender, PIPE_RENDER_ENGINE=self.engine,
                        PROJ_TEX=os.environ.get('PROJ_TEX', '128'))
        schema = json.load(open(os.path.join(ROOT, 'schema', 'character.schema.json'), encoding='utf-8'))
        self.fcl = schema['$defs']['vroidFcl']['enum']
        self.garments = self.cfg.get('outfit', {}).get('garments') or [{'type': t} for t in DEFAULT_OUTFIT]

    # ------------------------------------------------------------------ helpers
    def p(self, *parts):
        return os.path.join(self.work, *parts)

    def files(self, *rel):
        missing = [r for r in rel if not os.path.isfile(self.p(r))]
        need(not missing, f'missing output file(s): {missing}')

    def run_stage(self, st):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'run_pipeline.py'), self.cfg_path, '--only', st],
                           capture_output=True, text=True, env=self.env)
        self.last_out = r.stdout + r.stderr
        need(r.returncode == 0, f'run_pipeline.py --only {st} failed:\n{self.last_out[-3000:]}')

    def _blender_json(self, mode, *args):
        fd, out = tempfile.mkstemp(suffix='.json'); os.close(fd)
        cmd = [self.blender, '-b', '--factory-startup', '--python', os.path.join(ROOT, 'tests', 'inspect_blend.py'),
               '--', mode, *([args[0], out] if mode in ('blend', 'glb') else [out, *args])]
        r = subprocess.run(cmd, capture_output=True, text=True)
        need(r.returncode == 0 and os.path.getsize(out) > 0, f'inspect failed: {r.stdout[-1500:]}{r.stderr[-1500:]}')
        d = json.load(open(out)); os.remove(out)
        return d

    def inspect(self, rel, mode='blend'):
        return self._blender_json(mode, self.p(rel))

    def images(self, *rel):
        d = self._blender_json('images', *[self.p(r) for r in rel])
        return {r: d[self.p(r)] for r in rel}

    def visible(self, *rel):
        for r, s in self.images(*rel).items():
            need(s.get('alpha_cover', 0) > 0.02, f'{r}: render looks empty (alpha coverage {s.get("alpha_cover")})')

    @staticmethod
    def mesh(info, name):
        ob = info['objects'].get(name)
        need(ob is not None, f'object {name!r} missing')
        need(ob['type'] == 'MESH' and ob['faces'] > 0, f'{name}: expected a mesh with faces > 0, got {ob.get("faces")}')
        return ob

    @staticmethod
    def role(info, role):
        """Name of the first mesh the toon stage tagged with a role (VRoid files: Body / Face / Hair001)."""
        tagged = [n for n, o in info['objects'].items() if role in str(o['props'].get('pipe_roles', '')).split(',')]
        legacy = {'body': 'Body', 'face': 'Face', 'hair': 'Hair001'}[role]
        need(tagged or legacy in info['objects'], f'no {role} mesh (pipe_roles tag or {legacy})')
        return tagged[0] if tagged else legacy

    @staticmethod
    def armature(info):
        arms = [n for n, o in info['objects'].items() if o['type'] == 'ARMATURE']
        need(len(arms) == 1, f'expected exactly one armature, found {arms}')
        return arms[0], info['objects'][arms[0]]

    def expected_objects(self):
        """(object name, garment type) for every object the configured garments should build."""
        out = []
        for g in self.garments:
            params = g.get('params', {})
            out += [(o, g['type']) for o in GARMENT_OBJECTS[g['type']] if params.get(OPTIONAL.get(o, ''), True)]
        return out

    # ------------------------------------------------------------------ per-stage checks
    def check_toon(self):
        self.files('base_toon.blend', 'renders/base_contact.png')
        info = self.inspect('base_toon.blend')
        _, arm = self.armature(info)
        rm = arm.get('rig_map', {})
        core = ['hips', 'spine', 'neck', 'head'] + [f'{r}.{s}' for r in ('upper_arm', 'lower_arm', 'hand', 'upper_leg',
                                                                        'lower_leg', 'foot') for s in 'LR']
        need(all(rm.get(r) in arm['bones'] for r in core), f'rig map incomplete: {rm}')
        if 'import' not in self.cfg:
            need(rm['head'] == 'J_Bip_C_Head', f'VRoid head bone mapped to {rm["head"]}')
        body = self.role(info, 'body')
        for r in ('body', 'face', 'hair'):
            self.mesh(info, self.role(info, r))
        need('Icosphere' not in info['objects'], 'stray Icosphere not removed')
        need(any(m.startswith('Outline') for m in info['materials']), 'no Outline material')
        need(any(m['name'] == 'FaceNormals' for o in info['objects'].values() for m in o['modifiers']),
             'no FaceNormals modifier (radial face normals)')
        need(any(m['name'] == 'Outline' and m['type'] == 'SOLIDIFY' for m in info['objects'][body]['modifiers']),
             f'{body} has no inverted-hull Outline modifier')
        for key in self.cfg.get('toon', {}).get('delete', []):
            left = {mat: n for o in info['objects'].values() for mat, n in o.get('faces_per_material', {}).items()
                    if key in mat and n > 0}
            need(not left, f'toon.delete {key!r}: faces still use {left}')
        self.visible('renders/base_front.png')
        return f"{sum(o.get('faces', 0) for o in info['objects'].values())} faces"

    def check_style(self):
        self.files('character_ref.blend', 'renders/ref_compare.png')
        info = self.inspect('character_ref.blend')
        keys = self.mesh(info, self.role(info, 'face')).get('shape_keys', {})
        face = self.cfg.get('face', {})
        for name, w in face.get('expression', {}).items():
            k = f'target_{self.fcl.index(name)}'
            need(k in keys, f'expression {name}: shape key {k} missing')
            need(abs(keys[k] - w) < 1e-3, f'expression {name}: {k}={keys[k]} expected {w}')
        for name, w in face.get('shape_keys', {}).items():
            hit = [n for n, o in info['objects'].items() if name in o.get('shape_keys', {})]
            need(hit, f'face.shape_keys {name!r}: no mesh has it')
            need(all(abs(info['objects'][n]['shape_keys'][name] - w) < 1e-3 for n in hit), f'shape key {name!r} not set to {w}')
        return f"{len(face.get('expression', {})) + len(face.get('shape_keys', {}))} expression keys set"

    def check_build(self):
        self.files('game/character_game.blend', 'game/renders/rest_turnaround.png', 'game/renders/pose_compare.png')
        info = self.inspect('game/character_game.blend')
        arm_name, arm = self.armature(info)
        rig = rig_map.RigMap(arm.get('rig_map', {}))
        skinned = bone_parented = 0
        for name, gtype in self.expected_objects():
            ob = self.mesh(info, name)
            need(ob['parent'] == arm_name, f'{name} ({gtype}): parent {ob["parent"]} != armature')
            if gtype in BONE_GARMENTS:
                want = rig.opt(BONE_GARMENTS[gtype]) if BONE_GARMENTS[gtype] else None
                need(ob['parent_type'] == 'BONE' and ob['parent_bone'] in arm['bones'] and ob['parent_bone'] == (want or ob['parent_bone']),
                     f'{name} ({gtype}): expected bone parent {want or "<any bone>"}, got {ob["parent_type"]}:{ob["parent_bone"]}')
                bone_parented += 1
            else:
                need(any(m['type'] == 'ARMATURE' and m['object'] == arm_name for m in ob['modifiers']),
                     f'{name} ({gtype}): no Armature modifier targeting {arm_name}')
                need(ob['vertex_groups'] > 0, f'{name} ({gtype}): no vertex groups (not skinned)')
                need(ob['weighted_fraction'] >= 0.99, f'{name} ({gtype}): only {ob["weighted_fraction"]:.1%} of vertices weighted')
                skinned += 1
        trims = [n for n in info['objects'] if n == 'GoldTrim' or n.startswith('Trim_')]
        for t in trims:                       # merged trims are skinned too
            ob = self.mesh(info, t)
            need(ob['weighted_fraction'] >= 0.99, f'{t}: only {ob["weighted_fraction"]:.1%} of vertices weighted')
        body = self.role(info, 'body')
        need(any(m['type'] == 'ARMATURE' for m in info['objects'][body]['modifiers']), f'{body} lost its Armature modifier')
        leftovers = [n for n in info['objects'] if n.startswith('Proxy') or n.endswith('_Col')]
        need(not leftovers, f'collision helpers not cleaned up: {leftovers}')
        self.visible('game/renders/rest_0.png')
        return (f"{len(self.garments)} garments ({', '.join(g['type'] for g in self.garments)}): "
                f"{skinned} skinned, {bone_parented} bone-parented, {len(trims)} trim objects")

    def check_polish(self):
        self.files('game/character_polished.blend', 'game/renders/face_sheet.png')
        info = self.inspect('game/character_polished.blend')
        self.mesh(info, self.role(info, 'body'))
        self.visible('game/renders/face_0.png')
        return ''

    def check_views(self):
        cams = json.load(open(self.p('views', 'cameras.json')))
        need(sorted(cams, key=int) == sorted(VIEWS, key=int), f'cameras.json views {list(cams)} != {VIEWS}')
        for az, c in cams.items():
            need(all(k in c for k in ('loc', 'right', 'up', 'fwd', 'wpp', 'w', 'h')), f'camera {az} incomplete: {list(c)}')
        rel = [f'views/{kind}_{az}.png' for az in VIEWS for kind in ('color', 'depth', 'depthraw', 'init', 'albedo')]
        self.files(*rel)
        st = self.images(*rel)
        for r, s in st.items():
            need(s['size'] == [832, 1216], f'{r}: size {s["size"]} != 832x1216')
        for az in VIEWS:
            c, d, a = st[f'views/color_{az}.png'], st[f'views/depthraw_{az}.png'], st[f'views/albedo_{az}.png']
            need(c['alpha_cover'] > 0.05, f'color_{az}: character not visible ({c["alpha_cover"]:.1%})')
            need(a['alpha_cover'] > 0.05 and a['std'] > 0.01, f'albedo_{az}: empty or flat albedo pass')
            need(d['alpha_cover'] > 0.05, f'depthraw_{az}: empty depth ({d["alpha_cover"]:.1%})')
            need(0 < d['min'] and d['max'] < 1 and d['std'] > 1e-3,
                 f'depthraw_{az}: depth not encoded (min {d["min"]:.3f} max {d["max"]:.3f} std {d["std"]:.4f})')
        return '6 views (color/depth/albedo), depth range ok'

    def check_ai(self, fake):
        views = list(self.cfg['ai']['view_prompts'])
        self.files(*[f'ai/view_{az}.png' for az in views])
        return 'fake: init_*.png copied as AI views' if fake else f'{len(views)} views generated'

    def check_bake(self):
        self.files('game/character_textured.blend')
        info = self.inspect('game/character_textured.blend')
        log = open(self.p('logs', 'bake.log'), encoding='utf-8', errors='replace').read()
        cover = {}
        for name, mi, pct in re.findall(r'\[proj\] (\S+)\[(\d+)\]: \d+ texels, (\d+)% seen', log):
            cover[name] = max(cover.get(name, 0), int(pct))
        notes = []
        for name in self.cfg['project']:
            imgs = {k: v for k, v in info['proj_images'].items() if k.startswith(name + '_')}
            need(imgs, f'{name}: no projected texture ({name}_<slot>_proj) in the blend')
            ob = self.mesh(info, name)
            need(any(i in ob['images'] for i in imgs), f'{name}: projected texture not used by its materials')
            best = max(imgs.values(), key=lambda s: s['std'])
            need(best['mean'] > 0.02 and best['std'] > 0.005, f'{name}: projected texture is blank ({best})')
            need(cover.get(name, 0) >= 20, f'{name}: only {cover.get(name, 0)}% of texels seen by a view')
            notes.append(f'{name} {cover[name]}%')
        return 'coverage ' + ', '.join(notes)

    def check_parts(self):
        self.files('game/character_parts.blend', 'renders/parts/parts.txt')
        info = self.inspect('game/character_parts.blend')
        arm_name, _ = self.armature(info)
        meshes = {n: o for n, o in info['objects'].items() if o['type'] == 'MESH' and not o['hide_render']}
        unnamed = [n for n, o in meshes.items() if 'part' not in o['props']]
        need(not unnamed, f'meshes without a part name: {unnamed}')
        for n, o in meshes.items():
            cat = o['props']['part_category']
            need(o['collections'] == [f'Part_{cat}'], f'{n}: in {o["collections"]}, expected only Part_{cat}')
            need(o['parent'] == arm_name, f'{n}: part not parented to the shared armature')
            need(os.path.isfile(self.p('renders', 'parts', f'part_{n}.png')), f'{n}: no part render')
        for want in ('Body', 'Face', 'Hair'):
            need(want in meshes, f'expected part {want!r}, got {sorted(meshes)}')
        misc = sorted(n for n in meshes if n.startswith('Misc_'))
        need(not misc, f'objects without a naming rule (Misc_*): {misc}')
        cats = sorted({o['props']['part_category'] for o in meshes.values()})
        return f'{len(meshes)} parts in {", ".join(cats)}'

    def check_pose(self):
        self.files('renders/final_pose_compare.png', 'renders/final_rest_turnaround.png', 'renders/final_pose_match.png')
        self.visible('renders/final_rest_0.png', 'renders/final_pose_match.png')
        return ''

    def check_export(self):
        rep = json.load(open(self.p('export', 'report.json'), encoding='utf-8'))
        name = rep['name']
        need(not rep['failed'], f'export failures: {rep["failed"]}')
        need(rep['triangles']['total'] > 0, 'no triangles exported')
        exp = self.cfg.get('export', {})
        want = {f'{name}.fbx' if f == 'unity' else f'{name}_{f}.fbx' for f in exp.get('fbx', ['unity', 'unreal'])}
        if exp.get('gltf', True):
            want.add(f'{name}.glb')
        self.files(*[f'export/{w}' for w in sorted(want)], 'export/unity_toon_materials.json')
        for w in want:
            head = open(self.p('export', w), 'rb').read(20)
            need(head.startswith(b'glTF') if w.endswith('.glb') else head.startswith(b'Kaydara FBX Binary'), f'{w}: bad file header {head!r}')
        texs = [t for t in os.listdir(self.p('export', 'textures')) if t.endswith('.png')]
        need(texs, 'no baked albedo textures')
        big = [t for t, sz in rep['textures'].items() if max(sz) > exp.get('max_texture', 2048)]
        need(not big, f'textures above max_texture: {big}')
        note = f'{rep["triangles"]["total"]} tris, {len(texs)} textures, {", ".join(sorted(want))}, vrm: {rep["vrm"][:40]}'
        if exp.get('gltf', True):
            g = self.inspect(f'export/{name}.glb', mode='glb')
            arm_name, _ = self.armature(g)
            # the glTF importer adds an 'Icosphere' bone-display helper (toonify deletes it too)
            gm = {n: o for n, o in g['objects'].items() if o['type'] == 'MESH' and n != 'Icosphere'}
            need(gm, 'GLB has no meshes')
            unskinned = [n for n, o in gm.items() if not any(m['type'] == 'ARMATURE' for m in o['modifiers'])
                         and o['parent_type'] != 'BONE']
            need(not unskinned, f'GLB meshes not bound to the armature: {unskinned}')
            note += f'; GLB re-import: {len(gm)} meshes on {arm_name}'
        return note

    # ------------------------------------------------------------------ driver
    def stage(self, st):
        use_ai = os.environ.get('PIPE_TEST_AI') == '1'
        if st == 'ai' and not use_ai:
            os.makedirs(self.p('ai'), exist_ok=True)
            for az in self.cfg['ai']['view_prompts']:
                shutil.copy(self.p('views', f'init_{az}.png'), self.p('ai', f'view_{az}.png'))
            return self.check_ai(fake=True)
        self.run_stage(st)
        return self.check_ai(False) if st == 'ai' else getattr(self, f'check_{st}')()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--work', help='work folder (default: a new temp folder)')
    ap.add_argument('--keep', action='store_true', help='keep the work folder even when everything passes')
    ap.add_argument('--from', dest='start', choices=STAGES, help='resume in an existing --work folder')
    ap.add_argument('--no-garments', action='store_true', help='skip the extra garment-library build pass')
    ap.add_argument('--no-seed', action='store_true', help='skip the non-VRoid (Seed-san) pass')
    a = ap.parse_args()
    blender = os.environ.get('BLENDER') or shutil.which('blender')
    if not blender or not (os.path.isfile(blender) or shutil.which(blender)):
        print('SKIP: Blender not found — set BLENDER=/path/to/blender (5.x) / Blender 경로를 BLENDER 환경변수로 지정하세요')
        return 0
    if a.start and not a.work:
        ap.error('--from needs --work pointing at a previous run')
    work_root = a.work or tempfile.mkdtemp(prefix='charpipe_smoke_')
    s = Smoke(blender, work_root)
    ver = subprocess.run([blender, '--version'], capture_output=True, text=True).stdout.splitlines()
    print(f'blender: {ver[0] if ver else blender}\nengine:  {s.engine}\nwork:    {s.work}\n')
    plan = [(s, st, st) for st in STAGES[STAGES.index(a.start) if a.start else 0:]]
    if not a.no_garments:
        # every garment type not in the template, built once (toon -> style -> build only)
        g = Smoke(blender, work_root, EXTRA_GARMENTS, 'smoke_garments')
        plan += [(g, st, f'{st} (capelet_demo)') for st in ('toon', 'style', 'build')]
    if not a.no_seed:
        # a non-VRoid base: other bone names, separate meshes, import block (parts runs on the polished model)
        sd = Smoke(blender, work_root, SEED, 'smoke_seed')
        plan += [(sd, st, f'{st} (seed_test)') for st in SEED_STAGES]
    results, failed, built = [], set(), []
    for sm, st, label in plan:
        if sm in failed:
            results.append((label, 'SKIP', 0, 'earlier stage failed'))
            continue
        t0 = time.time()
        print(f'-- {label} ...', flush=True)
        try:
            note = sm.stage(st)
            results.append((label, 'PASS', time.time() - t0, note))
            if st == 'build':
                built.append(sm)
        except Fail as e:
            failed.add(sm)
            results.append((label, 'FAIL', time.time() - t0, str(e)))
        print(f'   {results[-1][1]} ({results[-1][2]:.0f}s) {results[-1][3]}', flush=True)
    covered = sorted({g['type'] for sm in built for g in sm.garments})
    print(f'\ngarment types built: {len(covered)}/{len(GARMENT_OBJECTS)} ({", ".join(covered)})')
    print('\n| stage | result | time | notes |\n|---|---|---|---|')
    for st, res, dt, note in results:
        print(f'| {st} | {res} | {dt:.0f}s | {note.splitlines()[0] if note else ""} |')
    if not failed and not a.keep and not a.work:
        shutil.rmtree(work_root, ignore_errors=True)
    elif failed:
        for sm in failed:
            print(f'\nlogs: {os.path.join(sm.work, "logs")}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
