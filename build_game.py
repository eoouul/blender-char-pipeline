# Game-ready build: bake an A-pose rest pose, cloth-simulate the reference outfit on it (coat body,
# bell sleeves, fallen hood), skin every garment to the armature, add rigid accessories on bones,
# then pose for the reference shot and render checks.
# Run: blender -b --factory-startup --python build_game.py -- <character_ref.blend> <out_dir> <reference image>
import bpy, math, os, re, sys, time
import numpy as np
from mathutils import Vector, Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import (toon, flat, make_obj, add_outline, spline, sweep, ellipsoid, merge, grid_faces,
                  world_verts, add_cloth, simulate_cloth, kd_weights, skin_to, parent_to_bone, char_config)
CFG = char_config().get('outfit', {})
COL = {'coat': ['#f7f7fb', '#c6c8dc'], 'lining': ['#5b5fcf', '#3c3a98'], 'lining_dark': ['#3f3f8e', '#2a2866'],
       'trim': ['#d6b97f', '#8a6c46'], 'gem': ['#3f86ff', '#1336b4'], 'black': ['#26262e', '#141419']}
COL.update(CFG.get('colors', {}))

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = argv[0], argv[1], argv[2]
R_DIR = os.path.join(OUT, 'renders')
os.makedirs(R_DIR, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
body, hair, face = scene.objects['Body'], scene.objects['Hair001'], scene.objects['Face']
OUTLINE = bpy.data.materials['Outline']
ARM_RE = r'UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little'


def log(msg):
    print(f'[game {time.time() - T0:5.1f}s] {msg}')


def bh(name):
    return np.array(arm.matrix_world @ arm.pose.bones[name].head)


def rot_world(bone_name, axis, deg):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[bone_name]
    Mw = arm.matrix_world
    h = Mw @ pb.head
    R = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


def aim(bone_name, child_name, direction):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[bone_name]
    Mw = arm.matrix_world
    h, t = Mw @ pb.head, Mw @ arm.pose.bones[child_name].head
    q = (t - h).normalized().rotation_difference(Vector(direction).normalized())
    R = Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


def mesh_co(ob):
    c = np.empty(len(ob.data.vertices) * 3); ob.data.vertices.foreach_get('co', c)
    return c.reshape(-1, 3)


def set_co(ob, co):
    ob.data.vertices.foreach_set('co', co.ravel()); ob.data.update()


# ------------------------------------------------------------ 1. proportions: longer skirt + hair (mesh edits)
mname = [m.name for m in body.data.materials]
vmat = np.full(len(body.data.vertices), -1)
for p in body.data.polygons:
    vmat[list(p.vertices)] = p.material_index
skirt_v = np.isin(vmat, [i for i, n in enumerate(mname) if 'Bottoms' in n])
co = mesh_co(body)
z_t = co[skirt_v, 2].max()
co[skirt_v, 2] = z_t - (z_t - co[skirt_v, 2]) * 1.75
set_co(body, co)
z_sh0 = bh('J_Bip_L_UpperArm')[2]
hco = mesh_co(hair)
low = hco[:, 2] < z_sh0 + 0.02
hco[low, 2] = (z_sh0 + 0.02) - ((z_sh0 + 0.02) - hco[low, 2]) * 1.5
set_co(hair, hco)

# ------------------------------------------------------------ 2. bake an A-pose as the rest pose
for side, sx in (('L', 1), ('R', -1)):
    rot_world(f'J_Bip_{side}_UpperArm', 'Y', sx * 58)
    rot_world(f'J_Bip_{side}_LowerArm', 'Z', sx * 8)
amod = next(m for m in body.modifiers if m.type == 'ARMATURE')
with bpy.context.temp_override(object=body, active_object=body, selected_objects=[body]):
    bpy.ops.object.modifier_apply(modifier=amod.name)
bpy.context.view_layer.objects.active = arm
with bpy.context.temp_override(object=arm, active_object=arm, selected_objects=[arm]):
    bpy.ops.object.mode_set(mode='POSE')
    bpy.ops.pose.select_all(action='SELECT')
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode='OBJECT')
md = body.modifiers.new('Armature', 'ARMATURE'); md.object = arm
body.modifiers.move(body.modifiers.find('Armature'), 0)
bpy.context.view_layer.update()
log('A-pose baked as rest pose')

