#!/usr/bin/env python3
"""rig_map.py tests (system python3, no Blender): python3 -m unittest tests/test_rig_map.py

Fixtures are the real skeletons of base/Sendagaya_Shino.glb (VRoid, turned to face -Y) and base/Seed-san.glb
(VRM 1.0, Rigify-like names). Every other naming convention is tested by renaming those skeletons' bones."""
import json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import rig_map as R

FIX = os.path.join(ROOT, 'tests', 'fixtures')
CORE = ['hips', 'spine', 'chest', 'neck', 'head'] + [f'{r}.{s}' for r in (
    'upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg', 'foot',
    'thumb', 'index', 'middle', 'ring', 'little', 'middle_tip') for s in 'LR']


def load(name):
    with open(os.path.join(FIX, name), encoding='utf-8') as f:
        return [tuple(b) for b in json.load(f)]


SHINO, SEED = load('rig_vroid_shino.json'), load('rig_seed_san.json')
SHINO_TRUTH, SEED_TRUTH = R.map_bones(SHINO), R.map_bones(SEED)


def rename(bones, table, others='Bone.{:03d}'):
    """Rename bones: table maps old -> new; the rest get anonymous names. Returns (bones, new->old)."""
    new = {}
    for i, b in enumerate(bones):
        new[b[0]] = table.get(b[0], others.format(i) if others else b[0])
    return [(new[n], new.get(p) if p else None, h, d) for n, p, h, d in bones], {v: k for k, v in new.items()}


def by_role(truth, names):
    """{old bone: new name} from {role: new name} using the truth mapping."""
    return {truth[r]: n for r, n in names.items() if r in truth}


def check(tc, bones, back, truth, roles=CORE):
    got = R.map_bones(bones)
    for r in roles:
        if r not in truth:
            continue
        with tc.subTest(role=r):
            tc.assertIn(r, got, f'{r} not mapped')
            tc.assertEqual(back[got[r]], truth[r], r)
    return got


def finger_names(fmt, segs=(1, 2, 3), fingers=('Thumb', 'Index', 'Middle', 'Ring', 'Little')):
    out = {}
    for s, side in (('L', 'Left'), ('R', 'Right')):
        for f, F in zip(R.FINGERS, fingers):
            out[f'{f}.{s}'] = fmt.format(side=side, s=s, F=F, i=segs[0])
            out[f'{f}_tip.{s}'] = fmt.format(side=side, s=s, F=F, i=segs[-1])
    return out


class Truth(unittest.TestCase):
    def test_vroid(self):
        t = SHINO_TRUTH
        self.assertEqual(t['hips'], 'J_Bip_C_Hips'); self.assertEqual(t['upper_chest'], 'J_Bip_C_UpperChest')
        self.assertEqual(t['upper_arm.L'], 'J_Bip_L_UpperArm'); self.assertEqual(t['middle_tip.R'], 'J_Bip_R_Middle3')
        self.assertEqual(t['eye.L'], 'J_Adj_L_FaceEye'); self.assertEqual(t['toes.L'], 'J_Bip_L_ToeBase')
        self.assertEqual(len(t), len(R.ROLES))
        self.assertTrue(R.RigMap(t).is_vroid)

    def test_seed_san(self):
        t = SEED_TRUTH
        for r, b in {'head': 'head 1', 'chest': 'chest', 'lower_arm.L': 'forearm.L', 'hand.R': 'hand.R',
                     'upper_leg.L': 'thigh.L', 'lower_leg.R': 'shin.R', 'little.L': 'f_pinky.01.L',
                     'thumb_tip.R': 'thumb.03.R', 'toes.L': 'toe.L'}.items():
            self.assertEqual(t[r], b, r)
        self.assertNotIn('upper_chest', t)
        rm = R.RigMap(t)
        self.assertEqual(rm.opt('upper_chest'), 'chest')        # fallback
        self.assertFalse(rm.is_vroid)
        with self.assertRaises(KeyError):
            rm.bone('eye.L')

    def test_vrm_humanoid_table(self):
        g = {'nodes': [{'name': 'hips'}, {'name': 'up.L'}, {'name': 'th1'}, {'name': 'th3'}],
             'extensions': {'VRMC_vrm': {'humanoid': {'humanBones': {
                 'hips': {'node': 0}, 'leftUpperArm': {'node': 1}, 'leftThumbMetacarpal': {'node': 2},
                 'leftThumbDistal': {'node': 3}}}}}}
        self.assertEqual(R.vrm_humanoid(g), {'hips': 'hips', 'upper_arm.L': 'up.L', 'thumb.L': 'th1', 'thumb_tip.L': 'th3'})
        g0 = {'nodes': g['nodes'], 'extensions': {'VRM': {'humanoid': {'humanBones': [
            {'bone': 'hips', 'node': 0}, {'bone': 'leftUpperArm', 'node': 1}]}}}}
        self.assertEqual(R.vrm_humanoid(g0), {'hips': 'hips', 'upper_arm.L': 'up.L'})


