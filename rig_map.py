# Map any humanoid armature to canonical roles (hips, spine, chest, upper_chest, neck, head, eye/shoulder/
# upper_arm/lower_arm/hand/fingers/upper_leg/lower_leg/foot/toes .L/.R) so the pipeline never hard-codes a
# rig's bone names.
#
# Resolution order per role: config overrides (character.json import.bones) > VRM humanoid table (glTF
# VRM / VRMC_vrm extension) > bone-name patterns (VRoid J_Bip_*, Unity humanoid / VRChat, Mixamo, CATS,
# MMD Japanese 頭/首/腕/ひじ/手首/足/ひざ/足首, Bip001, Rigify-like upper_arm.L / thigh.L) > geometry
# (hierarchy + joint positions; character faces -Y, +Z up, its left side at +X).
#
# The pure functions (map_bones, ...) work on plain (name, parent, head xyz, deform) tuples and are unit-tested
# without Blender (tests/test_rig_map.py); from_armature()/get() wrap them for bpy armatures and cache the result
# on the armature object as arm['rig_map'] (JSON) so every later stage resolves the same bones.
import json, re, unicodedata

SIDES = ('L', 'R')
FINGERS = ('thumb', 'index', 'middle', 'ring', 'little')
CENTER = ('hips', 'spine', 'chest', 'upper_chest', 'neck', 'head')
LIMBS = ('eye', 'shoulder', 'upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg', 'foot', 'toes')
ROLES = list(CENTER) + [f'{r}.{s}' for r in LIMBS + FINGERS + tuple(f + '_tip' for f in FINGERS) for s in SIDES]
# optional roles fall back to their parent role (a rig without UpperChest uses Chest, ...)
FALLBACK = {'upper_chest': 'chest', 'chest': 'spine'}
# branches under limb bones that are not part of the limb (skirt / sleeve / hair physics bones, ...)
SECONDARY = re.compile(r'(?i)(^|[_.\s:|-])(j_sec|sec|skirt|cloth|hair|ribbon|bust|breast|tail|phys|dyn|acc|coat|'
                       r'sleeve|hood|cape|frill|lace|bag|rope|robo|wire)')

# ------------------------------------------------------------------------------------------- name parsing
_PREFIX = re.compile(r'(?i)^(J_(Bip|Adj|Sec)_(C_)?|ValveBiped\.Bip01_|Bip0*1[ _]|DEF[-_.]|ORG[-_.]|MCH[-_.]|'
                     r'CC_Base_|Character1_|cf_[jd]_|b_)')
_SIDE_TOKEN = re.compile(r'(?i)(?:^|(?<=[_.\s:\-]))(left|right|l|r)(?=$|[_.\s:\-]|\d)')
_SIDE_CAMEL = re.compile(r'(Left|Right|LEFT|RIGHT|^left|^right|(?<=[_\s.])left|(?<=[_\s.])right|left$|right$)')
_SEP = re.compile(r'[\s_.\-:|]+')

CENTER_PAT = [
    ('hips', r'hips?|pelvis|下半身|腰'),
    ('upper_chest', r'upperchest|上半身3'),
    ('chest', r'chest|上半身2|breastbone'),
    ('spine', r'spine\d*|上半身|abdomen|torso|waist'),
    ('neck', r'neck\d*|首'),
    ('head', r'head\d*|頭'),
]
LIMB_PAT = [
    ('eye', r'(face)?eye(ball)?|目'),
    ('shoulder', r'shoulder|clavicle|collarbone|collar|肩'),
    ('upper_arm', r'upperarm|uparm|arm|腕'),
    ('lower_arm', r'lowerarm|forearm|loarm|elbow|ひじ|肘'),
    ('hand', r'hand|wrist|手首'),
    ('upper_leg', r'upperleg|upleg|thigh|太もも'),
    ('lower_leg', r'lowerleg|calf|shin|knee|ひざ|膝'),
    ('foot', r'foot|ankle|足首'),
    ('toes', r'toes?\d*|toebase|toe0|つま先|足先'),
    ('leg', r'leg|足'),                              # ambiguous: Mixamo Leg = shin, CATS/MMD leg = thigh
]
FINGER_KEY = {'thumb': r'thumb|親指', 'index': r'index|pointer|人指|人差指', 'middle': r'middle|中指',
              'ring': r'ring|薬指', 'little': r'little|pinky|小指'}
