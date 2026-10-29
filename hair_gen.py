# Stage "hair" (between style and build): game-style anime hair built from swept lens-profile clumps
# with a procedurally painted strand atlas, skinned to the head bone and the nearest VRoid hair chain.
#
#   hair.mode = replace       hide the VRoid hair mesh, generate clumps + scalp cap
#             = augment       keep the VRoid hair, add clumps on top (and repaint it, see repaint_base)
#             = texture_only  only repaint the VRoid hair textures with the strand painter
#
# Clumps grow from roots on the measured scalp: a short integrator walks each strand along its initial
# scalp tangent, bends it under gravity and keeps it outside a radial head shell (ray-cast from the
# Face/head meshes) and a polar body envelope, then the path is smoothed, waved and swept with a lens
# (crescent) cross-section. UVs: u across the clump into an atlas slot, v along it; v is "ring locked"
# so every clump crosses the painted angel-ring band at the same world height.
#
# Run: blender -b --factory-startup --python hair_gen.py -- <character_ref.blend> <out_dir>
#   -> <out_dir>/character_hair.blend, <out_dir>/hair_atlas.png, <out_dir>/renders/hair_*.png
import bpy, math, os, re, sys, time
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import char_config, shoot, save_sheet, set_render_engine, spline
import hair_tex as ht

T0 = time.perf_counter()
argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT = argv[0], argv[1]
R_DIR = os.path.join(OUT, 'renders'); os.makedirs(R_DIR, exist_ok=True)
ALL = char_config()
CFG = ALL.get('hair', {})
TOON = ALL.get('toon', {})
MODE = CFG.get('mode', 'replace')
assert MODE in ('replace', 'augment', 'texture_only'), MODE
SEED = int(CFG.get('seed', 1))
rng = np.random.default_rng(SEED)


def log(msg):
    print(f'[hair {time.perf_counter() - T0:5.1f}s] {msg}')


bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
HEAD = CFG.get('head_bone', 'J_Bip_C_Head')
face = scene.objects.get(CFG.get('face_mesh', 'Face'))
body = scene.objects.get(CFG.get('body_mesh', 'Body'))
vroid_hair = [scene.objects[n] for n in CFG.get('vroid_hair', []) if n in scene.objects] or \
    [o for o in scene.objects if o.type == 'MESH' and o not in (face, body) and o.data.materials
     and all(m is None or 'HAIR' in m.name or 'Outline' in m.name for m in o.data.materials)]
log(f'mode={MODE} vroid hair={[o.name for o in vroid_hair]}')


def mesh_world(ob):
    c = np.empty(len(ob.data.vertices) * 3); ob.data.vertices.foreach_get('co', c)
    mw = np.array(ob.matrix_world)
    return c.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]


def group_weight(ob, pattern):
    """Summed weight of vertex groups whose name matches the regex."""
    idx = {g.index for g in ob.vertex_groups if re.search(pattern, g.name)}
    w = np.zeros(len(ob.data.vertices))
    for v in ob.data.vertices:
        for g in v.groups:
            if g.group in idx:
                w[v.index] += g.weight
    return w