# ------------------------------------------------------------ 3. measure the rest body + collision proxies
for ob in scene.objects:
    for m_ in getattr(ob, 'modifiers', []):
        if m_.name == 'Outline':
            m_.show_viewport = False
dg = bpy.context.evaluated_depsgraph_get()
bco = world_verts(body, dg)
groups = {g.index: g.name for g in body.vertex_groups}
W_arm = {'L': np.zeros(len(bco)), 'R': np.zeros(len(bco))}
for v in body.data.vertices:
    for g in v.groups:
        n = groups[g.group]
        if re.search(ARM_RE, n):
            W_arm['L' if '_L_' in n else 'R'][v.index] += g.weight
arm_w = W_arm['L'] + W_arm['R']
is_hair = np.isin(vmat, [i for i, n in enumerate(mname) if 'HAIR' in n])
torso_v = (arm_w < 0.3) & ~is_hair
hips, neck = bh('J_Bip_C_Hips'), bh('J_Bip_C_Neck')
z_sh = bh('J_Bip_L_UpperArm')[2]
z_el = min(bh('J_Bip_L_LowerArm')[2], bh('J_Bip_R_LowerArm')[2])
z_knee = bh('J_Bip_L_LowerLeg')[2]
CX, CY = 0.0, hips[1]
upper_arm_v = (arm_w >= 0.3) & (bco[:, 2] > z_el + 0.03)
log(f'shoulder z={z_sh:.3f} elbow z={z_el:.3f} knee z={z_knee:.3f}')


def new_coll(name):
    c = bpy.data.collections.new(name); scene.collection.children.link(c); return c


def proxy(name, vmask, colls, thick=0.006):
    faces = [tuple(p.vertices) for p in body.data.polygons if vmask[list(p.vertices)].all()]
    ob = make_obj(name, bco, faces, [], subsurf=0, coll=colls[0])
    for c in colls[1:]:
        c.objects.link(ob)
    ob.hide_render = True
    ob.modifiers.new('Collision', 'COLLISION')
    ob.collision.thickness_outer = thick
    ob.collision.cloth_friction = 10
    return ob


COL_COAT, COL_ARM, COL_HOOD = new_coll('ColCoat'), new_coll('ColArm'), new_coll('ColHood')
proxies = [proxy('ProxyTorso', torso_v, [COL_COAT, COL_HOOD]),
           proxy('ProxyUpperArm', upper_arm_v, [COL_COAT, COL_HOOD]),
           proxy('ProxyArm', arm_w >= 0.3, [COL_ARM])]

# ------------------------------------------------------------ 4. envelopes
NA = 120
TH = np.linspace(0, 2 * np.pi, NA, endpoint=False)


def polar(pts):
    dx, dy = pts[:, 0] - CX, pts[:, 1] - CY
    return np.hypot(dx, dy), np.mod(np.arctan2(dx, -dy), 2 * np.pi)


def ring_env(pts, z, band=0.015):
    sel = pts[np.abs(pts[:, 2] - z) < band]
    r = np.full(NA, np.nan)
    if len(sel):
        d, th = polar(sel)
        np.fmax.at(r, (th / (2 * np.pi) * NA).astype(int) % NA, d)
    good = ~np.isnan(r)
    if not good.any():
        return np.full(NA, 0.08)
    idx = np.arange(NA)
    r = np.interp(idx, np.concatenate([idx[good] - NA, idx[good], idx[good] + NA]), np.tile(r[good], 3))
    r = np.max([np.roll(r, k) for k in range(-4, 5)], axis=0)
    ker = np.exp(-np.linspace(-2, 2, 9) ** 2); ker /= ker.sum()
    return np.array([np.dot(ker, np.roll(r, 4 - k)[:9]) for k in range(NA)])


ZG = np.linspace(z_knee - 0.15, z_sh + 0.06, 64)
ENV_T = np.array([ring_env(bco[torso_v], z) for z in ZG])
ENV_C = np.array([ring_env(bco[torso_v | upper_arm_v], z) for z in ZG])