_FINGER_RE = {f: re.compile(r'^(f|hand|finger)?(' + k + r')(finger)?(\d+|proximal|intermediate|distal|metacarpal)?$')
              for f, k in FINGER_KEY.items()}
_BIP_FINGER = re.compile(r'^finger([0-4])(\d*)$')


def parse(name):
    """-> (side 'L'/'R'/None, compact lowercase base without side/prefix/separators)."""
    n = unicodedata.normalize('NFKC', name)
    n = re.split(r'[:|]', n)[-1] or n                    # mixamorig:Hips, Armature|Hips
    for _ in range(3):
        n2 = _PREFIX.sub('', n)
        if n2 == n:
            break
        n = n2
    side = None
    if '左' in n or '右' in n:
        side = 'L' if '左' in n else 'R'
        n = n.replace('左', '').replace('右', '')
    else:
        m = _SIDE_TOKEN.search(n)
        if m:
            side = 'L' if m.group(1).lower() in ('l', 'left') else 'R'
            n = n[:m.start()] + ' ' + n[m.end():]
        else:
            m = _SIDE_CAMEL.search(n)
            if m:
                side = 'L' if m.group(1).lower() == 'left' else 'R'
                n = n[:m.start()] + ' ' + n[m.end():]
    return side, _SEP.sub('', n).lower()


def classify(name):
    """Name-only guess: (role, side, finger_segment) or None. role 'leg' / 'torso' are resolved later."""
    side, base = parse(name)
    if not base or base.endswith('end') or re.search(r'ik|twist|roll|pole|target|nub|helper|parent|dummy', base):
        return None
    if side is None:
        for role, pat in CENTER_PAT:
            if re.fullmatch(pat, base):
                return ('torso' if role in ('spine', 'chest', 'upper_chest') else role), None, base
        return None
    for role, pat in LIMB_PAT:
        if re.fullmatch(pat, base):
            return role, side, None
    m = _BIP_FINGER.match(base)
    if m:
        return FINGERS[int(m.group(1))], side, m.group(2)
    for f, rx in _FINGER_RE.items():
        if rx.match(base):
            return f, side, base
    return None


# ------------------------------------------------------------------------------------------- the skeleton
class Skeleton:
    def __init__(self, bones):
        """bones: iterable of (name, parent or None, (x, y, z) head in world space, deform)."""
        self.order = [b[0] for b in bones]
        self.parent = {b[0]: b[1] for b in bones}
        self.head = {b[0]: tuple(float(c) for c in b[2]) for b in bones}
        self.deform = {b[0]: bool(b[3]) if len(b) > 3 else True for b in bones}
        self.children = {n: [] for n in self.order}
        for n, p in self.parent.items():
            if p in self.children:
                self.children[p].append(n)
        self.depth = {}
        for n in self.order:
            d, p = 0, self.parent.get(n)
            while p is not None and d < 1000:
                d += 1; p = self.parent.get(p)
            self.depth[n] = d

    def ancestors(self, n):
        out, p = [], self.parent.get(n)
        while p is not None:
            out.append(p); p = self.parent.get(p)
        return out

    def is_ancestor(self, a, n):
        return a in self.ancestors(n)

    def descendants(self, n, skip=None):
        out, stack = [], list(self.children.get(n, []))
        while stack:
            c = stack.pop()
            if skip and skip(c):
                continue
            out.append(c); stack += self.children.get(c, [])
        return out

    def path(self, a, b):
        """Bones strictly below a down to b (inclusive), or None when b is not under a."""
        chain = [b] + self.ancestors(b)
        if a not in chain:
            return None
        return chain[:chain.index(a)][::-1]

    def main_child(self, n, avoid=()):
        """Child with the biggest subtree (the limb continues there), ignoring twist / secondary bones."""
        kids = [c for c in self.children.get(n, []) if c not in avoid and not SECONDARY.search(c)
                and not re.search(r'(?i)twist|roll|_end$|\.end$|nub', c)]
        if not kids:
            kids = [c for c in self.children.get(n, []) if c not in avoid]
        if not kids:
            return None
        return max(kids, key=lambda c: (len(self.descendants(c)), -self.order.index(c)))

    def lca(self, a, b):
        anc = [a] + self.ancestors(a)
        for x in [b] + self.ancestors(b):
            if x in anc:
                return x
        return None