class Conventions(unittest.TestCase):
    def test_unity_humanoid_on_vroid_skeleton(self):
        names = {'hips': 'Hips', 'spine': 'Spine', 'chest': 'Chest', 'upper_chest': 'UpperChest', 'neck': 'Neck',
                 'head': 'Head'}
        for s, side in (('L', 'Left'), ('R', 'Right')):
            for r, u in (('shoulder', 'Shoulder'), ('upper_arm', 'UpperArm'), ('lower_arm', 'LowerArm'), ('hand', 'Hand'),
                         ('upper_leg', 'UpperLeg'), ('lower_leg', 'LowerLeg'), ('foot', 'Foot'), ('toes', 'Toes'),
                         ('eye', 'Eye')):
                names[f'{r}.{s}'] = f'{side}{u}'
        names.update(finger_names('{side}{F}{i}'))
        bones, back = rename(SHINO, by_role(SHINO_TRUTH, names))
        check(self, bones, back, SHINO_TRUTH, CORE + ['upper_chest', 'eye.L', 'shoulder.R', 'toes.L'])

    def test_vrchat_dot_suffix(self):
        names = {'hips': 'Hips', 'spine': 'Spine', 'chest': 'Chest', 'neck': 'Neck', 'head': 'Head'}
        for s in 'LR':
            for r, u in (('shoulder', 'Shoulder'), ('upper_arm', 'Upper_arm'), ('lower_arm', 'Lower_arm'),
                         ('hand', 'Hand'), ('upper_leg', 'Upper_leg'), ('lower_leg', 'Lower_leg'), ('foot', 'Foot'),
                         ('toes', 'Toe')):
                names[f'{r}.{s}'] = f'{u}.{s}'
        names.update(finger_names('{F}_Proximal.{s}'))
        for s in 'LR':
            for f, F in zip(R.FINGERS, ('Thumb', 'Index', 'Middle', 'Ring', 'Little')):
                names[f'{f}_tip.{s}'] = f'{F}_Distal.{s}'
        bones, back = rename(SEED, by_role(SEED_TRUTH, names))
        check(self, bones, back, SEED_TRUTH)

    def test_mixamo(self):
        names = {'hips': 'mixamorig:Hips', 'spine': 'mixamorig:Spine', 'chest': 'mixamorig:Spine1',
                 'neck': 'mixamorig:Neck', 'head': 'mixamorig:Head'}
        for s, side in (('L', 'Left'), ('R', 'Right')):
            for r, u in (('shoulder', 'Shoulder'), ('upper_arm', 'Arm'), ('lower_arm', 'ForeArm'), ('hand', 'Hand'),
                         ('upper_leg', 'UpLeg'), ('lower_leg', 'Leg'), ('foot', 'Foot'), ('toes', 'ToeBase')):
                names[f'{r}.{s}'] = f'mixamorig:{side}{u}'
        names.update(finger_names('mixamorig:{side}Hand{F}{i}', fingers=('Thumb', 'Index', 'Middle', 'Ring', 'Pinky')))
        bones, back = rename(SEED, by_role(SEED_TRUTH, names))
        check(self, bones, back, SEED_TRUTH)

    def test_mixamo_three_spines(self):
        names = {'hips': 'mixamorig:Hips', 'spine': 'mixamorig:Spine', 'chest': 'mixamorig:Spine1',
                 'upper_chest': 'mixamorig:Spine2', 'neck': 'mixamorig:Neck', 'head': 'mixamorig:Head'}
        bones, back = rename(SHINO, by_role(SHINO_TRUTH, names), others=None)
        got = R.map_bones(bones)
        for r in ('spine', 'chest', 'upper_chest', 'neck'):
            self.assertEqual(back[got[r]], SHINO_TRUTH[r], r)

    def test_mmd_japanese(self):
        names = {'hips': '下半身', 'spine': '上半身', 'chest': '上半身2', 'upper_chest': '上半身3', 'neck': '首', 'head': '頭'}
        for s, jp in (('L', '左'), ('R', '右')):
            for r, u in (('shoulder', '肩'), ('upper_arm', '腕'), ('lower_arm', 'ひじ'), ('hand', '手首'),
                         ('upper_leg', '足'), ('lower_leg', 'ひざ'), ('foot', '足首'), ('toes', 'つま先'), ('eye', '目')):
                names[f'{r}.{s}'] = jp + u
            for f, F in zip(R.FINGERS, ('親指', '人指', '中指', '薬指', '小指')):
                names[f'{f}.{s}'] = f'{jp}{F}１'
                names[f'{f}_tip.{s}'] = f'{jp}{F}３'
        bones, back = rename(SHINO, by_role(SHINO_TRUTH, names))
        check(self, bones, back, SHINO_TRUTH, CORE + ['upper_chest', 'eye.L', 'toes.R'])

    def test_mmd_dot_suffix(self):
        names = {'hips': '下半身', 'spine': '上半身', 'chest': '上半身2', 'neck': '首', 'head': '頭'}
        for s in 'LR':
            for r, u in (('upper_arm', '腕'), ('lower_arm', 'ひじ'), ('hand', '手首'), ('upper_leg', '足'),
                         ('lower_leg', 'ひざ'), ('foot', '足首')):
                names[f'{r}.{s}'] = f'{u}.{s}'
        bones, back = rename(SEED, by_role(SEED_TRUTH, names))
        check(self, bones, back, SEED_TRUTH, [r for r in CORE if not any(f in r for f in R.FINGERS)])

    def test_bip001(self):
        names = {'hips': 'Bip001 Pelvis', 'spine': 'Bip001 Spine', 'chest': 'Bip001 Spine1', 'neck': 'Bip001 Neck',
                 'head': 'Bip001 Head'}
        for s in 'LR':
            for r, u in (('shoulder', 'Clavicle'), ('upper_arm', 'UpperArm'), ('lower_arm', 'Forearm'), ('hand', 'Hand'),
                         ('upper_leg', 'Thigh'), ('lower_leg', 'Calf'), ('foot', 'Foot'), ('toes', 'Toe0')):
                names[f'{r}.{s}'] = f'Bip001 {s} {u}'
            for k, f in enumerate(R.FINGERS):
                names[f'{f}.{s}'] = f'Bip001 {s} Finger{k}'
                names[f'{f}_tip.{s}'] = f'Bip001 {s} Finger{k}2'
        bones, back = rename(SEED, by_role(SEED_TRUTH, names))
        check(self, bones, back, SEED_TRUTH)

    def test_cats_style(self):
        names = {'hips': 'Hips', 'spine': 'Spine', 'chest': 'Chest', 'neck': 'Neck', 'head': 'Head'}
        for s, side in (('L', 'Left'), ('R', 'Right')):
            for r, u in (('shoulder', 'shoulder'), ('upper_arm', 'arm'), ('lower_arm', 'elbow'), ('hand', 'wrist'),
                         ('upper_leg', 'leg'), ('lower_leg', 'knee'), ('foot', 'ankle'), ('toes', 'toe')):
                names[f'{r}.{s}'] = f'{side} {u}'
        names.update(finger_names('{F}{i}_{s}'))
        bones, back = rename(SEED, by_role(SEED_TRUTH, names))
        check(self, bones, back, SEED_TRUTH)

    def test_parse(self):
        self.assertEqual(R.parse('J_Bip_L_UpperArm'), ('L', 'upperarm'))
        self.assertEqual(R.parse('mixamorig:RightForeArm'), ('R', 'forearm'))
        self.assertEqual(R.parse('Bip001 L Thigh'), ('L', 'thigh'))
        self.assertEqual(R.parse('右ひじ'), ('R', 'ひじ'))
        self.assertEqual(R.parse('f_ring.01.L'), ('L', 'fring01'))
        self.assertEqual(R.parse('head 1'), (None, 'head1'))
        self.assertIsNone(R.classify('J_Bip_L_Index3_end'))
        self.assertIsNone(R.classify('robo_upper_arm.L'))
        self.assertIsNone(R.classify('forearm.twist.L'))
        self.assertIsNone(R.classify('左足IK'))