def env_at(E, z, th):
    z = np.asarray(z, float); th = np.asarray(th, float)
    zi = np.clip(np.interp(z, ZG, np.arange(len(ZG))), 0, len(ZG) - 1)
    ti = th / (2 * np.pi) * NA
    z0 = np.floor(zi).astype(int); z1 = np.minimum(z0 + 1, len(ZG) - 1); fz = zi - z0
    t0 = np.floor(ti).astype(int) % NA; t1 = (t0 + 1) % NA; ft = ti - np.floor(ti)
    return (E[z0, t0] * (1 - ft) + E[z0, t1] * ft) * (1 - fz) + (E[z1, t0] * (1 - ft) + E[z1, t1] * ft) * fz


# ------------------------------------------------------------ 5. materials
M = dict(
    coat=toon('Coat', *COL['coat'], thr=0.06),
    sleeve=toon('Sleeve', *COL['coat'], thr=0.06),
    lining=toon('CoatLining', *COL['lining']),
    lining_dark=toon('CoatLiningDark', *COL['lining_dark']),
    cuff=toon('Cuff', *COL['lining']),
    gold=toon('Gold', *COL['trim'], thr=0.2),
    gem=toon('Gem', *COL['gem'], thr=0.3),
    shine=flat('GemShine', '#ffffff'),
    black=toon('BlackCloth', *COL['black']),
    button=toon('Button', *COL['black']),
)

def seams(mat, positions, width=0.005, col=(0.72, 0.74, 0.84)):
    """Multiply thin seam lines (along UV u) over a toon material."""
    nt = mat.node_tree
    emi = next(n for n in nt.nodes if n.type == 'EMISSION')
    src = emi.inputs['Color'].links[0].from_socket
    u = (np.arange(512) + 0.5) / 512
    line = np.zeros(512)
    for p in positions:
        line = np.maximum(line, np.clip(1 - np.abs(u - p) / width, 0, 1))
    rgb = 1 - line[:, None] * (1 - np.array(col))[None]
    img = bpy.data.images.new(mat.name + '_seams', 512, 4)
    img.pixels.foreach_set(np.concatenate([np.tile(rgb[None], (4, 1, 1)), np.ones((4, 512, 1))], 2).astype(np.float32).ravel())
    img.pack()
    tex = nt.nodes.new('ShaderNodeTexImage'); tex.image = img
    mul = nt.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
    nt.links.new(src, mul.inputs[6]); nt.links.new(tex.outputs['Color'], mul.inputs[7]); nt.links.new(mul.outputs[2], emi.inputs['Color'])


seams(M['sleeve'], [0.17, 0.205, 0.295, 0.33])

# ------------------------------------------------------------ 6. coat body
NZ, NARC = 34, 64
z_hem = z_knee - 0.07
s_ = np.linspace(0, 1, NZ)
gap = np.radians(np.interp(s_, [0, 1], [46, 34]))
CV = np.zeros((NZ, NARC, 3))
pin = np.zeros((NZ, NARC))
r_prev = None
for i in range(NZ):
    th = np.linspace(gap[i], 2 * np.pi - gap[i], NARC)
    ztop = z_sh - 0.03 - 0.07 * (1 + np.cos(th)) / 2
    z = ztop + (z_hem - ztop) * s_[i]
    r = env_at(ENV_C, z, th) + 0.03 + 0.05 * s_[i] ** 1.5
    r = r if r_prev is None else np.maximum(r, r_prev - 0.002)
    r_prev = r
    CV[i] = np.stack([CX + r * np.sin(th), CY - r * np.cos(th), z], 1)
    held = (np.abs(th - np.pi) < np.radians(110)).astype(float)
    pin[i] = held if i == 0 else (held * 0.5 if i == 1 else 0)
coat = make_obj('Coat', CV.reshape(-1, 3), grid_faces(NZ, NARC), [M['coat'], M['lining'], M['gold']], subsurf=0)
add_cloth(coat, pin.ravel(), mass=0.45, bend=4.0, stiff=30, quality=8).collision_settings.collection = COL_COAT