def _shallowest(sk, names):
    return min(names, key=lambda n: (sk.depth[n], not sk.deform[n], sk.order.index(n))) if names else None


# ------------------------------------------------------------------------------------------- mapping
def map_names(sk):
    """Name-pattern pass. Returns {role: bone}."""
    cand = {}
    finger = {}
    legs = {'L': [], 'R': []}
    torso = []
    for n in sk.order:
        c = classify(n)
        if c is None:
            continue
        role, side, seg = c
        if role in FINGERS:
            finger.setdefault((role, side), []).append(n)
        elif role == 'leg':
            legs[side].append(n)
        elif role == 'torso':
            torso.append((n, seg))
        else:
            cand.setdefault(role if side is None else f'{role}.{side}', []).append(n)
    out = {}
    for role, names in cand.items():
        out[role] = _shallowest(sk, names)
    for side in SIDES:          # bare 'leg' / 足: thigh unless a thigh is named, then shin
        for n in sorted(legs[side], key=lambda n: sk.depth[n]):
            if f'upper_leg.{side}' not in out:
                out[f'upper_leg.{side}'] = n
            elif f'lower_leg.{side}' not in out and sk.is_ancestor(out[f'upper_leg.{side}'], n):
                out[f'lower_leg.{side}'] = n
    for (f, side), names in finger.items():
        root = _shallowest(sk, names)
        chain = [n for n in names if n == root or sk.is_ancestor(root, n)]
        out[f'{f}.{side}'] = root
        out[f'{f}_tip.{side}'] = max(chain, key=lambda n: (sk.depth[n], -sk.order.index(n)))
    # torso chain between hips and neck
    named = {seg: n for n, seg in torso}
    if 'chest' in named:
        out['chest'] = named['chest']
    if 'upperchest' in named:
        out['upper_chest'] = named['upperchest']
    for n, seg in torso:
        if seg in ('上半身2',):
            out.setdefault('chest', n)
        if seg in ('上半身3',):
            out.setdefault('upper_chest', n)
    if torso:
        _assign_torso(sk, out, [n for n, _ in torso])
    return out


def _assign_torso(sk, out, cands=None):
    hips, neck = out.get('hips'), out.get('neck')
    chain = None
    if hips and neck:
        chain = sk.path(hips, neck)
        chain = chain[:-1] if chain else None
    if not chain and cands:
        chain = sorted(cands, key=lambda n: sk.depth[n])
    if not chain:
        return
    rest = [n for n in chain if n not in (out.get('chest'), out.get('upper_chest'))]
    if 'spine' not in out and rest:
        out['spine'] = rest[0]
    left = [n for n in chain if n not in out.values()]
    if 'upper_chest' not in out and 'chest' in out:
        above = [n for n in left if sk.is_ancestor(out['chest'], n)]
        if above:
            out['upper_chest'] = above[0]
    elif 'chest' not in out:
        if len(left) >= 2 and 'upper_chest' not in out:
            out['upper_chest'], out['chest'] = left[-1], left[-2]
        elif left:
            out['chest'] = left[-1]


