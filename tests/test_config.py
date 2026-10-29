#!/usr/bin/env python3
"""Config schema + validator tests (system python3, no Blender): python3 -m unittest tests/test_config.py"""
import ast, copy, glob, json, os, re, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import config_check as cc

SCHEMA = cc.load_schema()
TEMPLATE = os.path.join(ROOT, 'characters', '_template', 'character.json')
BOOTH = os.path.join(ROOT, 'characters', '_booth_template', 'character.json')
ALL = ['toon', 'style', 'build', 'polish', 'views', 'ai', 'bake', 'parts', 'pose', 'export']


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def errors(cfg):
    return cc.schema_errors(cfg, SCHEMA)


def template():
    return json.loads(read(TEMPLATE))


class BundledConfigs(unittest.TestCase):
    def test_every_character_config_is_valid(self):
        paths = glob.glob(os.path.join(ROOT, 'characters', '*', 'character.json'))
        self.assertIn(TEMPLATE, paths)
        self.assertIn(BOOTH, paths)
        for p in paths:
            with self.subTest(p):
                cfg = cc.load_config(p)
                stages = [s for s in ALL if s != 'ai' or 'ai' in cfg]   # some demos skip the ai stage
                if p == BOOTH:      # its base file is the user's purchase: everything but the missing files must pass
                    self.assertEqual(cc.schema_errors(cfg, SCHEMA), [])
                    self.assertEqual([e for e in cc.pipeline_errors(cfg, stages) if 'file not found' not in e], [])
                else:
                    cc.validate_file(p, stages)

    def test_bone_roles_match_rig_map(self):
        sys.path.insert(0, ROOT)
        import rig_map
        self.assertEqual(SCHEMA['$defs']['boneRole']['enum'], rig_map.ROLES)

    def test_vroid_names_match_bkit(self):
        tree = ast.parse(read(os.path.join(ROOT, 'bkit.py')))
        fcl = next(ast.literal_eval(n.value) for n in tree.body
                   if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'VROID_FCL')
        self.assertEqual(SCHEMA['$defs']['vroidFcl']['enum'], fcl)

    def test_view_names_match_project_views(self):
        src = read(os.path.join(ROOT, 'project_views.py'))
        views = ast.literal_eval(src.split('VIEWS = ', 1)[1].split('\n', 1)[0])
        self.assertEqual(SCHEMA['properties']['ai']['properties']['view_prompts']['propertyNames']['enum'],
                         [str(v) for v in views])

    def test_garment_types_match_modules(self):
        mods = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(ROOT, 'garments', '*.py'))
                      if not p.endswith('__init__.py'))
        self.assertEqual(sorted(SCHEMA['$defs']['garment']['properties']['type']['enum']), mods)
        self.assertEqual(sorted(cc.GARMENT_OBJECTS), mods)

    def test_garment_params_match_code(self):
        """Every p.get('x') / ctx.colors(p, role=...) in a garment module is in its params schema, and vice versa."""
        for t in cc.GARMENT_OBJECTS:
            with self.subTest(t):
                src = read(os.path.join(ROOT, 'garments', f'{t}.py'))
                used = set(re.findall(r"\bp\.get\('(\w+)'", src)) | {'colors', 'frames'}
                roles = set()
                for args in re.findall(r'ctx\.colors\(p, ([^)]*)\)', src):
                    roles |= set(re.findall(r'(\w+)=', args))
                props = SCHEMA['$defs'][f'params_{t}']['properties']
                self.assertEqual(set(props), used)
                self.assertEqual(set(props['colors']['properties']), roles)

    def test_garment_objects_match_code(self):
        for t, objs in cc.GARMENT_OBJECTS.items():
            with self.subTest(t):
                names = set()
                for n in re.findall(r"make_obj\(f?'([^']+)'", read(os.path.join(ROOT, 'garments', f'{t}.py'))):
                    names |= {n.replace('{side}', s) for s in 'LR'} if '{side}' in n else {n}
                self.assertEqual(names, set(objs))
        allowed = set(SCHEMA['$defs']['projectObject']['anyOf'][0]['enum'])
        self.assertLessEqual(cc.ALL_GARMENT_OBJECTS, allowed)

    def test_export_fbx_flavours_match_code(self):
        src = read(os.path.join(ROOT, 'export_game.py'))
        flav = set(re.findall(r"^    '(\w+)': dict\(apply_scale_options", src, re.M))
        self.assertEqual(set(SCHEMA['properties']['export']['properties']['fbx']['anyOf'][0]['enum']), flav)

    def test_schema_documents_every_key_the_template_uses(self):
        def walk(cfg, sch, path):
            sch = cc._Validator(SCHEMA).resolve(sch)
            for k, v in cfg.items():
                sub = sch.get('properties', {}).get(k)
                self.assertTrue(sub or isinstance(sch.get('additionalProperties'), dict) or 'propertyNames' in sch,
                                f'{path}.{k} not in schema')
                if sub and isinstance(v, dict):
                    walk(v, sub, f'{path}.{k}')
        walk(template(), SCHEMA, '')

    def test_agrees_with_jsonschema_when_installed(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest('jsonschema not installed (optional cross-check)')
        jsonschema.Draft202012Validator.check_schema(SCHEMA)
        v = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
        good = [template()] + [cc.load_config(p) for p in glob.glob(os.path.join(ROOT, 'characters', '*', 'character.json'))]
        for cfg in good + BAD_CASES():
            with self.subTest(json.dumps(cfg)[:80]):
                self.assertEqual(bool(errors(cfg)), bool(list(v.iter_errors(cfg))))


def BAD_CASES():
    out = []
    def mk(fn):
        c = template(); fn(c); out.append(c)
    mk(lambda c: c['toon']['palette'].__setitem__('HAIR', ['#zzzzzz', '#ffffff']))
    mk(lambda c: c['toon']['palette'].__setitem__('HAIR', ['#ffffff']))
    mk(lambda c: c['outfit']['colors'].__setitem__('coat', ['#ffffff']))
    mk(lambda c: c['face']['expression'].__setitem__('MTH_Z', 0.5))
    mk(lambda c: c['face']['expression'].__setitem__('MTH_A', 1.5))
    mk(lambda c: c['toon'].__setitem__('pallete', {}))
    mk(lambda c: c['ai'].pop('seed'))
    mk(lambda c: c['ai']['view_prompts'].__setitem__('30', 'x'))
    mk(lambda c: c.__setitem__('project', ['coat']))
    mk(lambda c: c.__setitem__('project', []))
    mk(lambda c: c['toon'].__setitem__('shade_tint', [1, 1]))
    mk(lambda c: c['toon'].__setitem__('arm', True))
    mk(lambda c: c.__setitem__('base', 'base/model.png'))
    mk(lambda c: c.pop('reference'))
    mk(lambda c: c['outfit']['garments'].append({'type': 'open_cote'}))
    mk(lambda c: c['outfit']['garments'][0].__setitem__('params', {'lenght': 0.1}))
    mk(lambda c: c['outfit']['garments'][0].__setitem__('params', {'colors': {'coat': ['#ffffff']}}))
    mk(lambda c: c['outfit']['garments'][0].__setitem__('params', {'colors': {'sleeve': 'coat'}}))
    mk(lambda c: c['outfit']['garments'][1].__setitem__('params', {'radii': [0.1, 0.1]}))
    mk(lambda c: c['outfit']['garments'][0].__setitem__('layer', 3))
    mk(lambda c: c['parts'].__setitem__('material_parts', [['Tops(', 'Top']]))
    mk(lambda c: c['parts'].__setitem__('material_parts', [['Tops', 'my top']]))
    mk(lambda c: c['export'].__setitem__('subsurf', 'high'))
    mk(lambda c: c['export'].__setitem__('fbx', ['godot']))
    mk(lambda c: c['export'].__setitem__('max_texture', 32))
    mk(lambda c: c.__setitem__('import', {'forward': 'front'}))
    mk(lambda c: c.__setitem__('import', {'scale': 0}))
    mk(lambda c: c.__setitem__('import', {'bones': {'upperarm.L': 'Arm_L'}}))
    mk(lambda c: c.__setitem__('import', {'delete': ['Hair(']}))
    mk(lambda c: c.__setitem__('import', {'body_mesh': []}))
    mk(lambda c: c.__setitem__('import', {'separate': {'Body': {}}}))
    mk(lambda c: c.__setitem__('import', {'colection': 'Avatar'}))
    mk(lambda c: c['face'].__setitem__('shape_keys', {'vrc.v_aa': 1.5}))
    mk(lambda c: c['face'].__setitem__('iris_layout', 'both'))
    mk(lambda c: c.__setitem__('polish', {'blush': 2}))
    mk(lambda c: c.__setitem__('polish', {'cheek_offset': [0.1]}))
    mk(lambda c: c['parts'].__setitem__('object_parts', [['^Body$', 'my body']]))
    mk(lambda c: c['parts'].__setitem__('object_parts', [['^Body$', 'Body', 'Skin']]))
    mk(lambda c: c['toon'].__setitem__('face_center', [0, 0.1]))
    return out


class Messages(unittest.TestCase):
    def one(self, mutate, *needles):
        c = template(); mutate(c)
        errs = errors(c)
        self.assertTrue(errs, 'expected an error')
        text = '\n'.join(errs)
        for n in needles:
            self.assertIn(n, text)
        # every message is bilingual: Korean + ' / ' + English
        for e in errs:
            self.assertRegex(e, '[가-힣]'); self.assertIn(' / ', e)
        return errs

    def test_bad_colour(self):
        self.one(lambda c: c['toon']['palette'].__setitem__('HAIR', ['#zzzzzz', '#fff']),
                 'toon.palette.HAIR[0]', '#RRGGBB', 'toon.palette.HAIR[1]')

    def test_gradient_too_short(self):
        self.one(lambda c: c['toon']['palette'].__setitem__('HAIR', ['#ffffff']), 'at least 2')

    def test_colour_pair(self):
        self.one(lambda c: c['outfit']['colors'].__setitem__('coat', ['#ffffff']), 'outfit.colors.coat', 'exactly 2')

    def test_unknown_expression_suggests(self):
        self.one(lambda c: c['face']['expression'].__setitem__('MTH_Ah', 0.5), 'face.expression.MTH_Ah', 'did you mean: MTH_A')

    def test_expression_range(self):
        self.one(lambda c: c['face']['expression'].__setitem__('MTH_A', 1.5), '<= 1')

    def test_typo_key(self):
        self.one(lambda c: c['toon'].__setitem__('pallete', {}), 'toon.pallete', 'did you mean: palette')

    def test_missing_ai_key(self):
        self.one(lambda c: c['ai'].pop('seed'), "'seed'")

    def test_bad_view(self):
        self.one(lambda c: c['ai']['view_prompts'].__setitem__('30', 'x'), 'view_prompts.30')

    def test_project_object(self):
        self.one(lambda c: c.__setitem__('project', ['coat']), 'project[0]', 'did you mean: Coat')

    def test_bool_is_not_number(self):
        self.one(lambda c: c['toon'].__setitem__('arm', True), 'toon.arm', 'expected number')

    def test_unknown_garment_suggests(self):
        self.one(lambda c: c['outfit']['garments'].append({'type': 'open_cote'}), 'outfit.garments[6].type', 'did you mean: open_coat')

    def test_garment_param_typo(self):
        self.one(lambda c: c['outfit']['garments'][0].__setitem__('params', {'lenght': 0.1}),
                 'outfit.garments[0].params.lenght', 'did you mean: length')

    def test_garment_colour_role(self):
        self.one(lambda c: c['outfit']['garments'][0].__setitem__('params', {'colors': {'coat': ['#ffffff']}}),
                 'params.colors.coat', 'outfit.colors')
        self.one(lambda c: c['outfit']['garments'][0].__setitem__('params', {'colors': {'sleeve': 'coat'}}),
                 'params.colors.sleeve', 'unknown key')

    def test_sleeve_radii(self):
        self.one(lambda c: c['outfit']['garments'][1].__setitem__('params', {'radii': [0.1, 0.1]}), 'exactly 4')

    def test_parts_rules(self):
        self.one(lambda c: c['parts'].__setitem__('material_parts', [['Tops(', 'Top']]), 'parts.material_parts[0][0]', 'regular expression')
        self.one(lambda c: c['parts'].__setitem__('material_parts', [['Tops', 'my top']]), 'parts.material_parts[0][1]', 'letter')
        self.one(lambda c: c['parts'].__setitem__('material_parts', [['Tops']]), 'exactly 2')

    def test_export_block(self):
        self.one(lambda c: c['export'].__setitem__('subsurf', 'high'), 'export.subsurf', '"auto"')
        self.one(lambda c: c['export'].__setitem__('fbx', ['godot']), 'export.fbx', 'unity')
        self.one(lambda c: c['export'].__setitem__('max_texture', 32), '>= 64')

    def test_import_block(self):
        self.one(lambda c: c.__setitem__('import', {'forward': 'front'}), 'import.forward', '-Y')
        self.one(lambda c: c.__setitem__('import', {'scale': 0}), 'import.scale', '"auto"')
        self.one(lambda c: c.__setitem__('import', {'bones': {'upperarm.L': 'Arm_L'}}), 'import.bones.upperarm.L',
                 'did you mean: upper_arm.L')
        self.one(lambda c: c.__setitem__('import', {'delete': ['Hair(']}), 'import.delete[0]', 'regular expression')
        self.one(lambda c: c.__setitem__('import', {'colection': 'Avatar'}), 'import.colection', 'did you mean: collection')
        self.one(lambda c: c.__setitem__('import', {'body_mesh': 3}), 'import.body_mesh', 'object name')

    def test_project_names_free_with_import(self):
        c = template(); c['project'] = ['MyCoatMesh']
        self.assertTrue(errors(c))                       # VRoid base: only known object names
        c['import'] = {}
        self.assertEqual(errors(c), [])                  # other bases: any object name

    def test_face_and_polish_keys(self):
        self.one(lambda c: c['face'].__setitem__('shape_keys', {'vrc.v_aa': 1.5}), 'face.shape_keys.vrc.v_aa', '<= 1')
        self.one(lambda c: c.__setitem__('polish', {'blush': 2}), 'polish.blush', '<= 1')
        self.one(lambda c: c['parts'].__setitem__('object_parts', [['^Body$', 'my body']]), 'parts.object_parts[0][1]', '{name}')
        c = template(); c['face']['shape_keys'] = {'vrc.v_aa': 0.4, 'あ': 0.2}; c['parts']['object_parts'] = [['(?i)hair', 'Hair_{name}']]
        c['toon']['palette']['object:(?i)^hair'] = ['#000000', '#ffffff']
        self.assertEqual(errors(c), [])

    def test_notes_allowed(self):
        c = template(); c['_note'] = 'memo'; c['toon']['_메모'] = 'x'
        self.assertEqual(errors(c), [])


class Files(unittest.TestCase):
    def write(self, text):
        fd, p = tempfile.mkstemp(suffix='.json'); os.close(fd)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        self.addCleanup(os.remove, p)
        return p

    def test_syntax_error_has_line(self):
        p = self.write('{\n  "base": "base/Sendagaya_Shino.glb",\n}\n')
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p)
        self.assertIn('line 3', str(e.exception)); self.assertIn('줄', str(e.exception))

    def test_duplicate_key(self):
        p = self.write('{"base": "base/Sendagaya_Shino.glb", "base": "x.glb", "reference": "ref/reference.webp"}')
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p)
        self.assertIn("duplicate key 'base'", str(e.exception))

    def test_missing_files(self):
        c = template(); c['base'] = 'base/nope.glb'
        p = self.write(json.dumps(c))
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p, ALL)
        self.assertIn("file not found 'base/nope.glb'", str(e.exception))

    def test_stage_dependent_requirements(self):
        c = template(); del c['ai']; del c['project']
        p = self.write(json.dumps(c))
        cc.validate_file(p, ['toon', 'style'])            # fine without ai/project
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p, ['ai', 'bake'])
        self.assertIn("needs an 'ai' section", str(e.exception)); self.assertIn("needs a 'project' list", str(e.exception))

    def test_project_needs_its_garment(self):
        c = template(); c['outfit']['garments'] = [g for g in c['outfit']['garments'] if g['type'] != 'hood_down']
        p = self.write(json.dumps(c))
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p, ALL)
        self.assertIn("'Hood' is only built by the 'hood_down' garment", str(e.exception))
        c['outfit'].pop('garments'); c['project'] = ['Cape']        # default outfit has no cape
        p = self.write(json.dumps(c))
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p, ALL)
        self.assertIn("'cape' garment", str(e.exception))

    def test_colour_role_name_must_exist(self):
        c = template(); c['outfit']['garments'][0]['params'] = {'colors': {'coat': 'navy'}}
        p = self.write(json.dumps(c))
        with self.assertRaises(cc.ConfigError) as e:
            cc.validate_file(p, ALL)
        self.assertIn("'navy' is not a colour name in outfit.colors", str(e.exception))
        c['outfit']['colors']['navy'] = ['#2c3550', '#1b2136']
        cc.validate_file(self.write(json.dumps(c)), ALL)

    def test_runner_check_flag(self):
        c = template(); c['toon']['palette']['HAIR'] = ['red', '#ffffff']
        p = self.write(json.dumps(c))
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'run_pipeline.py'), p, '--check'], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('toon.palette.HAIR[0]', r.stderr)
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'run_pipeline.py'), TEMPLATE, '--check'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == '__main__':
    unittest.main()