def smooth(e0, e1, x):
    t = np.clip((np.asarray(x, float) - e0) / (e1 - e0 + 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


def unit(v):
    v = np.asarray(v, float)
    return v / max(np.linalg.norm(v), 1e-9)


# ============================================================ 1. measure the head
head_pos = np.array(arm.matrix_world @ arm.data.bones[HEAD].head_local)
hp_parts, head_polys, body_env_pts = [], [], None
off = 0
for ob in (face, body):
    if ob is None:
        continue
    co = mesh_world(ob)
    if ob is face:
        keep = np.ones(len(co), bool)
    else:
        keep = group_weight(ob, f'^{HEAD}$|J_Adj|Face') > 0.5
        nonhead = ~keep
        armw = group_weight(ob, r'UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little')
        mats = [m.name if m else '' for m in ob.data.materials]
        vhair = np.zeros(len(co), bool)
        for p in ob.data.polygons:
            if 'HAIR' in mats[p.material_index]:
                vhair[list(p.vertices)] = True
        body_env_pts = co[nonhead & (armw < 0.3) & ~vhair]
    hp_parts.append(co[keep])
    for p in ob.data.polygons:
        vs = list(p.vertices)
        if keep[vs].all():
            head_polys.append([off + i for i in vs])
    head_verts = co if off == 0 else np.vstack([head_verts, co])
    off += len(co)
if MODE == 'augment':   # new clumps must sit on top of the existing hair volume
    for ob in vroid_hair:
        co = mesh_world(ob)
        head_polys += [[off + i for i in p.vertices] for p in ob.data.polygons]
        head_verts = np.vstack([head_verts, co]); off += len(co)
HP = np.vstack(hp_parts)
z_top = HP[:, 2].max()
z_chin = (mesh_world(face)[:, 2].min() if face else head_pos[2] - 0.03)
HH = z_top - z_chin                              # head height: the unit for lengths/widths in the config
cz = z_chin + 0.56 * HH
band = HP[np.abs(HP[:, 2] - cz) < 0.03]
C = np.array([head_pos[0], 0.5 * (band[:, 1].min() + band[:, 1].max()), cz])
log(f'head: top={z_top:.3f} chin={z_chin:.3f} height={HH:.3f} center={C.round(3)}')

bvh = BVHTree.FromPolygons([tuple(v) for v in head_verts], head_polys)
AZ = np.linspace(-180, 180, 121)     # az 0 = front (-Y), +90 = character's left (+X)
EL = np.linspace(-90, 90, 61)


def sph(az, el):
    a, e = np.radians(az), np.radians(el)
    return np.stack([np.cos(e) * np.sin(a), -np.cos(e) * np.cos(a), np.sin(e)], -1)


SH = np.full((len(EL), len(AZ)), np.nan)
for i, el in enumerate(EL):
    for j, az in enumerate(AZ):
        d = sph(az, el)
        hit = bvh.ray_cast(Vector(C + d * 0.6), Vector(-d), 0.6)
        if hit[0] is not None:
            SH[i, j] = np.linalg.norm(np.array(hit[0]) - C)
# fill gaps (ears/neck holes) from neighbours, then dilate + blur: a smooth, slightly inflated skull shell
fallback = np.nanpercentile(SH[EL > 20], 50)
for _ in range(6):
    m = np.isnan(SH)
    if not m.any():
        break
    nb = np.stack([np.roll(SH, 1, 1), np.roll(SH, -1, 1), np.roll(SH, 1, 0), np.roll(SH, -1, 0)])
    cnt = (~np.isnan(nb)).sum(0)
    fill = np.where(cnt > 0, np.nan_to_num(nb).sum(0) / np.maximum(cnt, 1), np.nan)
    SH[m] = fill[m]
SH = np.where(np.isnan(SH), np.where(EL[:, None] > -20, fallback, 0.0), SH)
SH[EL < -55] = 0.0                       # below the jaw: the body envelope takes over
for _ in range(2):
    SH = np.maximum.reduce([SH, np.roll(SH, 1, 1), np.roll(SH, -1, 1), np.roll(SH, 1, 0), np.roll(SH, -1, 0)])
for _ in range(3):
    SH = (2 * SH + np.roll(SH, 1, 1) + np.roll(SH, -1, 1)) / 4
    SH[1:-1] = (2 * SH[1:-1] + SH[:-2] + SH[2:]) / 4


def shell_r(d):
    """Head shell radius in direction(s) d (unit vectors), bilinear on the (el, az) grid."""
    d = np.atleast_2d(d)
    az = np.degrees(np.arctan2(d[:, 0], -d[:, 1]))
    el = np.degrees(np.arcsin(np.clip(d[:, 2], -1, 1)))
    fi = (el + 90) / 180 * (len(EL) - 1)
    fj = (az + 180) / 360 * (len(AZ) - 1)
    i0 = np.clip(fi.astype(int), 0, len(EL) - 2); j0 = np.clip(fj.astype(int), 0, len(AZ) - 2)
    a, b = fi - i0, fj - j0
    return ((SH[i0, j0] * (1 - b) + SH[i0, j0 + 1] * b) * (1 - a) + (SH[i0 + 1, j0] * (1 - b) + SH[i0 + 1, j0 + 1] * b) * a)


def scalp(az, el, off=0.0):
    d = sph(az, el)
    return C + d * (shell_r(d)[0] + off)


# body envelope: max radius around the vertical axis through the head centre, per 1cm z band / 5 deg
NAZ, ZB = 72, 0.01
z_lo = 0.0
nz = int((z_chin + 0.05 - z_lo) / ZB) + 1
ENV = np.zeros((nz, NAZ))
if body_env_pts is not None and len(body_env_pts):
    q = body_env_pts[body_env_pts[:, 2] < z_chin + 0.04]
    rr = np.hypot(q[:, 0] - C[0], q[:, 1] - C[1])
    th = np.arctan2(q[:, 0] - C[0], -(q[:, 1] - C[1]))
    zi = np.clip(((q[:, 2] - z_lo) / ZB).astype(int), 0, nz - 1)
    ai = ((th + np.pi) / (2 * np.pi) * NAZ).astype(int) % NAZ
    np.maximum.at(ENV, (zi, ai), rr)
    for _ in range(2):
        ENV = np.maximum.reduce([ENV, np.roll(ENV, 1, 1), np.roll(ENV, -1, 1)])
        ENV[1:-1] = np.maximum.reduce([ENV[1:-1], ENV[:-2], ENV[2:]])
z_sh = float(arm.matrix_world.translation[2] + arm.data.bones['J_Bip_L_UpperArm'].head_local[2]) \
    if 'J_Bip_L_UpperArm' in arm.data.bones else z_chin - 0.08


def collide(p, off_head, off_body):
    d = p - C
    r = np.linalg.norm(d)
    u = d / max(r, 1e-9)
    rs = shell_r(u)[0]
    if rs > 0 and r < rs + off_head:
        p = C + u * (rs + off_head)
    if p[2] < z_chin + 0.04:
        q = p[:2] - C[:2]
        rr = np.hypot(*q)
        th = math.atan2(q[0], -q[1])
        e = ENV[int(np.clip((p[2] - z_lo) / ZB, 0, nz - 1)), int((th + math.pi) / (2 * math.pi) * NAZ) % NAZ]
        if e > 0 and rr < e + off_body:
            p = p.copy()
            p[:2] = C[:2] + q / max(rr, 1e-9) * (e + off_body)
    return p


# ============================================================ 2. clump paths
DEF_GROUP = {
    'count': 10, 'width': 0.14, 'thickness': 0.16, 'bend': 0.45, 'taper': 0.25, 'root_width': 0.55,
    'spread': 0.25,          # width growth towards the tip (fraction)
    'offset': 0.035, 'offset_jitter': 0.003, 'stack': 0.022, 'layers': 1, 'layer_offset': 0.03,
    'gravity': 0.10, 'stiff_len': 0.15,  # stiff_len in head units: how long the root keeps its direction
    'drape': [0.0, 0.0], 'fan': 0.0,     # below the chin: drift (back(+)/front(-), outward)
    'wave': 0.0, 'wave_len': 0.9, 'curl': 0.0, 'sway': 0.015,
    'tip': None, 'tip_jitter': 0.03, 'tip_width': 0.0, 'length': None, 'az_jitter': 2.0,
}
GROUPS = {
    'bangs': dict(count=15, spread_az=52, root_az_scale=0.4, root_el=66, aim_el=10, tip=0.50, side_drop=0.10,
                  width=0.12, thickness=0.14, taper=0.3, spread=0.1, offset=0.025, gravity=0.07, stiff_len=0.25),
    'sidelocks': dict(count=2, az=76, az_step=10, root_el=44, aim_el=-20, tip=-0.9, width=0.14, taper=0.3,
                      offset=0.03, drape=[-0.25, 0.0], gravity=0.12),
    'back': dict(count=26, az_min=30, aim_az_min=100, root_el=85, root_width=0.4, aim_el=-30, tip=-2.2, tip_jitter=0.02, width=0.17, taper=0.1,
                 layers=2, offset=0.035, layer_offset=0.025, drape=[0.30, 0.0], fan=0.12, gravity=0.12,
                 stiff_len=0.1, spread=0.6),
    'ahoge': dict(count=1, length=0.3, width=0.035, az=25, taper=0.6, thickness=0.25),
}

ATLAS = ht.Atlas(int(CFG.get('atlas', {}).get('size', 2048)), int(CFG.get('atlas', {}).get('slots', 8)))
T_RING = ht.DEFAULT_OPTS['t_ring'] if 't_ring' not in CFG.get('texture', {}) else CFG['texture']['t_ring']
RING_B = 0.04            # world half-height (m) of the ring-locked UV band ...
RING_TB = 0.07           # ... and its half-height in strip t (so the ring has the same size on every clump)
Z_RING = z_top - float(CFG.get('ring_depth', 0.2)) * HH


def grow(root, d0, g, tip_z, max_len, drape, fan_dir):
    ds = 0.004
    p, d = root.copy(), unit(d0)
    pts, s = [p], 0.0
    off0, off1 = -0.002, g['_off']
    down = np.array([0, 0, -1.0])
    while s < max_len:
        k = g['gravity'] * smooth(0, g['stiff_len'] * HH, s)
        pull = down.copy()
        if p[2] < z_chin + 0.02 and p[2] > z_sh - 0.12:      # around the shoulders: slide back/front + outward
            pull += np.array([0, drape[0], 0]) + fan_dir * (g['fan'] + drape[1])
        elif p[2] <= z_sh - 0.12:
            pull += fan_dir * g['fan'] * 0.3
        d = unit(d + unit(pull) * k)
        q = p + d * ds
        q = collide(q, off0 + (off1 - off0) * smooth(0, 0.07, s), 0.012 + 0.6 * (g['_off'] - g['offset'] * HH))
        d = unit(q - p) if np.linalg.norm(q - p) > 1e-6 else d
        s += np.linalg.norm(q - p)
        p = q
        pts.append(p)
        if tip_z is not None and p[2] <= tip_z and s > 0.03:
            break
    return np.array(pts)


def resample(P, n):
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, s[-1], n)
    return np.stack([np.interp(t, s, P[:, i]) for i in range(3)], 1), t


def frames(P, ref_fixed=None):
    T = np.gradient(P, axis=0)
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    N = np.zeros_like(P)
    prev = None
    for i, p in enumerate(P):
        r = ref_fixed if ref_fixed is not None else p - np.array([C[0], C[1], min(p[2], C[2])])
        r = r - np.dot(r, T[i]) * T[i]
        if np.linalg.norm(r) < 1e-4 * max(np.linalg.norm(p - C), 1):
            r = prev if prev is not None else np.cross(T[i], [1, 0, 0])
        r = unit(r)
        if prev is not None and np.dot(r, prev) < 0:
            r = -r
        N[i] = prev = r
    for _ in range(3):                    # damp frame twisting
        N[1:-1] = N[1:-1] + 0.5 * (N[:-2] + N[2:])
        N -= (N * T).sum(1, keepdims=True) * T
        N /= np.linalg.norm(N, axis=1, keepdims=True)
    return T, N, np.cross(T, N)


def ring_t(s, L, s_r):
    """Arc length -> strip t, locking a fixed world band around the angel-ring height to the painted ring."""
    if s_r is None:
        return T_RING + RING_TB + (1 - T_RING - RING_TB) * s / L
    ks, kt = [], []
    lo, hi = s_r - RING_B, s_r + RING_B
    ks.append(0.0); kt.append(0.0 if lo > 0.005 else T_RING - s_r / RING_B * RING_TB)
    if lo > 0.005:
        ks.append(lo); kt.append(T_RING - RING_TB)
    if hi < L - 0.005:
        ks.append(hi); kt.append(T_RING + RING_TB)
        ks.append(L); kt.append(1.0)
    else:
        ks.append(L); kt.append(T_RING + (L - s_r) / RING_B * RING_TB)
    return np.interp(s, ks, kt)


M_PROF = 8
CLUMPS = []   # dicts: P (n,3), s, width, thick, bend, slot, group


def add_clump(P, g, width, ref_fixed=None, wave_phase=0.0, sway_dir=None):
    n = int(np.clip(np.linalg.norm(np.diff(P, axis=0), axis=1).sum() / 0.012, 10, 60))
    P, s = resample(P, n)
    # smooth collision jitter, keep the root, re-collide lightly
    for _ in range(4):
        P[1:-1] = 0.25 * P[:-2] + 0.5 * P[1:-1] + 0.25 * P[2:]
    L = s[-1]
    T, N, B = frames(P, ref_fixed)
    f = s / L
    # wave (sideways) + gentle sway noise + tip curl (towards the body)
    if g['wave'] or g['sway']:
        amp = g['wave'] * HH * smooth(0.05, 0.3, f)
        P = P + B * (amp * np.sin(2 * np.pi * s / (g['wave_len'] * HH) + wave_phase))[:, None]
        sw = g['sway'] * HH * smooth(0.1, 1.0, f) ** 1.5
        P = P + (sway_dir if sway_dir is not None else B) * sw[:, None]
    if g['curl']:
        P = P - N * (g['curl'] * HH * smooth(0.7, 1.0, f) ** 2)[:, None]
    T, N, B = frames(P, ref_fixed)
    w = width * (g['root_width'] + (1 - g['root_width']) * smooth(0, 0.15, f)) * (1 + g['spread'] * f)
    th = w * g['thickness']
    # tip: taper the width towards tip_width (0 = pointed, ~0.5 = blunt hime cut); the thickness always
    # closes to 0 over the last few rings so a blunt end reads as a clean chisel cut, not an open tube
    tw = g['tip_width']
    w = w * (tw + (1 - tw) * np.clip(1 - smooth(1 - g['taper'], 1.0, f), 0, 1) ** 0.7) + 0.0004
    th = th * np.clip(1 - smooth(1 - max(0.04, g['taper'] * (1 - tw)), 1.0, f), 0, 1) ** 0.5 + 0.0002
    z = P[:, 2]
    cross = np.nonzero((z[:-1] >= Z_RING) & (z[1:] < Z_RING))[0]
    s_r = None
    if len(cross):
        i = cross[0]
        s_r = s[i] + (s[i + 1] - s[i]) * (z[i] - Z_RING) / max(z[i] - z[i + 1], 1e-9)
    CLUMPS.append(dict(P=P, T=T, N=N, B=B, s=s, L=L, w=w, th=th, bend=g['bend'],
                       t=ring_t(s, L, s_r), slot=int(rng.integers(ATLAS.slots)), group=g['_name']))


# neighbouring clumps overlap ~1.5x: give them distinct heights above the scalp (0, 2, 1, 0, 2, 1 ...)
# so they stack cleanly instead of interpenetrating (z-fighting reads as torn shading)
STACK = (0.0, 1.0, 0.5)


def tangent_toward(root, target):
    n = unit(root - C)
    v = target - root
    v = v - np.dot(v, n) * n
    return unit(v)


def tip_height(g, extra=0.0):
    return z_chin + (g['tip'] + extra + rng.normal(0, g['tip_jitter'])) * HH if g['tip'] is not None else None


def build_group(name):
    if name not in CFG and not CFG.get('use_defaults', True):
        return
    if CFG.get(name) is False:
        return
    g = dict(DEF_GROUP); g.update(GROUPS.get(name, {})); g.update(CFG.get(name, {})); g['_name'] = name
    max_len = (g['length'] or 8.0) * HH
    width = g['width'] * HH
    if name == 'bangs':
        for i in range(g['count']):
            a = -g['spread_az'] + 2 * g['spread_az'] * i / max(g['count'] - 1, 1) + rng.normal(0, g['az_jitter'])
            g['_off'] = (g['offset'] + STACK[i % 3] * g['stack'] + rng.uniform(-1, 1) * g['offset_jitter']) * HH
            root = scalp(a * g['root_az_scale'], g['root_el'] + rng.normal(0, 2), -0.002)
            d0 = tangent_toward(root, scalp(a, g['aim_el'], 0.0))
            tz = tip_height(g, -g['side_drop'] * (a / g['spread_az']) ** 2)
            P = grow(root, d0, g, tz, max_len, (0, 0), np.zeros(3))
            add_clump(P, g, width * rng.uniform(0.85, 1.15), wave_phase=rng.uniform(0, 6.3))
    elif name == 'sidelocks':
        for sgn in (-1, 1):
            for i in range(g['count']):
                a = sgn * (g['az'] + i * g['az_step'] + rng.normal(0, g['az_jitter']))
                g['_off'] = (g['offset'] + i * g['stack'] + rng.uniform(-1, 1) * g['offset_jitter']) * HH
                root = scalp(a * 0.85, g['root_el'] + 8 * i + rng.normal(0, 2), -0.002)
                d0 = tangent_toward(root, scalp(a, g['aim_el'], 0.0))
                fan = unit([np.sin(np.radians(a)), 0, 0])
                P = grow(root, d0, g, tip_height(g, 0.12 * i), max_len, g['drape'], fan)
                add_clump(P, g, width * rng.uniform(0.85, 1.1), wave_phase=rng.uniform(0, 6.3))
    elif name == 'back':
        span = 180 - g['az_min']
        for layer in range(g['layers']):
            nl = g['count']
            for i in range(nl):
                # both sides, from az_min round the back; layers interleave
                k = (i + 0.5 * layer) / nl
                a = (g['az_min'] + 2 * span * k)
                a = (a + 180) % 360 - 180 + rng.normal(0, g['az_jitter'])
                g['_off'] = (g['offset'] + layer * g['layer_offset'] + STACK[i % 3] * g['stack'] * 0.5
                            + rng.uniform(-1, 1) * g['offset_jitter']) * HH
                el_r = g['root_el'] - 6 * layer + rng.normal(0, 3)
                root = scalp(a, el_r, -0.002)
                # front-most back clumps cover the top/sides but flow sideways, behind the sidelocks
                am = g['aim_az_min']
                aim = np.sign(a) * (am + (180 - am) * np.clip((abs(a) - g['az_min']) / span, 0, 1))
                d0 = tangent_toward(root, scalp(aim, g['aim_el'], 0.0))
                a = aim if abs(aim) > abs(a) else a
                fan = unit([np.sin(np.radians(a)), 0.0, 0]) if abs(np.sin(np.radians(a))) > 1e-3 else np.zeros(3)
                tz = tip_height(g, 0.25 * (1 - layer) * (layer < g['layers'] - 1))
                P = grow(root, d0, g, tz, max_len, (g['drape'][0], g['drape'][1]), fan * abs(np.sin(np.radians(a))))
                add_clump(P, g, width * rng.uniform(0.85, 1.15) * (0.85 if layer < g['layers'] - 1 else 1.0),
                          wave_phase=rng.uniform(0, 6.3))
    elif name == 'ahoge':
        for i in range(g['count']):
            a = g['az'] * (1 if i % 2 == 0 else -1) + rng.normal(0, 4)
            root = scalp(a + 180 * 0, 78, -0.003)
            up = unit(root - C)
            fwd = unit(scalp(a, 30) - root)
            L = g['length'] * HH * rng.uniform(0.85, 1.1)
            ctrl = [root, root + up * 0.30 * L + fwd * 0.05 * L, root + up * 0.55 * L + fwd * 0.40 * L,
                    root + up * 0.45 * L + fwd * 0.80 * L, root + up * 0.25 * L + fwd * 1.0 * L]
            P = spline(ctrl, 30)
            g2 = dict(g, sway=0, wave=0, root_width=0.7)
            add_clump(P, g2, width, ref_fixed=None)


# ============================================================ 3. mesh: clumps + scalp cap
def lens_mesh():
    V, F, UV, RING_ID = [], [], [], []
    vo = 0
    a = np.linspace(0, 2 * np.pi, M_PROF, endpoint=False)
    cu = np.cos(a)
    xs = (1 - cu) / 2                       # texture across: planar projection over the clump width
    for ci, c in enumerate(CLUMPS):
        n = len(c['P'])
        for i in range(n):
            v = np.sin(a) + c['bend'] * (1 - cu * cu)
            ring = c['P'][i] + np.outer(cu * c['w'][i], c['B'][i]) + np.outer(v * c['th'][i] * 0.5, c['N'][i])
            V.append(ring)
            u_, v_ = ATLAS.slot_uv(c['slot'], xs, np.full(M_PROF, np.clip(c['t'][i], 0, 1)))
            UV.append(np.stack([u_, v_], 1))
            RING_ID.append(np.full(M_PROF, i))
        for i in range(n - 1):
            for k in range(M_PROF):
                k2 = (k + 1) % M_PROF
                F.append((vo + i * M_PROF + k, vo + i * M_PROF + k2, vo + (i + 1) * M_PROF + k2, vo + (i + 1) * M_PROF + k))
        c['v0'], c['v1'] = vo, vo + n * M_PROF
        vo += n * M_PROF
    return np.vstack(V) if V else np.zeros((0, 3)), F, np.vstack(UV) if UV else np.zeros((0, 2))


def cap_mesh(v_start):
    cc = dict({'offset': 0.035, 'hairline': [[0, 40], [45, 36], [75, 12], [105, -20], [140, -32], [180, -36]],
               'segments': 72, 'rows': 16}, **CFG.get('cap', {}))
    hl = np.array(cc['hairline'], float)
    nseg, nrow = cc['segments'], cc['rows']
    V, UV, F = [], [], []
    for r in range(nrow):
        for j in range(nseg + 1):
            az = -180 + 360 * j / nseg
            el_min = np.interp(abs(az), hl[:, 0], hl[:, 1])
            f = r / (nrow - 1)
            el = 88 - (88 - el_min) * f
            off = cc['offset'] * HH * (0.3 + 0.7 * smooth(0.05, 0.35, f)) * (1 - 0.65 * smooth(0.6, 1.0, f)) - 0.001
            V.append(scalp(az, el, off))
            u_, v_ = ATLAS.cap_uv(j / nseg, f)
            UV.append((u_, v_))
    for r in range(nrow - 1):
        for j in range(nseg):
            a0, a1 = r * (nseg + 1) + j, r * (nseg + 1) + j + 1
            b0, b1 = a0 + nseg + 1, a1 + nseg + 1
            F.append(tuple(v_start + x for x in (a0, b0, b1, a1)))
    pole = len(V)
    V.append(scalp(0, 90, 0.3 * cc['offset'] * HH - 0.001)); UV.append(ATLAS.cap_uv(0.5, 0.0))
    for j in range(nseg):
        F.append((v_start + pole, v_start + j, v_start + j + 1))
    return np.array(V), F, np.array(UV, float)


# ============================================================ 4. painted atlas + toon material
TEX = CFG.get('texture', {})
PAL = ht.palette(CFG.get('palette'), (TOON.get('palette') or {}).get('HAIR'))
SHADE_TINT = tuple(CFG.get('shade_tint', TOON.get('shade_tint', (0.80, 0.74, 0.86))))


def np_image(name, arr, path=None):
    h, w = arr.shape[:2]
    im = bpy.data.images.get(name) or bpy.data.images.new(name, w, h, alpha=True)
    if tuple(im.size) != (w, h):
        im.scale(w, h)
    im.pixels.foreach_set(np.ascontiguousarray(arr, np.float32).ravel())
    if path:
        im.filepath_raw = path
        im.file_format = 'PNG'
        im.save()
    im.pack()
    return im


def toon_tex_mat(name, image, alpha=False):
    """Same shading graph as toonify_base.toonify(): Diffuse -> ShaderToRGB -> constant ramp ->
    mix(tex * shade_tint, tex) -> Emission."""
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    nt.nodes.clear()
    L = nt.links.new
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tex = nt.nodes.new('ShaderNodeTexImage'); tex.image = image
    nt.nodes.active = tex
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    cr.interpolation = 'CONSTANT'
    cr.elements[0].position, cr.elements[0].color = 0.0, (0, 0, 0, 1)
    cr.elements[1].position, cr.elements[1].color = 0.12, (1, 1, 1, 1)
    shade = nt.nodes.new('ShaderNodeMix'); shade.data_type = 'RGBA'; shade.blend_type = 'MULTIPLY'
    shade.inputs[0].default_value = 1.0
    shade.inputs[7].default_value = SHADE_TINT + (1,)
    fin = nt.nodes.new('ShaderNodeMix'); fin.data_type = 'RGBA'
    emi = nt.nodes.new('ShaderNodeEmission')
    L(dif.outputs[0], s2r.inputs[0]); L(s2r.outputs['Color'], ramp.inputs['Fac'])
    L(tex.outputs['Color'], shade.inputs[6])
    L(ramp.outputs['Color'], fin.inputs[0])
    L(shade.outputs[2], fin.inputs[6]); L(tex.outputs['Color'], fin.inputs[7])
    L(fin.outputs[2], emi.inputs['Color'])
    shader = emi.outputs[0]
    if alpha:
        tr = nt.nodes.new('ShaderNodeBsdfTransparent')
        mix = nt.nodes.new('ShaderNodeMixShader')
        L(tex.outputs['Alpha'], mix.inputs[0]); L(tr.outputs[0], mix.inputs[1]); L(shader, mix.inputs[2])
        shader = mix.outputs[0]
    L(shader, out.inputs['Surface'])
    m.diffuse_color = tuple(PAL['base']) + (1.0,)
    m['toon_opaque'] = True
    m['hair_gen'] = True        # polish.py leaves these alone (the strands/ring are already painted)
    return m


def outline_material():
    ol = bpy.data.materials.get('Outline')
    if ol is None:
        ol = bpy.data.materials.new('Outline')
        ol.node_tree.nodes.clear()
        o = ol.node_tree.nodes.new('ShaderNodeOutputMaterial')
        e = ol.node_tree.nodes.new('ShaderNodeEmission')
        e.inputs['Color'].default_value = (0.045, 0.035, 0.05, 1)
        ol.node_tree.links.new(e.outputs[0], o.inputs['Surface'])
        ol.use_backface_culling = True
    return ol


# ============================================================ 5. skinning: head + nearest hair chain
def hair_chains():
    bones = arm.data.bones
    hb = bones[HEAD]
    pat = re.compile(CFG.get('chain_pattern', r'J_Sec_Hair|HairJoint|[Hh]air'))
    mw = arm.matrix_world
    chains = []

    def walk(b):
        for c in b.children:
            if pat.search(c.name):
                ch = [c]
                while ch[-1].children:
                    ch.append(ch[-1].children[0])
                pts = [np.array(mw @ x.head_local) for x in ch]
                if len(pts) == 1:
                    pts.append(np.array(mw @ ch[0].tail_local))
                else:
                    pts.append(pts[-1] + (pts[-1] - pts[-2]))     # glTF tails are guesses: extrapolate
                chains.append(([x.name for x in ch], np.array(pts)))
            elif not c.name.startswith('J_Bip'):
                walk(c)
    walk(hb)
    return chains


def chain_point(pts, s):
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cs = np.concatenate([[0], np.cumsum(seg)])
    return np.stack([np.interp(s, cs, pts[:, i]) for i in range(3)], -1), cs


def clump_weights(c, chains, max_dist, blend=2):
    """Per-ring weights {bone: w[n]}: the root stays on the head, the rest follows the nearest hair
    chain(s), mapped by length fraction (clump tip <-> chain tip). Blending the two nearest chains by
    inverse distance keeps neighbouring clumps moving together instead of tearing apart."""
    n = len(c['s'])
    res = {HEAD: np.ones(n)}
    if not chains or c['group'] == 'ahoge':
        return res, None
    scored = []
    for names, pts in chains:
        _, cs = chain_point(pts, 0)
        Lc = cs[-1]
        d = []
        for f in (0.25, 0.5, 0.9):
            cp, _ = chain_point(pts, f * Lc)
            hp = np.array([np.interp(min(f * Lc, c['L']), c['s'], c['P'][:, i]) for i in range(3)])
            d.append(np.linalg.norm(cp - hp))
        scored.append((float(np.mean(d)), names, pts))
    scored.sort(key=lambda x: x[0])
    scored = [x for x in scored[:blend] if x[0] <= max_dist]
    if not scored:
        return res, None
    inv = np.array([1 / max(x[0], 1e-3) for x in scored])
    share = inv / inv.sum()
    wc = smooth(0.015, 0.09, c['s'])
    res[HEAD] = 1 - wc
    for sh, (_, names, pts) in zip(share, scored):
        _, cs = chain_point(pts, 0)
        mids = 0.5 * (cs[:-1] + cs[1:])
        cpar = c['s'] / c['L'] * cs[-1]
        for bi, bn in enumerate(names):
            onehot = np.zeros(len(names)); onehot[bi] = 1
            res[bn] = res.get(bn, 0) + np.interp(cpar, mids, onehot) * wc * sh
    return res, scored[0][1][0]


# ============================================================ 6. texture_only / repaint of VRoid hair
def raster_uv(me, poly_idx, S_w, S_h, world):
    """Rasterise polygons into texel buffers: owner polygon id and interpolated world position."""
    uvl = me.uv_layers.active.data
    own = np.full((S_h, S_w), -1, np.int64)
    pos = np.zeros((S_h, S_w, 3))
    for pi in poly_idx:
        p = me.polygons[pi]
        li = list(p.loop_indices)
        uv = np.array([uvl[l].uv[:] for l in li]) * [S_w, S_h] - 0.5
        wp = world[[me.loops[l].vertex_index for l in li]]
        for k in range(1, len(li) - 1):
            tri = uv[[0, k, k + 1]]
            tw = wp[[0, k, k + 1]]
            x0, y0 = np.floor(tri.min(0)).astype(int)
            x1, y1 = np.ceil(tri.max(0)).astype(int)
            x0, y0 = max(x0, 0), max(y0, 0)
            x1, y1 = min(x1, S_w - 1), min(y1, S_h - 1)
            if x1 < x0 or y1 < y0:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
            a, b, c_ = tri
            den = (b[1] - c_[1]) * (a[0] - c_[0]) + (c_[0] - b[0]) * (a[1] - c_[1])
            if abs(den) < 1e-12:
                continue
            l1 = ((b[1] - c_[1]) * (gx - c_[0]) + (c_[0] - b[0]) * (gy - c_[1])) / den
            l2 = ((c_[1] - a[1]) * (gx - c_[0]) + (a[0] - c_[0]) * (gy - c_[1])) / den
            l3 = 1 - l1 - l2
            ins = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
            own[gy[ins], gx[ins]] = pi
            pos[gy[ins], gx[ins]] = (l1[ins, None] * tw[0] + l2[ins, None] * tw[1] + l3[ins, None] * tw[2])
    return own, pos


def islands(me, poly_idx):
    """UV islands (union-find over loops sharing a vertex at the same UV)."""
    uvl = me.uv_layers.active.data
    parent = {p: p for p in poly_idx}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    key_owner = {}
    for pi in poly_idx:
        for l in me.polygons[pi].loop_indices:
            k = (me.loops[l].vertex_index, round(uvl[l].uv[0], 5), round(uvl[l].uv[1], 5))
            if k in key_owner:
                ra, rb = find(pi), find(key_owner[k])
                if ra != rb:
                    parent[ra] = rb
            else:
                key_owner[k] = pi
    return {p: find(p) for p in poly_idx}


def dilate(rgb, mask, n=8):
    rgb, mask = rgb.copy(), mask.copy()
    for _ in range(n):
        acc = np.zeros_like(rgb); cnt = np.zeros(mask.shape)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            m = np.roll(mask, (dy, dx), (0, 1))
            acc += np.roll(rgb, (dy, dx), (0, 1)) * m[..., None]; cnt += m
        new = (~mask) & (cnt > 0)
        rgb[new] = acc[new] / cnt[new, None]
        mask |= new
    return rgb


def repaint(ob, strips, cap_strip, scale=2):
    """Repaint every HAIR material of ob with the strand painter, following each UV island's own
    along-strand direction; scalp caps (HairBack) use a crown-radial mapping instead."""
    me = ob.data
    world = mesh_world(ob)
    done = 0
    for mi, mat in enumerate(list(me.materials)):
        if not mat or 'HAIR' not in mat.name or mat.get('hair_gen'):
            continue
        tex = next((n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
        if tex is None:
            continue
        src = tex.image
        W0, H0 = src.size
        W, H = W0 * scale, H0 * scale
        polys = [p.index for p in me.polygons if p.material_index == mi]
        if not polys:
            continue
        own, pos = raster_uv(me, polys, W, H, world)
        cover = own >= 0
        rgb = np.zeros((H, W, 3))
        is_cap = 'Back' in mat.name or CFG.get('texture_only_cap', False) and ob == body
        if is_cap:
            d = pos[cover] - C
            az = np.degrees(np.arctan2(d[:, 0], -d[:, 1]))
            el = np.degrees(np.arcsin(np.clip(d[:, 2] / np.maximum(np.linalg.norm(d, axis=1), 1e-9), -1, 1)))
            rgb[cover] = ht.sample(cap_strip, (az + 180) / 360, np.clip((90 - el) / 130, 0, 1))
        else:
            isl = islands(me, polys)
            roots = np.array(sorted(set(isl.values())))
            ridx = {r: i for i, r in enumerate(roots)}
            pid = np.where(cover, own, 0)
            lut = np.zeros(max(polys) + 1, np.int64)
            for p_, r_ in isl.items():
                lut[p_] = ridx[r_]
            iid = np.where(cover, lut[pid], -1)
            uvd = me.uv_layers.active.data
            uv_area = np.zeros(len(roots))
            for p_ in polys:
                q = np.array([uvd[l].uv[:] for l in me.polygons[p_].loop_indices]) * [W, H]
                uv_area[ridx[isl[p_]]] += 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], 1)) - np.dot(q[:, 1], np.roll(q[:, 0], 1)))
            ys, xs = np.nonzero(cover)
            per = []          # per island: texel selection, UV along-direction, along/across coords, ring t
            for k in range(len(roots)):
                sel = iid[ys, xs] == k
                if sel.sum() < 4:
                    continue
                py, px = ys[sel], xs[sel]
                P3 = pos[py, px]
                uvp = np.stack([px, py], 1).astype(float)
                # along-strand axis: 3D principal axis, oriented root (near the scalp) -> tip
                c3 = P3 - P3.mean(0)
                ax3 = np.linalg.svd(c3[:: max(1, len(c3) // 2000)], full_matrices=False)[2][0]
                sproj = c3 @ ax3
                ends = (P3[np.argmin(sproj)], P3[np.argmax(sproj)])
                if np.linalg.norm(ends[0] - C) > np.linalg.norm(ends[1] - C):
                    sproj = -sproj
                # UV direction that best predicts that coordinate
                A = np.c_[uvp - uvp.mean(0), np.ones(len(uvp))]
                gcoef = np.linalg.lstsq(A, sproj, rcond=None)[0][:2]
                gdir = gcoef / max(np.linalg.norm(gcoef), 1e-9)
                per.append(dict(k=k, py=py, px=px, gdir=gdir, Lw=np.ptp(sproj), z=P3[:, 2],
                                area=uv_area[k] if k < len(uv_area) else 0))
            # VRoid packs every hair card onto the same strip of texture (UV islands overlap): then paint
            # one shared strip across the whole texture along the dominant UV direction; otherwise
            # (game-style atlas, disjoint islands) every island gets its own strip variant.
            overlap = sum(x['area'] for x in per) > 1.6 * max(cover.sum(), 1)
            if overlap and per:
                g0 = per[0]['gdir']
                gsum = sum(x['gdir'] * np.sign(np.dot(x['gdir'], g0) or 1) * len(x['py']) for x in per)
                gdir = gsum / max(np.linalg.norm(gsum), 1e-9)
                if sum(np.dot(x['gdir'], gdir) * len(x['py']) for x in per) < 0:
                    gdir = -gdir
                uvp = np.stack([xs, ys], 1).astype(float)
                along = uvp @ gdir
                across = uvp @ np.array([-gdir[1], gdir[0]])
                tt = (along - along.min()) / max(np.ptp(along), 1e-6)
                xx = (across - across.min()) / max(np.ptp(across), 1e-6)
                near = np.abs(pos[ys, xs, 2] - Z_RING) < 0.004
                if near.sum() > 10:
                    tm = float(np.clip(np.median(tt[near]), 0.05, 0.9))
                    t_strip = np.interp(tt, [0, tm, 1], [0, T_RING, 1])
                else:
                    t_strip = T_RING + 0.1 + (0.9 - T_RING) * tt
                sw, sh = int(np.ptp(across)) + 1, int(np.ptp(along)) + 1
                so = dict(opts); n_str = max(7, sw // 40)
                so['strands'] = (n_str, int(n_str * 1.25))
                so['fine_lines'] = opts['fine_lines'] * n_str // 9
                so['light_lines'] = opts['light_lines'] * n_str // 9
                shared = ht.paint_strip(sw, sh, tex_rng, PAL, so)
                rgb[ys, xs] = ht.sample(shared, xx, t_strip)
            else:
                for x in per:
                    py, px, gdir = x['py'], x['px'], x['gdir']
                    uvp = np.stack([px, py], 1).astype(float)
                    along = (uvp - uvp.mean(0)) @ gdir
                    across = (uvp - uvp.mean(0)) @ np.array([-gdir[1], gdir[0]])
                    tt = (along - along.min()) / max(np.ptp(along), 1e-6)
                    xx = (across - across.min()) / max(np.ptp(across), 1e-6)
                    # ring-lock with world z: texels near Z_RING get the painted ring band
                    Lw, zz = x['Lw'], x['z']
                    near = np.abs(zz - Z_RING) < 0.004
                    s_r = None
                    if near.sum() > 3 and zz.max() > Z_RING + 0.01:
                        s_r = float(np.median(tt[near])) * Lw
                    t_strip = ring_t(tt * Lw, max(Lw, 1e-4), s_r)
                    rgb[py, px] = ht.sample(strips[x['k'] % len(strips)], xx, t_strip)
            log(f'  {len(per)} UV islands, {"overlapping -> one shared strip" if overlap else "disjoint -> per-island strips"}')
        rgb = dilate(rgb, cover, 10)
        # keep the source alpha (cutout tips), upsampled
        sp = np.empty(W0 * H0 * 4, np.float32); src.pixels.foreach_get(sp); sp = sp.reshape(H0, W0, 4)
        alpha = np.repeat(np.repeat(sp[..., 3], scale, 0), scale, 1)
        img = np_image(f'HairGen_{src.name}', np.concatenate([rgb, alpha[..., None]], 2),
                       os.path.join(OUT, f'hair_repaint_{re.sub(r"[^A-Za-z0-9_]", "_", src.name)}.png'))
        had_alpha = any(l.from_node == tex for l in mat.node_tree.links if l.from_socket.name == 'Alpha')
        new = toon_tex_mat(f'HairGen_{mat.name}', img, alpha=had_alpha)
        for attr in ('surface_render_method', 'blend_method'):
            if hasattr(mat, attr):
                try:
                    setattr(new, attr, getattr(mat, attr))
                except Exception:
                    pass
        me.materials[mi] = new
        done += 1
        log(f'repainted {ob.name}:{mat.name} ({W}x{H}, {"cap" if is_cap else "islands"})')
    return done


# ============================================================ 7. run
opts = dict(ht.DEFAULT_OPTS); opts.update(TEX)
tex_rng = np.random.default_rng(SEED + 1)
if MODE in ('replace', 'augment'):
    for name in ('bangs', 'sidelocks', 'back', 'ahoge'):
        n0 = len(CLUMPS)
        build_group(name)
        log(f'{name}: {len(CLUMPS) - n0} clumps')
    Vc, Fc, UVc = lens_mesh()
    parts_V, parts_F, parts_UV = [Vc], list(Fc), [UVc]
    if MODE == 'replace' and CFG.get('cap', {}) is not False:
        V2, F2, UV2 = cap_mesh(len(Vc))
        parts_V.append(V2); parts_F += F2; parts_UV.append(UV2)
        n_cap = len(V2)
    else:
        n_cap = 0
    V = np.vstack(parts_V); UV = np.vstack(parts_UV)
    me = bpy.data.meshes.new('HairGen')
    me.from_pydata([tuple(v) for v in V], [], parts_F)
    me.update()
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.empty(len(me.loops), np.int64); me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', UV[lv].astype(np.float32).ravel())
    me.polygons.foreach_set('use_smooth', np.ones(len(me.polygons), bool))
    me.update()
    ob = bpy.data.objects.new('HairGen', me)
    scene.collection.objects.link(ob)
    ob['hair_gen'] = True
    # ring layout for later stages (build_game moves whole cross-sections, never single vertices)
    ob['hair_ring'] = M_PROF
    ob['hair_clump_rings'] = [len(c['P']) for c in CLUMPS]
    atlas = ATLAS.paint(PAL, seed=SEED + 1, opts=opts)
    img = np_image('HairGen_atlas', atlas, os.path.join(OUT, 'hair_atlas.png'))
    mat = toon_tex_mat('HairGen', img)
    me.materials.append(mat)
    me.materials.append(outline_material())
    md = ob.modifiers.new('Outline', 'SOLIDIFY')
    md.thickness = float(CFG.get('outline', 0.0012)); md.offset = 1; md.use_flip_normals = True
    md.use_rim = False; md.material_offset = 1
    ob.visible_shadow = False
    # consistent outward normals (ring winding depends on the frame handedness)
    import bmesh
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    # skin
    chains = hair_chains()
    log(f'hair chains under {HEAD}: {len(chains)}')
    groups = {}
    used = {}
    max_dist = float(CFG.get('skin', {}).get('max_dist', 0.2))
    for c in CLUMPS:
        wts, root = clump_weights(c, chains, max_dist, int(CFG.get('skin', {}).get('blend_chains', 2)))
        used[root] = used.get(root, 0) + 1
        idx = np.arange(c['v0'], c['v1']).reshape(-1, M_PROF)
        for bn, w in wts.items():
            vg = groups.get(bn) or ob.vertex_groups.new(name=bn)
            groups[bn] = vg
            for i, wi in enumerate(w):
                if wi > 1e-3:
                    vg.add(idx[i].tolist(), float(wi), 'REPLACE')
    if n_cap:
        vg = groups.get(HEAD) or ob.vertex_groups.new(name=HEAD)
        vg.add(list(range(len(Vc), len(V))), 1.0, 'REPLACE')
    ob.parent = arm
    ob.matrix_parent_inverse = arm.matrix_world.inverted()
    am = ob.modifiers.new('Armature', 'ARMATURE'); am.object = arm
    ob.modifiers.move(ob.modifiers.find('Armature'), 0)
    log(f'HairGen: {len(V)} verts, {len(parts_F)} faces, {len(CLUMPS)} clumps; '
        f'chain use: {sum(v for k, v in used.items() if k)} chained / {used.get(None, 0)} head-only')
    if MODE == 'replace':
        for h in vroid_hair:
            h.hide_render = True
            h.hide_viewport = True
            h.hide_set(True)
        log(f'hid {[h.name for h in vroid_hair]}')

if MODE == 'texture_only' or (MODE == 'augment' and CFG.get('repaint_base', True)):
    strips = [ht.paint_strip(256, 1536, tex_rng, PAL, opts) for _ in range(ATLAS.slots)]
    co = dict(opts); co.update({'strands': (48, 64), 'fine_lines': 30, 'light_lines': 18, 'ring': False})
    cap_strip = ht.paint_strip(2048, 512, tex_rng, PAL, co, periodic=True)
    for h in vroid_hair + ([body] if body else []):
        repaint(h, strips, cap_strip)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_hair.blend'))
log('saved character_hair.blend')

# ============================================================ 8. check renders
if os.environ.get('HAIR_NO_RENDER') != '1':
    set_render_engine(scene)
    if scene.camera is None:
        cd = bpy.data.cameras.new('Cam'); cam = bpy.data.objects.new('Cam', cd)
        scene.collection.objects.link(cam); scene.camera = cam
    top = z_top + 0.05
    full_tgt, full_scale = (0, 0, top * 0.5), top * 1.06
    hc = (C[0], C[1], C[2] - 0.02)
    row1 = [shoot(os.path.join(R_DIR, f'hair_full_{az}.png'), full_tgt, az, 3, full_scale, 360, 640) for az in (0, 90, 180)]
    row2 = [shoot(os.path.join(R_DIR, f'hair_close_{az}.png'), hc, az, el, HH * 1.9, 480, 480)
            for az, el in ((0, 4), (-35, 8), (150, 25))]
    save_sheet([np.hstack(row1)], os.path.join(R_DIR, 'hair_turnaround.png'))
    save_sheet([np.hstack(row2)], os.path.join(R_DIR, 'hair_closeups.png'))
    log('renders -> ' + R_DIR)
log('done')