def _fill_hierarchy(sk, out):
    """Missing limb joints from their neighbours in the hierarchy (twist bones skipped)."""
    for s in SIDES:
        g = lambda r: out.get(f'{r}.{s}')
        if not g('upper_arm') and g('shoulder'):
            out[f'upper_arm.{s}'] = sk.main_child(g('shoulder'))
        if not g('upper_arm') and g('lower_arm'):
            out[f'upper_arm.{s}'] = sk.parent.get(g('lower_arm'))
        if g('lower_arm') and not g('hand'):
            h = _walk_to_hand(sk, g('lower_arm'))
            if h and (not classify(h) or classify(h)[0] == 'hand'):
                out[f'hand.{s}'] = h
        for a, b in (('upper_arm', 'lower_arm'), ('upper_leg', 'lower_leg'),
                     ('lower_leg', 'foot'), ('foot', 'toes')):
            if g(a) and not g(b):
                c = sk.main_child(g(a))
                if c and not classify(c) or (c and classify(c)[0] == b):
                    if b != 'toes' or sk.head[c][2] < sk.head[g(a)][2] + 0.02:
                        out[f'{b}.{s}'] = c
        if not g('shoulder') and g('upper_arm'):
            p = sk.parent.get(g('upper_arm'))
            if p and p not in out.values() and not SECONDARY.search(p):
                out[f'shoulder.{s}'] = p


def _geo_fingers(sk, out, s, hand):
    """Fingers from the leaves under the hand: thumb = the chain reaching most to the front/down, the rest
    front to back. Chains of 4+ own bones are taken as 3 phalanges + an end bone."""
    leaves = [n for n in sk.descendants(hand) if not sk.children[n] and not SECONDARY.search(n)]
    if len(leaves) < 2:
        return
    paths = {l: sk.path(hand, l) for l in leaves}
    share = {}
    for p in paths.values():
        for n in p:
            share[n] = share.get(n, 0) + 1
    chains = {}
    for l, p in paths.items():
        own = [n for n in p if share[n] == 1]
        if not own:
            continue
        if len(own) >= 4 or re.search(r'(?i)_end$|\.end$|nub', own[-1]):
            own = own[:-1]
        chains[l] = own[-3:] if len(own) > 3 else own
    if len(chains) < 2:
        return
    hx = sk.head[hand]
    tipz = lambda l: sk.head[chains[l][-1]]
    thumb = min(chains, key=lambda l: (tipz(l)[1] - hx[1]) + 0.5 * (tipz(l)[2] - hx[2]))
    rest = sorted([l for l in chains if l != thumb], key=lambda l: sk.head[chains[l][0]][1])
    for f, l in zip(('thumb',) + FINGERS[1:1 + len(rest)], [thumb] + rest[:4]):
        out[f'{f}.{s}'] = chains[l][0]
        out[f'{f}_tip.{s}'] = chains[l][-1]


def _is_twist(sk, a, b, c):
    """b sits on the a -> c line close to a: a twist/roll helper between two joints."""
    import math
    A, B, C = (sk.head[x] for x in (a, b, c))
    ab = [B[i] - A[i] for i in range(3)]; ac = [C[i] - A[i] for i in range(3)]
    lab, lac = math.sqrt(sum(x * x for x in ab)), math.sqrt(sum(x * x for x in ac))
    if lab < 1e-6 or lac < 1e-6:
        return True
    cos = sum(ab[i] * ac[i] for i in range(3)) / (lab * lac)
    return cos > 0.98 and lab < 0.4 * lac


def _walk_to_hand(sk, lower):
    """Below the forearm: skip single-child (twist) bones until the hand (where the fingers branch, or a leaf)."""
    n = sk.main_child(lower)
    for _ in range(3):
        if n is None:
            return None
        kids = [c for c in sk.children[n] if not SECONDARY.search(c)]
        if len(kids) != 1:
            return n
        nxt = kids[0]
        if len([c for c in sk.children[nxt] if not SECONDARY.search(c)]) == 0 and len(sk.descendants(n)) == 1:
            return n                                      # n -> single end bone: n is the hand
        n = nxt
    return n