# ------------------------------------------------------------ 7. sleeves
SL_N, SL_M = 22, 22
sleeves = []
for side, sx in (('L', 1), ('R', -1)):
    ua, la, ha = bh(f'J_Bip_{side}_UpperArm'), bh(f'J_Bip_{side}_LowerArm'), bh(f'J_Bip_{side}_Hand')
    tip = bh(f'J_Bip_{side}_Middle3')
    start = ua + (la - ua) * 0.35
    end = tip + (tip - ha) / np.linalg.norm(tip - ha) * 0.06
    path = spline([start, (start + la) / 2, la, (la + ha) / 2, ha, end], SL_N)
    t = np.linspace(0, 1, SL_N)
    rad = np.interp(t, [0, 0.35, 0.7, 1], [0.070, 0.076, 0.092, 0.112])
    av = bco[W_arm[side] >= 0.3]
    for i in range(SL_N):
        tan = path[min(i + 1, SL_N - 1)] - path[max(i - 1, 0)]; tan /= np.linalg.norm(tan)
        rel = av - path[i]
        slab = np.abs(rel @ tan) < 0.012
        if slab.any():
            radial = rel[slab] - np.outer(rel[slab] @ tan, tan)
            dist = np.linalg.norm(radial, axis=1)
            dist = dist[dist < 0.12]                      # ignore the other end of a bent limb
            if len(dist):
                rad[i] = np.clip(max(rad[i], dist.max() + 0.022), 0.06, 0.13)
    V, F, _, rings = sweep(path, rad, rad * 0.92, lambda p, s=sx: np.array([s, 0.0, 0.5]), M=SL_M)
    FM = [1 if (f[0] // SL_M) >= int(SL_N * 0.80) else 0 for f in F]
    sl = make_obj(f'Sleeve.{side}', V, F, [M['sleeve'], M['cuff'], M['lining_dark'], M['lining_dark'], M['gold'], M['gold']],
                  FM, subsurf=0)
    uvl = sl.data.uv_layers.new(name='UVMap')
    lv = np.zeros(len(sl.data.loops), np.int32); sl.data.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', np.stack([(lv % SL_M) / SL_M, (lv // SL_M) / (SL_N - 1)], 1).astype(np.float32).ravel())
    pw = np.zeros((SL_N, SL_M)); pw[0] = 1; pw[1] = 0.5
    add_cloth(sl, pw.ravel(), mass=0.2, bend=6.0, stiff=35, quality=10).collision_settings.collection = COL_ARM
    sleeves.append((sl, sx, side))

log('simulating coat + sleeves')
simulate_cloth([coat] + [s[0] for s in sleeves], frames=50)
log('settled')

# ------------------------------------------------------------ 8. hood worn down (falls over coat + shoulders)
colliders = []
for src in [coat] + [s[0] for s in sleeves]:
    c = src.copy(); c.data = src.data.copy(); c.name = src.name + '_Col'
    COL_HOOD.objects.link(c); c.hide_render = True
    c.modifiers.new('Collision', 'COLLISION'); c.collision.thickness_outer = 0.004
    colliders.append(c)
nz = neck[2] - 0.03
nsel = bco[(np.abs(bco[:, 2] - nz) < 0.01) & torso_v & (np.hypot(bco[:, 0] - neck[0], bco[:, 1] - neck[1]) < 0.08)]
neck_r = np.hypot(nsel[:, 0] - neck[0], nsel[:, 1] - neck[1]).max() if len(nsel) else 0.055
# radial extent of the settled coat, so the hood starts outside it
_cw = mesh_co(coat)
_ze = np.linspace(_cw[:, 2].min(), _cw[:, 2].max(), 41)
_rm = np.zeros((40, NA))
_r, _t = polar(_cw)
np.maximum.at(_rm, (np.clip(np.digitize(_cw[:, 2], _ze) - 1, 0, 39), (_t / (2 * np.pi) * NA).astype(int) % NA), _r)
for _ in range(3):
    _rm = np.maximum(_rm, np.maximum(np.roll(_rm, 1, 1), np.roll(_rm, -1, 1)))


def coat_r(z, th):
    zi = np.clip(np.digitize(z, _ze) - 1, 0, 39)
    return np.where((z >= _ze[0]) & (z <= _ze[-1]), _rm[zi, (np.asarray(th) / (2 * np.pi) * NA).astype(int) % NA], 0.0)


HR, HC = 16, 56
hth = np.linspace(np.radians(50), 2 * np.pi - np.radians(50), HC)
depth = 0.45 + 0.55 * np.sin(hth / 2) ** 2
HV = np.zeros((HR, HC, 3))
for i in range(HR):
    f = i / (HR - 1)
    z = nz + 0.015 - 0.06 * (1 + np.cos(hth)) / 2 - f * 0.30 * depth
    r_rim = neck_r + 0.055
    r_back = np.maximum(env_at(ENV_T, z, hth) + 0.045, coat_r(z, hth) + 0.025)
    w = np.clip(f * 3, 0, 1)
    r = r_rim * (1 - w) + np.maximum(r_back, r_rim) * w + 0.05 * np.sin(np.pi * f) * depth
    HV[i] = np.stack([neck[0] + r * np.sin(hth), neck[1] - r * np.cos(hth), z], 1)
hfm = [0 if (f[0] // HC) < 2 else 1 for f in grid_faces(HR, HC)]
hood = make_obj('Hood', HV.reshape(-1, 3), grid_faces(HR, HC), [M['lining'], M['coat'], M['lining'], M['lining'], M['gold'], M['gold']],
                hfm, subsurf=0)
hp = np.zeros((HR, HC)); hp[0] = 1; hp[1] = 0.6
add_cloth(hood, hp.ravel(), mass=0.15, bend=5.0, stiff=30, quality=10).collision_settings.collection = COL_HOOD
log('simulating hood')
simulate_cloth([hood], frames=45)
for c in colliders + proxies:
    bpy.data.objects.remove(c)
log('hood settled')


# ------------------------------------------------------------ 9. finishing: thickness, smoothing, trims, details
def finish(ob, thick, mat_off, rim_off):
    m_ = ob.modifiers.new('Thick', 'SOLIDIFY')
    m_.thickness, m_.offset, m_.material_offset, m_.material_offset_rim = thick, -1, mat_off, rim_off
    sd = ob.modifiers.new('Subsurf', 'SUBSURF'); sd.levels = sd.render_levels = 1
    ob.data.polygons.foreach_set('use_smooth', np.ones(len(ob.data.polygons), bool))
    add_outline(ob, OUTLINE, 0.0016)


finish(coat, 0.007, 1, 2)
finish(hood, 0.007, 2, 4)
for sl, _, _ in sleeves:
    finish(sl, 0.006, 2, 4)

cv = mesh_co(coat).reshape(NZ, NARC, 3)
hv = mesh_co(hood).reshape(HR, HC, 3)
outward = lambda p: np.array([p[0] - CX, p[1] - CY, 0.0]) + 1e-6
trims = [sweep(cv[:, 0], 0.0075, 0.004, outward, M=8)[:3], sweep(cv[:, -1], 0.0075, 0.004, outward, M=8)[:3],
         sweep(cv[-1], 0.0075, 0.004, lambda p: np.array([0, 0, -1.0]), M=8)[:3],
         sweep(hv[0], 0.0075, 0.004, outward, M=8)[:3]]
gems = []
for sl, sx, side in sleeves:
    sv = mesh_co(sl).reshape(SL_N, SL_M, 3)
    for ri in (int(SL_N * 0.80), SL_N - 1):
        ring = sv[ri]; c = ring.mean(0)
        trims.append(sweep(ring, 0.006, 0.004, lambda p, c=c: p - c, M=8, closed_path=True)[:3])
    ring = sv[int(SL_N * 0.88)]; c = ring.mean(0)
    k_out = int(np.argmax(ring[:, 0] * sx))
    for dk in (-1, 1):
        p = ring[(k_out + dk) % SL_M]
        n = (p - c) / np.linalg.norm(p - c)
        gv, gf = ellipsoid((0, 0, 0), (0.006, 0.006, 0.012), nu=4, nv=2)
        gems.append((gv + p + n * 0.006, gf))
tv, tf, _ = merge(trims)
trim_ob = make_obj('GoldTrim', tv, tf, [M['gold']])
add_outline(trim_ob, OUTLINE, 0.0012)
gem_ob = make_obj('CuffGems', *merge(gems)[:2], [M['gem']], smooth=False, subsurf=0)
add_outline(gem_ob, OUTLINE, 0.001)
bi = int(NZ * 0.35)
bp = cv[bi, 0] + (cv[bi, 0] - np.array([CX, CY, cv[bi, 0][2]])) * 0.04
button = make_obj('CoatButton', *ellipsoid(bp, (0.012, 0.012, 0.012)), [M['button']])
add_outline(button, OUTLINE, 0.001)
log('trims done')

# stand collar + brooch + bolo cords
sel = bco[(np.abs(bco[:, 2] - (neck[2] - 0.005)) < 0.01) & torso_v & (np.hypot(bco[:, 0] - neck[0], bco[:, 1] - neck[1]) < 0.075)]
nr = np.hypot(sel[:, 0] - neck[0], sel[:, 1] - neck[1]).max() + 0.008 if len(sel) else 0.05
cpath = spline([(neck[0], neck[1], neck[2] - 0.035), (neck[0], neck[1], neck[2] + 0.02)], 4)
c2v, c2f, _, crings = sweep(cpath, nr, nr * 0.95, lambda p: np.array([0, -1.0, 0]), M=36)
collar = make_obj('StandCollar', c2v, c2f, [M['black']]); add_outline(collar, OUTLINE, 0.0014)
tr = crings[-1]
ctrim = make_obj('CollarTrim', *sweep(tr, 0.003, 0.003, lambda p: p - tr.mean(0), M=6, closed_path=True)[:2], [M['gold']])
front = crings[:, np.argmin(crings[0, :, 1])]
cbtn = make_obj('CollarButton', *ellipsoid(front[-1] + np.array([0, -0.004, -0.018]), (0.006, 0.004, 0.006)), [M['gold']])
zb = neck[2] - 0.085
near = bco[(np.abs(bco[:, 0] - neck[0]) < 0.015) & (np.abs(bco[:, 2] - zb) < 0.012) & torso_v]
yb = near[:, 1].min() if len(near) else neck[1] - 0.08
bx = neck[0]
frame = [(bx + 0.019 * math.sin(a), yb - 0.006, zb + 0.027 * math.cos(a)) for a in np.linspace(0, 2 * np.pi, 36, endpoint=False)]
bframe = make_obj('BroochFrame', *sweep(frame, 0.003, 0.003, lambda p: np.array([p[0] - bx, 0, p[2] - zb]), M=8, closed_path=True)[:2], [M['gold']])
gv, gf = ellipsoid((0, 0, 0), (1, 1, 1), nu=6, nv=2)
gv = gv * np.array([0.016, 0.008, 0.024]) + np.array([bx, yb - 0.007, zb]); gv[gv[:, 1] > yb - 0.007, 1] = yb - 0.004
bgem = make_obj('BroochGem', gv, gf, [M['gem']], smooth=False, subsurf=0)
bshine = make_obj('BroochShine', *ellipsoid((bx - 0.005, yb - 0.0155, zb + 0.008), (0.003, 0.001, 0.005), nu=8, nv=4), [M['shine']], subsurf=0)
cords = [sweep(spline([(bx + dx, yb - 0.004, zb - 0.026), (bx + dx * 1.5, yb - 0.003, zb - 0.08), (bx + dx * 2, yb + 0.002, zb - 0.15)], 12),
               0.0013, 0.0013, lambda p: np.array([1.0, 0, 0]), M=6)[:3] for dx in (-0.004, 0.004)]
bcord = make_obj('BoloCords', *merge(cords)[:2], [M['gold']], subsurf=0)
for o in (ctrim, cbtn, bframe, bgem):
    add_outline(o, OUTLINE, 0.001)

# belt + buckle + chain with charms
zs_t = np.linspace(hips[2] + 0.05, neck[2] - 0.25, 30)
zbelt = zs_t[int(np.argmin([ring_env(bco[torso_v], z, 0.01).mean() for z in zs_t]))]
benv = ring_env(bco[torso_v], zbelt, 0.01) + 0.004
bring = np.array([(CX + r * math.sin(t), CY - r * math.cos(t), zbelt) for t, r in zip(TH, benv)])
belt = make_obj('Belt', *sweep(bring, 0.003, 0.016, lambda p: np.array([0, 0, 1.0]), M=8, closed_path=True)[:2], [M['black']])
fr = bring[6] + np.array([0, -0.004, 0])
sq = []
for a_, b_ in zip([(-1, -1), (1, -1), (1, 1), (-1, 1)], [(1, -1), (1, 1), (-1, 1), (-1, -1)]):
    for tt in np.linspace(0, 1, 6, endpoint=False):
        x, z = np.array(a_) + (np.array(b_) - a_) * tt
        sq.append(fr + np.array([0.024 * x, 0, 0.022 * z]))
buckle = make_obj('Buckle', *sweep(sq, 0.004, 0.0025, lambda p: np.array([0, -1.0, 0]), M=6, closed_path=True)[:2], [M['gold']], subsurf=0)
p1 = bring[18] + np.array([0, 0, -0.02])
beads = []
for i in range(26):
    tt = i / 25
    p = fr + np.array([0.024, 0, -0.01]) + (p1 - fr) * tt + np.array([0, 0, -0.11 * math.sin(math.pi * tt)])
    r_, th_ = polar(p[None])
    need = env_at(ENV_T, p[2], th_[0]) + 0.012
    if r_[0] < need:
        p[:2] = [CX + need * math.sin(th_[0]), CY - need * math.cos(th_[0])]
    beads.append(ellipsoid(p, (0.003,) * 3, nu=8, nv=6))
    if i in (9, 17):
        beads.append(ellipsoid(p + np.array([0, -0.004, -0.022]), (0.008, 0.003, 0.012), nu=10, nv=8))
chain = make_obj('Chain', *merge(beads)[:2], [M['gold']], subsurf=0)
for o in (belt, buckle):
    add_outline(o, OUTLINE, 0.0012)
log('accessories done')

# ------------------------------------------------------------ 10. hair vs coat (rest pose)
cw = mesh_co(coat)
zb_edges = np.linspace(cw[:, 2].min(), cw[:, 2].max(), 41)
rmax = np.zeros((40, NA))
rr, tt = polar(cw)
np.maximum.at(rmax, (np.clip(np.digitize(cw[:, 2], zb_edges) - 1, 0, 39), (tt / (2 * np.pi) * NA).astype(int) % NA), rr)
for _ in range(2):
    rmax = np.maximum(rmax, np.maximum(np.roll(rmax, 1, 1), np.roll(rmax, -1, 1)))
# VRoid hair plus any hair_gen.py clumps (HairGen) get the same coat push/tuck
for h_ob in [hair] + [o for o in scene.objects if o.get('hair_gen') and o.type == 'MESH']:
    hw = world_verts(h_ob, bpy.context.evaluated_depsgraph_get())
    hr, ht = polar(hw)
    inside = (hw[:, 2] > zb_edges[0]) & (hw[:, 2] < zb_edges[-1])
    hz = np.clip(np.digitize(hw[:, 2], zb_edges) - 1, 0, 39)
    need = rmax[hz, (ht / (2 * np.pi) * NA).astype(int) % NA] + 0.012
    has = need > 0.02
    back = (ht > np.radians(130)) & (ht < np.radians(230))
    gen = bool(h_ob.get('hair_gen'))
    # generated clumps fall over the coat all round (as in the reference); VRoid hair keeps back-push/front-tuck
    push = inside & has & (hr < need) & (True if gen else back)
    tuck = inside & has & ~back & (hr > need - 0.03) & (not gen)
    scale = np.where(push, need / np.maximum(hr, 1e-4), np.where(tuck, (need - 0.04) / np.maximum(hr, 1e-4), 1.0))
    new = hw.copy(); new[:, 0] = CX + (hw[:, 0] - CX) * scale; new[:, 1] = CY + (hw[:, 1] - CY) * scale
    if gen and h_ob.get('hair_ring'):
        # move whole cross-sections (max push of the ring), smoothed along each clump: no crushed lenses
        M_r = int(h_ob['hair_ring'])
        rings = [int(n) for n in h_ob['hair_clump_rings']]
        nv = sum(rings) * M_r
        d = (new - hw)[:nv].reshape(-1, M_r, 3)
        mag = np.linalg.norm(d, axis=2)
        dr = d[np.arange(len(d)), mag.argmax(1)]
        o = 0
        for n in rings:
            seg = dr[o:o + n]
            for _ in range(4):   # spread pushes to neighbouring rings (keep the larger one): no kinks
                avg = 0.5 * (seg[:-2] + seg[2:])
                bigger = np.linalg.norm(avg, axis=1) > np.linalg.norm(seg[1:-1], axis=1)
                seg[1:-1] = np.where(bigger[:, None], avg, seg[1:-1])
            dr[o:o + n] = seg
            o += n
        new[:nv] = hw[:nv] + np.repeat(dr, M_r, 0)
    inv = np.array(h_ob.matrix_world.inverted())[:3, :3]
    set_co(h_ob, mesh_co(h_ob) + (new - hw) @ inv.T)
    log(f'{h_ob.name}: {int(push.sum())} pushed over coat, {int(tuck.sum())} tucked')

# ------------------------------------------------------------ 11. skin garments, parent accessories
for ob in (coat, hood, trim_ob, gem_ob, button) + tuple(s[0] for s in sleeves):
    me_w = np.array(ob.matrix_world)
    pts = mesh_co(ob) @ me_w[:3, :3].T + me_w[:3, 3]
    mask = None
    if ob.name.startswith('Sleeve') or ob is gem_ob:
        mask = arm_w >= 0.2
    skin_to(ob, arm, kd_weights(body, bco, pts, k=6, groups_filter=mask))
for ob in (collar, ctrim, cbtn):
    parent_to_bone(ob, arm, 'J_Bip_C_Neck')
for ob in (bframe, bgem, bshine, bcord):
    parent_to_bone(ob, arm, 'J_Bip_C_UpperChest')
for ob in (belt, buckle, chain):
    parent_to_bone(ob, arm, 'J_Bip_C_Spine')
log('skinned + parented')

for ob in scene.objects:
    for m_ in getattr(ob, 'modifiers', []):
        if m_.name == 'Outline':
            m_.show_viewport = True
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_game.blend'))
log('saved rest-pose game file')

# ------------------------------------------------------------ 12. renders: A-pose turnaround, then the reference pose
cam = scene.camera
cam.data.type = 'ORTHO'


def get_px(path):
    im = bpy.data.images.load(path); w, h = im.size
    p = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(p); bpy.data.images.remove(im)
    return p.reshape(h, w, 4)


def shoot(name, tgt, az, el, scale, w, h, bg=0.92):
    scene.render.resolution_x, scene.render.resolution_y = w, h
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam.data.ortho_scale = scale
    path = os.path.join(R_DIR, name + '.png'); scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    p = get_px(path)
    return p[..., :3] * p[..., 3:] + bg * (1 - p[..., 3:])


def save_sheet(rows, name):
    sheet = np.vstack(rows[::-1])
    sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
    img = bpy.data.images.new(name, sheet.shape[1], sheet.shape[0])
    img.pixels.foreach_set(sheet.ravel()); img.filepath_raw = os.path.join(R_DIR, name + '.png'); img.file_format = 'PNG'; img.save()


top = max((o.matrix_world @ Vector(c)).z for o in scene.objects if o.type == 'MESH' and not o.hide_render for c in o.bound_box)
save_sheet([np.hstack([shoot(f'rest_{az}', (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for az in (0, -35, 90, 180)])], 'rest_turnaround')

arm.pose.bones['J_Bip_C_Head'].scale = (1.07, 1.07, 1.07)
rot_world('J_Bip_C_Spine', 'Z', -5)
for side, sx in (('L', 1), ('R', -1)):
    aim(f'J_Bip_{side}_UpperArm', f'J_Bip_{side}_LowerArm', (sx * 0.20, 0.32, -0.93))
    aim(f'J_Bip_{side}_LowerArm', f'J_Bip_{side}_Hand', (-sx * 0.42, 0.62, -0.66))
    aim(f'J_Bip_{side}_Hand', f'J_Bip_{side}_Middle1', (-sx * 0.55, 0.45, -0.70))
for name, axis, deg in (('J_Bip_C_Neck', 'Y', 4), ('J_Bip_C_Head', 'Y', 6), ('J_Bip_C_Head', 'Z', -8), ('J_Bip_C_Head', 'X', -3)):
    rot_world(name, axis, deg)
ref = bpy.data.images.load(REF); RW, RH = ref.size
p = np.empty(RW * RH * 4, np.float32); ref.pixels.foreach_get(p); refpx = p.reshape(RH, RW, 4)[..., :3]
head = bh('J_Bip_C_Head')
match = shoot('pose_match', (head[0], head[1], head[2] - 0.30), -20, 4, 0.98, RW, RH, bg=1.0)
save_sheet([np.hstack([refpx, match])], 'pose_compare')
save_sheet([np.hstack([shoot(f'pose_{az}', (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for az in (0, -35, 90, 180)])], 'pose_turnaround')
log('renders done')