class Geometry(unittest.TestCase):
    def test_anonymous_seed_san(self):
        """No names at all: the body comes from geometry (the one-sided robot arm on the backpack is ignored);
        fingers with metacarpal 'palm' bones are only approximate (tip within 4 cm)."""
        bones, back = rename(SEED, {})
        got = check(self, bones, back, SEED_TRUTH, [r for r in CORE if not any(f in r for f in R.FINGERS)]
                    + ['thumb_tip.L', 'thumb_tip.R'])
        sk = R.Skeleton(SEED)
        for s in 'LR':
            a, b = sk.head[back[got[f'middle_tip.{s}']]], sk.head[SEED_TRUTH[f'middle_tip.{s}']]
            self.assertLess(sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5, 0.04)

    def test_anonymous_vroid(self):
        bones, back = rename(SHINO, {})
        check(self, bones, back, SHINO_TRUTH,
              ['hips', 'neck', 'head'] + [f'{r}.{s}' for r in ('upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg',
                                                               'foot', 'thumb', 'middle_tip') for s in 'LR'])

    def test_partial_names_fill_from_hierarchy(self):
        """Only Hips/Head and the upper arms are named; the rest comes from hierarchy + geometry."""
        names = {'hips': 'Hips', 'head': 'Head', 'upper_arm.L': 'Arm_L', 'upper_arm.R': 'Arm_R'}
        bones, back = rename(SEED, by_role(SEED_TRUTH, names))
        check(self, bones, back, SEED_TRUTH, ['hips', 'head', 'neck'] + [f'{r}.{s}' for r in (
            'upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg', 'foot') for s in 'LR'])

    def test_overrides_win(self):
        got = R.map_bones(SEED, overrides={'head': 'neck', 'nope': 'x', 'chest': 'missing bone'})
        self.assertEqual(got['head'], 'neck')
        self.assertEqual(got['chest'], 'chest')

    def test_limb_sets_skip_secondary_chains(self):
        sk = R.Skeleton(SHINO)
        rm = R.RigMap(R.map_bones(sk), sk)
        legs = rm.limb('L', 'leg')
        self.assertIn('J_Bip_L_ToeBase_end', legs)
        self.assertFalse(any('Skirt' in b for b in legs))
        arm = rm.limb('R', 'arm')
        self.assertIn('J_Bip_R_Thumb3_end', arm)
        self.assertNotIn('J_Bip_R_Shoulder', arm)
        sk2 = R.Skeleton(SEED)
        rm2 = R.RigMap(R.map_bones(sk2), sk2)
        self.assertIn('forearm.twist.L', rm2.limb('L'))
        self.assertNotIn('foot_rope_L', rm2.limb('L', 'leg'))

    def test_side_check(self):
        sk = R.Skeleton(SHINO)
        self.assertEqual(R._sides_consistent(sk, SHINO_TRUTH), 'ok')
        mirrored = [(n, p, (-h[0], -h[1], h[2]), d) for n, p, h, d in SHINO]
        self.assertEqual(R._sides_consistent(R.Skeleton(mirrored), SHINO_TRUTH), 'mirrored')


if __name__ == '__main__':
    unittest.main()