def map_geometry(sk, out):
    """Fill roles the names did not give from hierarchy + positions (faces -Y, +Z up, left = +X)."""
    if not sk.order:
        return out
    zs = [h[2] for h in sk.head.values()]
    z0, z1 = min(zs), max(zs)
    H = max(z1 - z0, 1e-6)
    used = set(out.values())
    body = [n for n in sk.order if not SECONDARY.search(n)]
    # feet: lowest mirrored pair of bones; hands: outermost mirrored pair (T- or A-pose). Requiring a mirror
    # partner skips one-sided props (a robot arm on a backpack, a tail).
    def mirror_pair(cands, key):
        best = None
        for n in sorted(cands, key=key):
            h = sk.head[n]
            if h[0] <= 0.02 * H:
                continue
            tol = 0.03 * H
            m = [o for o in cands if abs(sk.head[o][0] + h[0]) < tol and abs(sk.head[o][1] - h[1]) < tol
                 and abs(sk.head[o][2] - h[2]) < tol]
            if m:
                best = (n, min(m, key=lambda o: sum((sk.head[o][i] - (-h[0], h[1], h[2])[i]) ** 2 for i in range(3))))
                break
        return best or (None, None)
    low = [n for n in body if sk.head[n][2] < z0 + 0.25 * H]
    fl, fr = mirror_pair(low, key=lambda n: (sk.head[n][2], sk.order.index(n)))
    high = [n for n in body if abs(sk.head[n][0]) > 0.15 * H and sk.head[n][2] > z0 + 0.35 * H]
    hl, hr = mirror_pair(high, key=lambda n: (-abs(sk.head[n][0]), sk.order.index(n)))
    if 'hips' not in out and fl and fr:
        out['hips'] = sk.lca(fl, fr)
    top = max(body, key=lambda n: sk.head[n][2])
    branch = sk.lca(hl, hr) if hl and hr else None
    if out.get('hips') and branch and sk.is_ancestor(out['hips'], branch):
        if 'neck' not in out or 'head' not in out:
            up = sk.path(branch, top) or []
            up = [n for n in up if n not in used]
            if 'neck' not in out and len(up) >= 2:
                out['neck'] = up[0]
            if 'head' not in out and up:
                out['head'] = up[1] if len(up) >= 2 and out.get('neck') == up[0] else up[0]
        if 'spine' not in out or 'chest' not in out:
            chain = (sk.path(out['hips'], branch) or [])
            out_chain = [n for n in chain if n not in out.values()]
            if 'spine' not in out and out_chain:
                out['spine'] = out_chain.pop(0)
            if 'chest' not in out and out_chain:
                if len(out_chain) >= 2 and 'upper_chest' not in out:
                    out['upper_chest'] = out_chain[-1]; out['chest'] = out_chain[-2]
                else:
                    out['chest'] = out_chain[-1]
    for s, sign, tip in (('L', 1, hl), ('R', -1, hr)):
        if branch and tip and not out.get(f'hand.{s}'):
            p = sk.path(branch, tip) or []
            hand = next((n for n in p if len([c for c in sk.children[n] if not SECONDARY.search(c)]) >= 3), None)
            if hand:
                p = p[:p.index(hand) + 1]
                if len(p) >= 3 and _is_twist(sk, p[-3], p[-2], p[-1]):     # forearm twist bone in the chain
                    p = p[:-2] + p[-1:]
                i = len(p) - 1
                out[f'hand.{s}'] = hand
                if i >= 1: out.setdefault(f'lower_arm.{s}', p[i - 1])
                if i >= 2: out.setdefault(f'upper_arm.{s}', p[i - 2])
                if i >= 3: out.setdefault(f'shoulder.{s}', p[i - 3])
        hand = out.get(f'hand.{s}')
        if hand and not any(out.get(f'{f}.{s}') for f in FINGERS):
            _geo_fingers(sk, out, s, hand)
        if out.get('hips') and (fl if s == 'L' else fr) and not out.get(f'upper_leg.{s}'):
            p = sk.path(out['hips'], fl if s == 'L' else fr) or []
            p = [n for n in p if not re.search(r'(?i)twist|roll', n)]
            if len(p) >= 3:
                foot_i = next((i for i, n in enumerate(p) if sk.head[n][2] < z0 + 0.12 * H), len(p) - 1)
                foot_i = max(foot_i, 2)
                out[f'upper_leg.{s}'] = p[foot_i - 2]
                out.setdefault(f'lower_leg.{s}', p[foot_i - 1])
                out.setdefault(f'foot.{s}', p[foot_i])
                if foot_i + 1 < len(p):
                    out.setdefault(f'toes.{s}', p[foot_i + 1])
    return out


