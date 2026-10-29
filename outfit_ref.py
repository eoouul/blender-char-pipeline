# Stage 3 (reference outfit): cloth-simulated off-shoulder coat with fallen hood collar and bell
# sleeves, stand collar, gem bolo, belt + chain, longer hair/skirt; renders a reference comparison.
# Run: blender -b --factory-startup --python outfit_ref.py -- <character_ref.blend> <out_dir> <reference image>
import bpy, math, os, re, sys, time
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import (lin, toon, flat, make_obj, add_outline, spline, sweep, ellipsoid, merge, grid_faces,
                  world_verts, add_cloth, simulate_cloth)

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = argv[0], argv[1], argv[2]
os.makedirs(os.path.join(OUT, 'renders'), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
body = scene.objects['Body']
hair = scene.objects['Hair001']
OUTLINE = bpy.data.materials['Outline']


def log(msg):
    print(f'[outfit {time.time() - T0:5.1f}s] {msg}')


def bone_head(name):
    return np.array(arm.matrix_world @ arm.pose.bones[name].head)


# ------------------------------------------------------------ base edits: head size, hair + skirt length
arm.pose.bones['J_Bip_C_Head'].scale = (1.07, 1.07, 1.07)
bpy.context.view_layer.update()

z_sh = bone_head('J_Bip_L_UpperArm')[2]
mname = [m.name for m in body.data.materials]
bot_idx = [i for i, n in enumerate(mname) if 'Bottoms' in n]
co = np.empty(len(body.data.vertices) * 3); body.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
vmat = np.full(len(co), -1)
for p in body.data.polygons:
    vmat[list(p.vertices)] = p.material_index
skirt_v = np.isin(vmat, bot_idx)
z_t = co[skirt_v, 2].max()
co[skirt_v, 2] = z_t - (z_t - co[skirt_v, 2]) * 1.75
body.data.vertices.foreach_set('co', co.ravel()); body.data.update()

hco = np.empty(len(hair.data.vertices) * 3); hair.data.vertices.foreach_get('co', hco); hco = hco.reshape(-1, 3)
z_cut = z_sh + 0.02
low = hco[:, 2] < z_cut
hco[low, 2] = z_cut - (z_cut - hco[low, 2]) * 1.5
hair.data.vertices.foreach_set('co', hco.ravel()); hair.data.update()
log('lengthened skirt and hair')

# ------------------------------------------------------------ measure posed body, build collision proxies
for ob in scene.objects:
    for md in getattr(ob, 'modifiers', []):
        if md.name == 'Outline':
            md.show_viewport = False
dg = bpy.context.evaluated_depsgraph_get()
bco = world_verts(body, dg)
nb = len(bco)
arm_groups = {g.index for g in body.vertex_groups
              if re.search(r'UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little', g.name)}
arm_w = np.array([sum(g.weight for g in v.groups if g.group in arm_groups) for v in body.data.vertices])
is_hair = np.isin(vmat, [i for i, n in enumerate(mname) if 'HAIR' in n])
torso_v = (arm_w < 0.3) & ~is_hair
arm_v = arm_w >= 0.3

hips = bone_head('J_Bip_C_Hips')
neck = bone_head('J_Bip_C_Neck')
z_knee = bone_head('J_Bip_L_LowerLeg')[2]
CX, CY = 0.0, hips[1]


def proxy(name, vmask, coll):
    faces = [tuple(p.vertices) for p in body.data.polygons if vmask[list(p.vertices)].all()]
    ob = make_obj(name, bco, faces, [], subsurf=0, coll=coll)
    ob.hide_render = True
    ob.modifiers.new('Collision', 'COLLISION')
    ob.collision.thickness_outer = 0.006
    ob.collision.cloth_friction = 8
    return ob


def new_coll(name):
    c = bpy.data.collections.new(name)
    scene.collection.children.link(c)
    return c


COL_TORSO, COL_ARM, COL_HOOD = new_coll('ColTorso'), new_coll('ColArm'), new_coll('ColHood')
p_torso = proxy('ProxyTorso', torso_v, COL_TORSO)
p_arm = proxy('ProxyArm', arm_v, COL_ARM)
COL_HOOD.objects.link(p_torso)
COL_HOOD.objects.link(p_arm)
log(f'proxies: torso {int(torso_v.sum())} / arm {int(arm_v.sum())} verts')

# ------------------------------------------------------------ materials
M = dict(
    coat=toon('Coat', '#f7f7fb', '#c6c8dc', thr=0.06),
    lining=toon('CoatLining', '#5b5fcf', '#3c3a98'),
    lining_dark=toon('CoatLiningDark', '#3f3f8e', '#2a2866'),
    cuff=toon('Cuff', '#5b5fcf', '#3c3a98'),
    gold=toon('Gold', '#d6b97f', '#8a6c46', thr=0.2),
    gem=toon('Gem', '#3f86ff', '#1336b4', thr=0.3),
    shine=flat('GemShine', '#ffffff'),
    black=toon('BlackCloth', '#26262e', '#141419'),
    button=toon('Button', '#2c2c34', '#16161b'),
)


def stripes_overlay(mat, positions, width=0.004, col=(0.70, 0.72, 0.82)):
    """Multiply thin vertical seam lines (by UV u) over a toon material's colour."""
    nt = mat.node_tree
    emi = next(n for n in nt.nodes if n.type == 'EMISSION')
    src = emi.inputs['Color'].links[0].from_socket
    W = 512
    u = (np.arange(W) + 0.5) / W
    line = np.zeros(W)
    for p in positions:
        line = np.maximum(line, np.clip(1 - np.abs(u - p) / width, 0, 1))
    img = bpy.data.images.new(mat.name + '_seams', W, 4)
    rgb = 1 - line[:, None] * (1 - np.array(col))[None]
    px = np.concatenate([np.tile(rgb[None], (4, 1, 1)), np.ones((4, W, 1))], 2)
    img.pixels.foreach_set(px.astype(np.float32).ravel())
    img.pack()
    tex = nt.nodes.new('ShaderNodeTexImage'); tex.image = tex.image if False else img
    mul = nt.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'
    mul.inputs[0].default_value = 1.0
    nt.links.new(src, mul.inputs[6]); nt.links.new(tex.outputs['Color'], mul.inputs[7])
    nt.links.new(mul.outputs[2], emi.inputs['Color'])


def add_uv_grid(ob, nr, nc, closed):
    me = ob.data
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', lv)
    row, col = lv // nc, lv % nc
    uv = np.stack([col / (nc if closed else nc - 1), row / (nr - 1)], 1)
    uvl.data.foreach_set('uv', uv.astype(np.float32).ravel())


# ------------------------------------------------------------ envelope of the torso (for the coat's start shape)
NA = 120
TH = np.linspace(0, 2 * np.pi, NA, endpoint=False)
torso = bco[torso_v]


def polar(pts):
    dx, dy = pts[:, 0] - CX, pts[:, 1] - CY
    return np.hypot(dx, dy), np.mod(np.arctan2(dx, -dy), 2 * np.pi)


def ring_env(pts, z, band=0.015):
    sel = pts[np.abs(pts[:, 2] - z) < band]
    r = np.full(NA, np.nan)
    if len(sel):
        d, th = polar(sel)
        b = (th / (2 * np.pi) * NA).astype(int) % NA
        np.fmax.at(r, b, d)
    good = ~np.isnan(r)
    if not good.any():
        return np.full(NA, 0.08)
    idx = np.arange(NA)
    r = np.interp(idx, np.concatenate([idx[good] - NA, idx[good], idx[good] + NA]), np.tile(r[good], 3))
    r = np.max([np.roll(r, k) for k in range(-4, 5)], axis=0)
    ker = np.exp(-np.linspace(-2, 2, 9) ** 2); ker /= ker.sum()
    return np.array([np.dot(ker, np.roll(r, 4 - k)[:9]) for k in range(NA)])


ZG = np.linspace(z_knee - 0.12, z_sh + 0.05, 60)
ENV = np.array([ring_env(torso, z) for z in ZG])


def env_at(z, th):
    zi = np.clip(np.interp(z, ZG, np.arange(len(ZG))), 0, len(ZG) - 1)
    ti = th / (2 * np.pi) * NA
    z0 = np.floor(zi).astype(int); z1 = np.minimum(z0 + 1, len(ZG) - 1); fz = zi - z0
    t0 = np.floor(ti).astype(int) % NA; t1 = (t0 + 1) % NA; ft = ti - np.floor(ti)
    a = ENV[z0, t0] * (1 - ft) + ENV[z0, t1] * ft
    b = ENV[z1, t0] * (1 - ft) + ENV[z1, t1] * ft
    return a * (1 - fz) + b * fz


# ------------------------------------------------------------ coat body (cloth)
NZ, NARC = 34, 64
z_hem = z_knee - 0.07
s = np.linspace(0, 1, NZ)
gap = np.radians(np.interp(s, [0, 1], [48, 34]))
CV = np.zeros((NZ, NARC, 3))
pin = np.zeros((NZ, NARC))
for k in range(NARC):
    pass
for i in range(NZ):
    th = np.linspace(gap[i], 2 * np.pi - gap[i], NARC)
    ztop = z_sh - 0.02 - 0.09 * (1 + np.cos(th)) / 2
    z = ztop + (z_hem - ztop) * s[i]
    CV[i, :, 2] = z
    CV[i, :, 0], CV[i, :, 1] = th, 0          # stash theta; radius filled below
r_prev = None
for i in range(NZ):
    th = CV[i, :, 0].copy()
    r = env_at(CV[i, :, 2], th) + 0.035 + 0.05 * s[i] ** 1.5
    r = r if r_prev is None else np.maximum(r, r_prev - 0.002)
    r_prev = r
    CV[i, :, 0] = CX + r * np.sin(th)
    CV[i, :, 1] = CY - r * np.cos(th)
    held = (np.abs(th - np.pi) < np.radians(105)).astype(float)
    if i == 0:
        pin[i] = held
    elif i == 1:
        pin[i] = held * 0.5
coat = make_obj('Coat', CV.reshape(-1, 3), grid_faces(NZ, NARC), [M['coat'], M['lining'], M['gold']], subsurf=0)
cm = add_cloth(coat, pin.ravel(), mass=0.45, bend=4.0, stiff=30, quality=7)
cm.collision_settings.collection = COL_TORSO

# ------------------------------------------------------------ sleeves (cloth)
SL_N, SL_M = 22, 22
sleeves = []
for side, sx in (('L', 1), ('R', -1)):
    ua, la, ha = bone_head(f'J_Bip_{side}_UpperArm'), bone_head(f'J_Bip_{side}_LowerArm'), bone_head(f'J_Bip_{side}_Hand')
    fing = bone_head(f'J_Bip_{side}_Middle3')
    start = ua + (la - ua) * 0.30
    end = fing + (fing - ha) / np.linalg.norm(fing - ha) * 0.06
    path = spline([start, (start + la) / 2, la, (la + ha) / 2, ha, end], SL_N)
    t = np.linspace(0, 1, SL_N)
    rad = np.interp(t, [0, 0.35, 0.7, 1], [0.072, 0.078, 0.094, 0.115])
    aw = bco[arm_v]
    for i_, c_ in enumerate(path):
        tan = path[min(i_ + 1, SL_N - 1)] - path[max(i_ - 1, 0)]; tan /= np.linalg.norm(tan)
        rel = aw - c_
        near_ = np.abs(rel @ tan) < 0.02
        if near_.any():
            radial = rel[near_] - np.outer(rel[near_] @ tan, tan)
            rad[i_] = max(rad[i_], np.linalg.norm(radial, axis=1).max() + 0.022)
    V, F, FM, rings = sweep(path, rad, rad * 0.92, lambda p, s_=sx: np.array([s_, 0.3, 0.0]), M=SL_M)
    FM = [1 if (f[0] // SL_M) >= int(SL_N * 0.80) else 0 for f in F]
    sl = make_obj(f'Sleeve.{side}', V, F, [M['coat'], M['cuff'], M['lining_dark'], M['lining_dark'], M['gold'], M['gold']],
                  FM, subsurf=0)
    add_uv_grid(sl, SL_N, SL_M, closed=True)
    pw = np.zeros((SL_N, SL_M)); pw[0] = 1; pw[1] = 0.5
    sm_ = add_cloth(sl, pw.ravel(), mass=0.2, bend=8.0, stiff=40, quality=10)
    sm_.collision_settings.collection = COL_ARM
    sleeves.append((sl, sx))

log('simulating coat + sleeves')
simulate_cloth([coat] + [s_[0] for s_ in sleeves], frames=45)
log('coat + sleeves settled')

# ------------------------------------------------------------ hood collar (cloth, falls over the settled coat)
coat_col = coat.copy(); coat_col.data = coat.data.copy(); coat_col.name = 'CoatCollider'
COL_HOOD.objects.link(coat_col); coat_col.hide_render = True
coat_col.modifiers.new('Collision', 'COLLISION'); coat_col.collision.thickness_outer = 0.004
for sl, _ in sleeves:
    c = sl.copy(); c.data = sl.data.copy(); c.name = sl.name + 'Collider'
    COL_HOOD.objects.link(c); c.hide_render = True
    c.modifiers.new('Collision', 'COLLISION'); c.collision.thickness_outer = 0.004

HR, HC = 16, 56
nb_z = neck[2] - 0.03
hgap = np.radians(50)
th = np.linspace(hgap, 2 * np.pi - hgap, HC)
depth = 0.30 + 0.70 * np.sin(th / 2) ** 2               # pouch hangs longest at the back
HV = np.zeros((HR, HC, 3))
for i in range(HR):
    f = i / (HR - 1)
    z = nb_z + 0.015 - 0.12 * (1 + np.cos(th)) / 2 * (1 - f) - f * 0.27 * depth
    r = env_at(z, th) + 0.05 + 0.03 * np.sin(np.pi * f) * depth
    HV[i, :, 0] = CX + r * np.sin(th)
    HV[i, :, 1] = CY - r * np.cos(th)
    HV[i, :, 2] = z
hpin = np.zeros((HR, HC)); hpin[0] = 1.0; hpin[1] = 0.7
hfm = [0 if (f[0] // HC) < 3 else 1 for f in grid_faces(HR, HC)]     # turned-out lining along the rim
hood = make_obj('Hood', HV.reshape(-1, 3), grid_faces(HR, HC), [M['lining'], M['coat'], M['lining'], M['lining'], M['gold'], M['gold']],
                hfm, subsurf=0)
# normals up so the top (visible) side is the purple lining
hm = add_cloth(hood, hpin.ravel(), mass=0.2, bend=3.0, stiff=30, quality=10)
hm.collision_settings.collection = COL_HOOD
log('simulating hood')
simulate_cloth([hood], frames=40)
log('hood settled')
for ob in list(COL_HOOD.objects):
    if ob.name.endswith('Collider'):
        bpy.data.objects.remove(ob)


# ------------------------------------------------------------ finishing modifiers
def finish(ob, thick, mat_off, rim_off, outline=0.0016):
    md = ob.modifiers.new('Thick', 'SOLIDIFY')
    md.thickness = thick
    md.offset = -1
    md.material_offset = mat_off
    md.material_offset_rim = rim_off
    sd = ob.modifiers.new('Subsurf', 'SUBSURF'); sd.levels = sd.render_levels = 1
    ob.data.polygons.foreach_set('use_smooth', np.ones(len(ob.data.polygons), bool))
    add_outline(ob, OUTLINE, outline)


finish(coat, 0.007, 1, 2)
finish(hood, 0.007, 2, 4)
for sl, _ in sleeves:
    finish(sl, 0.006, 2, 4)
stripes_overlay(M['coat'], [0.18, 0.215, 0.285, 0.32])

# gold trims along the coat's front edges and hem, the hood rim, and sleeve cuffs
cv = np.empty(len(coat.data.vertices) * 3); coat.data.vertices.foreach_get('co', cv); cv = cv.reshape(NZ, NARC, 3)
hv = np.empty(len(hood.data.vertices) * 3); hood.data.vertices.foreach_get('co', hv); hv = hv.reshape(HR, HC, 3)
outward = lambda p: np.array([p[0] - CX, p[1] - CY, 0.0]) + 1e-6
trims = [sweep(cv[:, 0], 0.0075, 0.004, outward, M=8)[:3], sweep(cv[:, -1], 0.0075, 0.004, outward, M=8)[:3],
         sweep(cv[-1], 0.0075, 0.004, lambda p: np.array([0, 0, -1.0]), M=8)[:3],
         sweep(hv[0], 0.0075, 0.004, outward, M=8)[:3]]
for sl, sx in sleeves:
    sv = np.empty(len(sl.data.vertices) * 3); sl.data.vertices.foreach_get('co', sv); sv = sv.reshape(SL_N, SL_M, 3)
    for ri in (int(SL_N * 0.80), SL_N - 1):
        ring = sv[ri]
        c = ring.mean(0)
        trims.append(sweep(np.vstack([ring]), 0.006, 0.004, lambda p, c=c: p - c, M=8, closed_path=True)[:3])
    # two diamond gems on the cuff's outer face
    ri = int(SL_N * 0.88)
    ring = sv[ri]; c = ring.mean(0)
    k_out = int(np.argmax(ring[:, 0] * sx))
    for dk in (-1, 1):
        p = ring[(k_out + dk) % SL_M]
        n = (p - c) / np.linalg.norm(p - c)
        gv, gf = ellipsoid((0, 0, 0), (0.006, 0.006, 0.012), nu=4, nv=2)
        gv = gv + p + n * 0.006
        add_outline(make_obj(f'CuffGem.{sl.name}{dk}', gv, gf, [M['gem']], smooth=False, subsurf=0), OUTLINE, 0.001)
tv, tf, tfm = merge(trims)
add_outline(make_obj('GoldTrim', tv, tf, [M['gold']]), OUTLINE, 0.0012)
log('trims done')

# coat button on the (viewer-left) front edge
bi = int(NZ * 0.35)
bp = cv[bi, 2] + (cv[bi, 2] - np.array([CX, CY, cv[bi, 2][2]])) * 0.04
add_outline(make_obj('CoatButton', *ellipsoid(bp, (0.012, 0.012, 0.012)), [M['button']]), OUTLINE, 0.001)

# ------------------------------------------------------------ stand collar, brooch, bolo
neck_ring_z = neck[2] - 0.005
sel = bco[(np.abs(bco[:, 2] - neck_ring_z) < 0.01) & torso_v & (np.hypot(bco[:, 0] - neck[0], bco[:, 1] - neck[1]) < 0.075)]
nr = np.hypot(sel[:, 0] - neck[0], sel[:, 1] - neck[1]).max() + 0.008 if len(sel) else 0.05
cpath = spline([(neck[0], neck[1], neck[2] - 0.035), (neck[0], neck[1], neck[2] + 0.02)], 4)
cv2, cf2, _, crings = sweep(cpath, nr, nr * 0.95, lambda p: np.array([0, -1.0, 0]), M=36)
add_outline(make_obj('StandCollar', cv2, cf2, [M['black']]), OUTLINE, 0.0014)
top_ring = crings[-1]
trims2 = [sweep(top_ring, 0.003, 0.003, lambda p: p - top_ring.mean(0), M=6, closed_path=True)[:3]]
add_outline(make_obj('CollarTrim', *merge(trims2)[:2], [M['gold']]), OUTLINE, 0.001)
front = crings[:, np.argmin(crings[0, :, 1])]
add_outline(make_obj('CollarButton', *ellipsoid(front[-1] + np.array([0, -0.004, -0.018]), (0.006, 0.004, 0.006)),
                     [M['gold']]), OUTLINE, 0.001)

zb = neck[2] - 0.085
near = bco[(np.abs(bco[:, 0] - neck[0]) < 0.015) & (np.abs(bco[:, 2] - zb) < 0.012) & torso_v]
yb = near[:, 1].min() if len(near) else neck[1] - 0.08
bx = neck[0]
frame = [(bx + 0.019 * math.sin(a), yb - 0.006, zb + 0.027 * math.cos(a)) for a in np.linspace(0, 2 * np.pi, 36, endpoint=False)]
add_outline(make_obj('BroochFrame', *sweep(frame, 0.003, 0.003, lambda p: np.array([p[0] - bx, 0, p[2] - zb]), M=8,
                                               closed_path=True)[:2], [M['gold']]), OUTLINE, 0.001)
gv, gf = ellipsoid((0, 0, 0), (1, 1, 1), nu=6, nv=2)
gv = gv * np.array([0.016, 0.008, 0.024]) + np.array([bx, yb - 0.007, zb])
gv[gv[:, 1] > yb - 0.007, 1] = yb - 0.004
add_outline(make_obj('BroochGem', gv, gf, [M['gem']], smooth=False, subsurf=0), OUTLINE, 0.001)
make_obj('BroochShine', *ellipsoid((bx - 0.005, yb - 0.0155, zb + 0.008), (0.003, 0.001, 0.005), nu=8, nv=4), [M['shine']], subsurf=0)
cords = []
for dx in (-0.004, 0.004):
    cp = spline([(bx + dx, yb - 0.004, zb - 0.026), (bx + dx * 1.5, yb - 0.003, zb - 0.08), (bx + dx * 2, yb + 0.002, zb - 0.15)], 12)
    cords.append(sweep(cp, 0.0013, 0.0013, lambda p: np.array([1.0, 0, 0]), M=6)[:3])
make_obj('BoloCords', *merge(cords)[:2], [M['gold']], subsurf=0)

# ------------------------------------------------------------ belt, big buckle, chain with charms
zs_t = np.linspace(hips[2] + 0.05, neck[2] - 0.25, 30)
widths = [ring_env(torso, z, 0.01).mean() for z in zs_t]
zbelt = zs_t[int(np.argmin(widths))]
benv = ring_env(torso, zbelt, 0.01) + 0.004
bring = np.array([(CX + r * math.sin(t), CY - r * math.cos(t), zbelt) for t, r in zip(TH, benv)])
add_outline(make_obj('Belt', *sweep(bring, 0.003, 0.016, lambda p: np.array([0, 0, 1.0]), M=8, closed_path=True)[:2],
                     [M['black']]), OUTLINE, 0.0012)
k_b = 6
fr = bring[k_b] + np.array([0, -0.004, 0])
sq = []
for a_, b_ in zip([(-1, -1), (1, -1), (1, 1), (-1, 1)], [(1, -1), (1, 1), (-1, 1), (-1, -1)]):
    for tt in np.linspace(0, 1, 6, endpoint=False):
        x, z = np.array(a_) + (np.array(b_) - a_) * tt
        sq.append(fr + np.array([0.024 * x, 0, 0.022 * z]))
add_outline(make_obj('Buckle', *sweep(sq, 0.004, 0.0025, lambda p: np.array([0, -1.0, 0]), M=6, closed_path=True)[:2],
                     [M['gold']], subsurf=0), OUTLINE, 0.001)
p1 = bring[18] + np.array([0, 0, -0.02])
beads = []
for i in range(26):
    tt = i / 25
    p = fr + np.array([0.024, 0, -0.01]) + (p1 - fr) * tt + np.array([0, 0, -0.11 * math.sin(math.pi * tt)])
    r_, th_ = polar(p[None])
    need = env_at(np.array([p[2]]), th_)[0] + 0.012
    if r_[0] < need:
        p[:2] = [CX + need * math.sin(th_[0]), CY - need * math.cos(th_[0])]
    beads.append(ellipsoid(p, (0.003,) * 3, nu=8, nv=6))
    if i in (9, 17):
        beads.append(ellipsoid(p + np.array([0, -0.004, -0.022]), (0.008, 0.003, 0.012), nu=10, nv=8))
make_obj('Chain', *merge(beads)[:2], [M['gold']], subsurf=0)
log('accessories done')

# ------------------------------------------------------------ hair vs coat: back fall over the coat, sides tucked
dg = bpy.context.evaluated_depsgraph_get()
cw = world_verts(coat, dg)
NZB = 40
zb_edges = np.linspace(cw[:, 2].min(), cw[:, 2].max(), NZB + 1)
rmax = np.zeros((NZB, NA))
rr, tt = polar(cw)
zi = np.clip(np.digitize(cw[:, 2], zb_edges) - 1, 0, NZB - 1)
ti = (tt / (2 * np.pi) * NA).astype(int) % NA
np.maximum.at(rmax, (zi, ti), rr)
for _ in range(2):
    rmax = np.maximum(rmax, np.maximum(np.roll(rmax, 1, 1), np.roll(rmax, -1, 1)))
hw = world_verts(hair, dg)
hr, ht = polar(hw)
inside = (hw[:, 2] > zb_edges[0]) & (hw[:, 2] < zb_edges[-1])
hz = np.clip(np.digitize(hw[:, 2], zb_edges) - 1, 0, NZB - 1)
hb = (ht / (2 * np.pi) * NA).astype(int) % NA
need = rmax[hz, hb] + 0.012
has = rmax[hz, hb] > 0
back = (ht > np.radians(130)) & (ht < np.radians(230))
push = inside & has & back & (hr < need)
tuck = inside & has & ~back & (hr > need - 0.03)
scale = np.where(push, need / np.maximum(hr, 1e-4), np.where(tuck, (need - 0.04) / np.maximum(hr, 1e-4), 1.0))
new = hw.copy()
new[:, 0] = CX + (hw[:, 0] - CX) * scale
new[:, 1] = CY + (hw[:, 1] - CY) * scale
# move rest-pose vertices by the same world delta (hair hangs from an unrotated part of the rig closely enough)
delta = new - hw
inv = np.array(hair.matrix_world.inverted())[:3, :3]
hco = np.empty(len(hair.data.vertices) * 3); hair.data.vertices.foreach_get('co', hco); hco = hco.reshape(-1, 3)
hco += delta @ inv.T
hair.data.vertices.foreach_set('co', hco.ravel()); hair.data.update()
log(f'hair: {int(push.sum())} pushed over coat, {int(tuck.sum())} tucked inside')

for ob in scene.objects:
    for md in getattr(ob, 'modifiers', []):
        if md.name == 'Outline':
            md.show_viewport = True
for ob in (p_torso, p_arm):
    bpy.data.objects.remove(ob)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_outfit.blend'))
log('saved')

# ------------------------------------------------------------ renders: reference match + turnaround
cam = scene.camera
cam.data.type = 'ORTHO'


def get_px(img):
    w, h = img.size
    p = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(p)
    return p.reshape(h, w, 4)


def shoot(path, tgt, az, el, scale, w, h, bg=1.0):
    scene.render.resolution_x, scene.render.resolution_y = w, h
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam.data.ortho_scale = scale
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    p = get_px(bpy.data.images.load(path))
    return p[..., :3] * p[..., 3:] + bg * (1 - p[..., 3:])


def save_sheet(rows, path):
    sheet = np.vstack(rows[::-1])
    sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
    img = bpy.data.images.new('sheet', sheet.shape[1], sheet.shape[0])
    img.pixels.foreach_set(sheet.ravel()); img.filepath_raw = path; img.file_format = 'PNG'; img.save()


ref = bpy.data.images.load(REF)
RW, RH = ref.size
head = bone_head('J_Bip_C_Head')
R = os.path.join(OUT, 'renders')
match = shoot(os.path.join(R, 'ref_match.png'), (head[0], head[1], head[2] - 0.30), -20, 4, 0.98, RW, RH)
save_sheet([np.hstack([get_px(ref)[..., :3], match])], os.path.join(R, 'ref_compare.png'))
top = max((o.matrix_world @ Vector(c)).z for o in scene.objects if o.type == 'MESH' and not o.hide_render for c in o.bound_box)
tiles = [shoot(os.path.join(R, f'turn_{az}.png'), (0, 0, top / 2), az, 3, top * 1.06, 400, 640, 0.92)
         for az in (0, -35, 90, 180)]
save_sheet([np.hstack(tiles)], os.path.join(R, 'turnaround.png'))
log('renders done')