def _sides_consistent(sk, out):
    """Name-based L/R must agree with geometry (left = +X) on the arms or legs; returns 'ok', 'mirrored' or '?'."""
    votes = 0
    for r in ('upper_arm', 'hand', 'upper_leg', 'foot'):
        l, rr = out.get(f'{r}.L'), out.get(f'{r}.R')
        if l and rr:
            votes += 1 if sk.head[l][0] > sk.head[rr][0] else -1
    return 'ok' if votes > 0 else ('mirrored' if votes < 0 else '?')


def map_bones(bones, overrides=None, humanoid=None, geometry=True):
    """bones: [(name, parent, head xyz, deform)] -> {role: bone name} for every role that could be found."""
    sk = bones if isinstance(bones, Skeleton) else Skeleton(bones)
    out = {}
    names = map_names(sk)
    for src in (names, humanoid or {}, overrides or {}):          # later sources win
        out.update({r: b for r, b in src.items() if b in sk.parent})
    _assign_torso(sk, out)
    _fill_hierarchy(sk, out)
    if geometry:
        map_geometry(sk, out)
        _fill_hierarchy(sk, out)
    for r in ('upper_chest',):           # an upper chest that is not above the chest is a misread
        if out.get(r) and out.get('chest') and not sk.is_ancestor(out['chest'], out[r]):
            out.pop(r)
    return {r: out[r] for r in ROLES if out.get(r)}


# ------------------------------------------------------------------------------------------- VRM tables
_VRM_CORE = {'hips': 'hips', 'spine': 'spine', 'chest': 'chest', 'upperChest': 'upper_chest', 'neck': 'neck',
             'head': 'head'}
_VRM_LIMB = {'Eye': 'eye', 'Shoulder': 'shoulder', 'UpperArm': 'upper_arm', 'LowerArm': 'lower_arm', 'Hand': 'hand',
             'UpperLeg': 'upper_leg', 'LowerLeg': 'lower_leg', 'Foot': 'foot', 'Toes': 'toes'}
_VRM_SEG = ['Metacarpal', 'Proximal', 'Intermediate', 'Distal']


def vrm_humanoid(gltf):
    """Role -> node name from a VRM 0.x ('VRM') or 1.0 ('VRMC_vrm') glTF JSON; {} when absent."""
    ext = gltf.get('extensions', {})
    nodes = gltf.get('nodes', [])
    table = {}
    if 'VRMC_vrm' in ext:
        for k, v in ext['VRMC_vrm'].get('humanoid', {}).get('humanBones', {}).items():
            if isinstance(v, dict) and 'node' in v:
                table[k] = v['node']
    elif 'VRM' in ext:
        for hb in ext['VRM'].get('humanoid', {}).get('humanBones', []):
            if 'bone' in hb and 'node' in hb and hb['node'] >= 0:
                table[hb['bone']] = hb['node']
    name = lambda i: nodes[i].get('name', f'node_{i}') if 0 <= i < len(nodes) else None
    out = {}
    for k, i in table.items():
        if k in _VRM_CORE:
            out[_VRM_CORE[k]] = name(i)
            continue
        m = re.match(r'(left|right)(\w+)', k)
        if not m:
            continue
        s = 'L' if m.group(1) == 'left' else 'R'
        part = m.group(2)
        if part in _VRM_LIMB:
            out[f'{_VRM_LIMB[part]}.{s}'] = name(i)
    for s, side in (('L', 'left'), ('R', 'right')):
        for f in FINGERS:
            segs = [table.get(f'{side}{f.capitalize()}{seg}') for seg in _VRM_SEG]
            segs = [x for x in segs if x is not None]
            if segs:
                out[f'{f}.{s}'] = name(segs[0])
                out[f'{f}_tip.{s}'] = name(segs[-1])
    return {r: n for r, n in out.items() if n}


# ------------------------------------------------------------------------------------------- RigMap
class RigMap(dict):
    """role -> bone name, plus hierarchy queries. Missing optional roles fall back (upper_chest -> chest -> spine)."""

    def __init__(self, mapping, skeleton=None):
        super().__init__(mapping)
        self.sk = skeleton

    def opt(self, role):
        r = role
        while r is not None:
            if r in self:
                return self[r]
            r = FALLBACK.get(r)
        return None

    def bone(self, role):
        b = self.opt(role)
        if b is None:
            raise KeyError(f"rig has no '{role}' bone: map it in character.json import.bones, e.g. "
                           f"\"import\": {{\"bones\": {{\"{role}\": \"<bone name>\"}}}} / "
                           f"뼈대에서 '{role}' 역할의 뼈를 찾지 못했습니다 (import.bones 에 지정하세요)")
        return b

    def resolve(self, name):
        """A role name -> its bone; anything else is returned unchanged (already a bone name)."""
        return self.bone(name) if name in ROLES or name in FALLBACK else name

    def limb(self, side, kind='arm'):
        """Bones that move with an arm (upper arm and below) or a leg (upper leg and below), without the
        secondary chains (skirt / sleeve physics bones) parented under them."""
        root = self.opt(f'{"upper_arm" if kind == "arm" else "upper_leg"}.{side}')
        if root is None or self.sk is None:
            return set()
        return {root} | set(self.sk.descendants(root, skip=lambda n: bool(SECONDARY.search(n))))

    @property
    def is_vroid(self):
        return self.get('hips', '').startswith('J_Bip_')

    def to_json(self):
        return json.dumps(dict(self), ensure_ascii=False, sort_keys=True)


# ------------------------------------------------------------------------------------------- Blender glue
def skeleton_of(arm):
    mw = arm.matrix_world
    return Skeleton([(b.name, b.parent.name if b.parent else None, tuple(mw @ b.head_local), b.use_deform)
                     for b in arm.data.bones])


def from_armature(arm, overrides=None, humanoid=None):
    sk = skeleton_of(arm)
    return RigMap(map_bones(sk, overrides, humanoid), sk)


def get(arm, cfg=None):
    """The armature's cached role map (written by the toon stage), else a fresh mapping. cfg: the full
    character config (its import.bones overrides win)."""
    sk = skeleton_of(arm)
    over = ((cfg or {}).get('import') or {}).get('bones') or {}
    if 'rig_map' in arm.keys():
        m = {r: b for r, b in json.loads(arm['rig_map']).items() if b in sk.parent}
        m.update({r: b for r, b in over.items() if b in sk.parent})
        return RigMap(m, sk)
    return RigMap(map_bones(sk, over), sk)


def store(arm, rig):
    arm['rig_map'] = rig.to_json()


def describe(rig):
    core = ['hips', 'spine', 'chest', 'upper_chest', 'neck', 'head'] + \
           [f'{r}.{s}' for r in ('upper_arm', 'lower_arm', 'hand', 'upper_leg', 'lower_leg', 'foot') for s in SIDES]
    missing = [r for r in core if r not in rig]
    return ', '.join(f'{r}={rig[r]}' for r in core if r in rig) + (f' | missing: {missing}' if missing else '')
