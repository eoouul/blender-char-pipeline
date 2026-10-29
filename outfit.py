# Stage 2: fit the reference outfit (off-shoulder white coat with purple lining + gold trim,
# moe sleeves with cuffs, gem brooch, belt + chain) onto a toonified VRoid base, then render.
# Run: blender -b --factory-startup --python outfit.py -- <base_toon.blend> <out_dir>
import bpy, math, os, re, sys, time
import numpy as np
from mathutils import Vector

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT = argv[0], argv[1]
os.makedirs(os.path.join(OUT, 'renders'), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
body = scene.objects['Body']
hair_objs = [o for o in scene.objects if o.type == 'MESH' and o.name.lower().startswith('hair')]


def bone_head(name, tail=False):
    pb = arm.pose.bones[name]
    return np.array(arm.matrix_world @ (pb.tail if tail else pb.head))


# ------------------------------------------------------------ materials
def lin(h):
    h = h.lstrip('#')
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)


def toon(name, base, shade, thr=0.12):
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    emi = nt.nodes.new('ShaderNodeEmission')
    cr = ramp.color_ramp
    cr.interpolation = 'CONSTANT'
    cr.elements[0].position, cr.elements[0].color = 0.0, lin(shade)
    cr.elements[1].position, cr.elements[1].color = thr, lin(base)
    nt.links.new(dif.outputs[0], s2r.inputs[0])
    nt.links.new(s2r.outputs['Color'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], emi.inputs['Color'])
    nt.links.new(emi.outputs[0], out.inputs['Surface'])
    m.diffuse_color = lin(base)
    m['toon_opaque'] = True
    return m


def flat(name, col):
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emi = nt.nodes.new('ShaderNodeEmission')
    emi.inputs['Color'].default_value = lin(col)
    nt.links.new(emi.outputs[0], out.inputs['Surface'])
    m['toon_opaque'] = True
    return m


M = dict(
    coat=toon('Coat', '#f7f7fb', '#c9c5dd', thr=0.06),
    lining=toon('CoatLining', '#5a5fd0', '#3b3995'),
    lining_dark=flat('SleeveInside', '#26245a'),
    gold=toon('Gold', '#dcbc7c', '#8c6d44', thr=0.2),
    gem=toon('Gem', '#4f8dff', '#1838b0', thr=0.3),
    shine=flat('GemShine', '#ffffff'),
    belt=toon('Belt', '#24242b', '#121216'),
)
OUTLINE = bpy.data.materials['Outline']


def make_obj(name, V, F, mats, face_mats=None, smooth=True, subsurf=1, outline=0.0018):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in V], [], [tuple(int(i) for i in f) for f in F])
    me.update()
    for m in mats:
        me.materials.append(m)
    if face_mats is not None:
        me.polygons.foreach_set('material_index', np.asarray(face_mats, np.int32))
    me.polygons.foreach_set('use_smooth', np.full(len(me.polygons), smooth, bool))
    me.update()
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    if subsurf:
        md = ob.modifiers.new('Subsurf', 'SUBSURF')
        md.levels = md.render_levels = subsurf
    return ob


def add_outline(ob, thickness=0.0018):
    n = len(ob.data.materials)
    for _ in range(n):
        ob.data.materials.append(OUTLINE)
    md = ob.modifiers.new('Outline', 'SOLIDIFY')
    md.thickness = thickness
    md.offset = 1
    md.use_flip_normals = True
    md.use_rim = False
    md.material_offset = n


def newell(pts):
    n = np.zeros(3)
    for a, b in zip(pts, np.roll(pts, -1, 0)):
        n += np.array([(a[1] - b[1]) * (a[2] + b[2]), (a[2] - b[2]) * (a[0] + b[0]), (a[0] - b[0]) * (a[1] + b[1])])
    return n


def spline(pts, n):
    pts = np.asarray(pts, float)
    P = np.vstack([2 * pts[0] - pts[1], pts, 2 * pts[-1] - pts[-2]])
    segs = len(pts) - 1
    out = []
    for i in range(n):
        x = i / (n - 1) * segs
        j = min(int(x), segs - 1)
        u = x - j
        p0, p1, p2, p3 = P[j], P[j + 1], P[j + 2], P[j + 3]
        out.append(0.5 * (2 * p1 + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u * u
                          + (-p0 + 3 * p1 - 3 * p2 + p3) * u ** 3))
    return np.array(out)


def sweep(path, w, t, ref, M=12, closed_path=False, caps=False, cap_mat=0):
    P = np.asarray(path, float)
    n = len(P)
    w = np.broadcast_to(np.asarray(w, float), (n,))
    t = np.broadcast_to(np.asarray(t, float), (n,))
    Tn = (np.roll(P, -1, 0) - np.roll(P, 1, 0)) if closed_path else np.gradient(P, axis=0)
    Tn = Tn / np.linalg.norm(Tn, axis=1, keepdims=True)
    Nn = np.array([ref(p) for p in P], float)
    Nn -= (Nn * Tn).sum(1, keepdims=True) * Tn
    Nn /= np.linalg.norm(Nn, axis=1, keepdims=True)
    Bn = np.cross(Tn, Nn)
    a = np.linspace(0, 2 * np.pi, M, endpoint=False)
    V = np.vstack([P[i] + np.outer(np.cos(a) * w[i], Bn[i]) + np.outer(np.sin(a) * t[i], Nn[i]) for i in range(n)])
    F = []
    for i in range(n if closed_path else n - 1):
        i2 = (i + 1) % n
        for k in range(M):
            k2 = (k + 1) % M
            F.append((i * M + k, i * M + k2, i2 * M + k2, i2 * M + k))
    F = np.array(F)
    nrm = np.cross(V[F[:, 2]] - V[F[:, 0]], V[F[:, 3]] - V[F[:, 1]])
    if (np.einsum('ij,ij->i', nrm, V[F].mean(1) - P[F[:, 0] // M]) < 0).sum() > len(F) / 2:
        F = F[:, ::-1]
    F = [tuple(f) for f in F]
    FM = [0] * len(F)
    if caps and not closed_path:
        for idx, sign in ((0, -1), (n - 1, 1)):
            f = tuple(idx * M + k for k in range(M))
            if np.dot(newell(V[list(f)]), sign * Tn[idx]) < 0:
                f = f[::-1]
            F.append(f)
            FM.append(cap_mat)
    return V, F, FM


def ellipsoid(center, radii, nu=16, nv=10):
    V = [(0, 0, -1)]
    for j in range(1, nv):
        el = -np.pi / 2 + np.pi * j / nv
        for i in range(nu):
            az = 2 * np.pi * i / nu
            V.append((np.cos(el) * np.sin(az), -np.cos(el) * np.cos(az), np.sin(el)))
    V.append((0, 0, 1))
    V = np.array(V)
    idx = lambda j, i: 1 + (j - 1) * nu + (i % nu)
    F = [(0, idx(1, i), idx(1, i + 1)) for i in range(nu)]
    F += [(idx(j, i), idx(j + 1, i), idx(j + 1, i + 1), idx(j, i + 1)) for j in range(1, nv - 1) for i in range(nu)]
    F += [(idx(nv - 1, i), top, idx(nv - 1, i + 1)) for i in range(nu) for top in [len(V) - 1]]
    F = [f if np.dot(newell(V[list(f)]), V[list(f)].mean(0)) > 0 else f[::-1] for f in F]
    return V * np.asarray(radii) + np.asarray(center), F


def merge(parts):
    V, F, FM, off = [], [], [], 0
    for p in parts:
        V.append(p[0])
        F += [tuple(i + off for i in f) for f in p[1]]
        FM += list(p[2]) if len(p) > 2 else [0] * len(p[1])
        off += len(p[0])
    return np.vstack(V), F, FM


# ------------------------------------------------------------ measure the posed body
for ob in scene.objects:
    for md in getattr(ob, 'modifiers', []):
        if md.name == 'Outline':
            md.show_viewport = False
dg = bpy.context.evaluated_depsgraph_get()


def eval_world(ob):
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    mw = np.array(ob.matrix_world)
    co = co @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    return co


bco = eval_world(body)
nb = len(body.data.vertices)
assert len(bco) == nb, 'modifier changed vertex count'
arm_w = np.zeros(nb)
arm_groups = {g.index for g in body.vertex_groups
              if re.search(r'UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little', g.name)}
for v in body.data.vertices:
    arm_w[v.index] = sum(g.weight for g in v.groups if g.group in arm_groups)
mat_of_vert = np.full(nb, -1)
for p in body.data.polygons:
    mat_of_vert[list(p.vertices)] = p.material_index
mname = [m.name for m in body.data.materials]
is_hair = np.isin(mat_of_vert, [i for i, n in enumerate(mname) if 'HAIR' in n])
is_bottom = np.isin(mat_of_vert, [i for i, n in enumerate(mname) if 'Bottoms' in n])
torso = bco[(arm_w < 0.3) & ~is_hair]

hips = bone_head('J_Bip_C_Hips')
neck = bone_head('J_Bip_C_Neck')
z_sh = bone_head('J_Bip_L_UpperArm')[2]
z_knee = bone_head('J_Bip_L_LowerLeg')[2]
skirt_top = bco[is_bottom][:, 2].max()
CX, CY = 0.0, hips[1]
print(f'[outfit] shoulder z={z_sh:.3f} knee z={z_knee:.3f} skirt top={skirt_top:.3f} hips y={CY:.3f}')

NA = 120
TH = np.linspace(0, 2 * np.pi, NA, endpoint=False)   # 0 = front (-Y), increasing toward +X


def polar(pts):
    dx, dy = pts[:, 0] - CX, pts[:, 1] - CY
    return np.hypot(dx, dy), np.mod(np.arctan2(dx, -dy), 2 * np.pi)


def ring_envelope(z, band=0.012):
    sel = torso[np.abs(torso[:, 2] - z) < band]
    r = np.full(NA, np.nan)
    if len(sel):
        d, th = polar(sel)
        b = (th / (2 * np.pi) * NA).astype(int) % NA
        for i in range(NA):
            m = b == i
            if m.any():
                r[i] = d[m].max()
    if np.isnan(r).all():
        return np.full(NA, 0.1)
    good = ~np.isnan(r)
    idx = np.arange(NA)
    r = np.interp(idx, np.concatenate([idx[good] - NA, idx[good], idx[good] + NA]), np.tile(r[good], 3))
    r = np.max([np.roll(r, k) for k in range(-3, 4)], axis=0)            # dilate
    ker = np.exp(-np.linspace(-2, 2, 9) ** 2)
    ker /= ker.sum()
    return np.array([np.dot(ker, np.roll(r, -k + 4)[:9]) for k in range(NA)])   # circular blur


# ------------------------------------------------------------ coat body
z_top = z_sh - 0.045
z_hem = z_knee + 0.03
NZ = 40
zs = np.linspace(z_top, z_hem, NZ)
R = np.zeros((NZ, NA))
prev = None
for i, z in enumerate(zs):
    env = ring_envelope(z) + 0.022
    r = env if prev is None else np.maximum(env, prev - 0.0015)
    R[i] = r
    prev = r
s_lin = (z_top - zs) / (z_top - z_hem)
R += (0.045 * s_lin ** 1.6)[:, None]                                      # hem flare
R[:, :] += (0.006 * np.cos(TH * 7) * s_lin[:, None] ** 1.5)              # broad folds (fine ones blotch the toon terminator)


def coat_r(theta, i):
    return np.interp(np.mod(theta, 2 * np.pi), np.append(TH, 2 * np.pi), np.append(R[i], R[i][0]))


GAP = np.radians(np.interp(s_lin, [0, 1], [62, 34]))
NARC = 72
cv = []
for i, z in enumerate(zs):
    th = np.linspace(GAP[i], 2 * np.pi - GAP[i], NARC)
    r = coat_r(th, i)
    cv.append(np.stack([CX + r * np.sin(th), CY - r * np.cos(th), np.full(NARC, z)], 1))
cv = np.array(cv)
CV = cv.reshape(-1, 3)
CF = [(i * NARC + k, (i + 1) * NARC + k, (i + 1) * NARC + k + 1, i * NARC + k + 1)
      for i in range(NZ - 1) for k in range(NARC - 1)]
coat = make_obj('Coat', CV, CF, [M['coat'], M['lining'], M['gold']])
md = coat.modifiers.new('Thick', 'SOLIDIFY')
md.thickness = 0.008
md.offset = -1
md.material_offset = 1
md.material_offset_rim = 2
add_outline(coat)

out_h = lambda p: np.array([p[0] - CX, p[1] - CY, 0.0])
trim = merge([sweep(cv[:, 0], 0.009, 0.004, out_h, M=8), sweep(cv[:, -1], 0.009, 0.004, out_h, M=8),
              sweep(cv[-1], 0.009, 0.004, lambda p: np.array([0, 0, -1.0]), M=8)])
add_outline(make_obj('CoatTrim', *trim[:2], [M['gold']]), 0.001)
collar = sweep(cv[0] + np.array([0, 0, 0.01]), 0.036, 0.03, lambda p: np.array([p[0] - CX, p[1] - CY, 0.8]),
               M=14, caps=True)
add_outline(make_obj('CoatCollar', collar[0], collar[1], [M['lining']]))

# ------------------------------------------------------------ sleeves along the posed arms
for side in ('L', 'R'):
    sgn = 1 if side == 'L' else -1
    sh = bone_head(f'J_Bip_{side}_UpperArm')
    el = bone_head(f'J_Bip_{side}_LowerArm')
    wr = bone_head(f'J_Bip_{side}_Hand')
    d = (wr - el) / np.linalg.norm(wr - el)
    start = sh + np.array([-sgn * 0.01, 0, -0.02])
    path = spline([start, (start + el) / 2, el, wr, wr + d * 0.13], 22)
    s = np.linspace(0, 1, len(path))
    rad = np.interp(s, [0, 0.4, 0.7, 1], [0.058, 0.064, 0.080, 0.100])
    outward = lambda p, sg=sgn: np.array([sg, 0, 0.0])
    sv = sweep(path, rad, rad * 0.93, outward, M=22, caps=True, cap_mat=1)
    so = make_obj(f'Sleeve.{side}', sv[0], sv[1], [M['coat'], M['lining_dark']], sv[2])
    add_outline(so)
    k0 = int(len(path) * 0.78)
    cuff = sweep(path[k0:], rad[k0:] * 1.07, rad[k0:] * 1.0, outward, M=22)
    add_outline(make_obj(f'Cuff.{side}', cuff[0], cuff[1], [M['lining']], subsurf=0))
    end, T = path[-1], (path[-1] - path[-2]) / np.linalg.norm(path[-1] - path[-2])
    B = np.cross(T, np.array([sgn, 0, 0.0])); B /= np.linalg.norm(B)
    N = np.cross(B, T)
    rr = [end + rad[-1] * 1.07 * (math.cos(a) * B + math.sin(a) * N) for a in np.linspace(0, 2 * np.pi, 40, endpoint=False)]
    ring = sweep(rr, 0.0045, 0.0045, lambda p, e=end: p - e, M=8, closed_path=True)
    add_outline(make_obj(f'CuffTrim.{side}', *ring[:2], [M['gold']]), 0.001)
    gems = []
    outv = np.array([sgn, 0, 0.0]) - np.dot([sgn, 0, 0.0], T) * T
    outv /= np.linalg.norm(outv)
    for off in (0.025, 0.05):
        c = end - T * off + outv * (rad[-1] * 1.07 + 0.002)
        gems.append(ellipsoid(c, (0.004 if sgn > 0 else 0.004, 0.009, 0.009), nu=4, nv=2))
    add_outline(make_obj(f'CuffGems.{side}', *merge(gems)[:2], [M['gem']], smooth=False, subsurf=0), 0.001)

# ------------------------------------------------------------ brooch at the collar front
zb = neck[2] - 0.075
near = bco[(np.abs(bco[:, 0]) < 0.015) & (np.abs(bco[:, 2] - zb) < 0.01) & ~is_hair]
yb = near[:, 1].min() if len(near) else neck[1] - 0.06
frame = [(0.016 * math.sin(a), yb - 0.006, zb + 0.023 * math.cos(a)) for a in np.linspace(0, 2 * np.pi, 32, endpoint=False)]
add_outline(make_obj('BroochFrame', *sweep(frame, 0.0026, 0.0026, lambda p: np.array([p[0], 0, p[2] - zb]), M=8,
                                               closed_path=True)[:2], [M['gold']]), 0.001)
gv, gf = ellipsoid((0, 0, 0), (1, 1, 1), nu=6, nv=2)
gv = gv * np.array([0.013, 0.007, 0.019]) + np.array([0, yb - 0.006, zb])
gv[np.abs(gv[:, 1] - (yb - 0.006)) > 0.006, 1] = yb - 0.013        # flatten the back half, raise the crown
add_outline(make_obj('BroochGem', gv, gf, [M['gem']], smooth=False, subsurf=0), 0.001)
make_obj('BroochShine', *ellipsoid((-0.004, yb - 0.0135, zb + 0.007), (0.0025, 0.001, 0.0045), nu=8, nv=4),
         [M['shine']], subsurf=0)
for sx in (-1, 1):
    cord = spline([(sx * 0.004, yb - 0.004, zb - 0.02), (sx * 0.006, yb - 0.002, zb - 0.06), (sx * 0.007, yb, zb - 0.10)], 10)
    make_obj(f'BoloCord.{sx}', *sweep(cord, 0.0014, 0.0014, lambda p: np.array([1.0, 0, 0]), M=6)[:2], [M['gold']], subsurf=0)

# ------------------------------------------------------------ belt + buckle + chain over the skirt waist
zbelt = skirt_top - 0.012
env = ring_envelope(zbelt, band=0.008) + 0.004
belt_ring = np.array([(CX + coat_like * math.sin(t), CY - coat_like * math.cos(t), zbelt) for t, coat_like in zip(TH, env)])
belt = sweep(belt_ring, 0.0035, 0.014, lambda p: np.array([0, 0, 1.0]), M=8, closed_path=True)
add_outline(make_obj('Belt', *belt[:2], [M['belt']]), 0.001)
fr = np.array([CX + env[3] * math.sin(TH[3]), CY - env[3] * math.cos(TH[3]), zbelt])
sq = []
for a, b in zip([(-1, -1), (1, -1), (1, 1), (-1, 1)], [(1, -1), (1, 1), (-1, 1), (-1, -1)]):
    for t in np.linspace(0, 1, 6, endpoint=False):
        x, z = np.array(a) + (np.array(b) - a) * t
        sq.append(fr + np.array([0.015 * x, -0.004, 0.012 * z]))
add_outline(make_obj('Buckle', *sweep(sq, 0.0028, 0.0028, lambda p: np.array([0, -1.0, 0]), M=6, closed_path=True)[:2],
                     [M['gold']], subsurf=0), 0.001)
k1 = 14
p1 = np.array([CX + env[k1] * math.sin(TH[k1]), CY - env[k1] * math.cos(TH[k1]), zbelt - 0.01])
beads = []
for i in range(22):
    t = i / 21
    p = fr + (p1 - fr) * t + np.array([0, 0, -0.09 * math.sin(math.pi * t)])
    r, th = polar(p[None])
    need = coat_r(th[0], 0) * 0 + ring_envelope(p[2], band=0.01)[int(th[0] / (2 * np.pi) * NA) % NA] + 0.006
    if r[0] < need:
        p[:2] = [CX + need * math.sin(th[0]), CY - need * math.cos(th[0])]
    beads.append(ellipsoid(p, (0.0032,) * 3, nu=8, nv=6))
make_obj('Chain', *merge(beads)[:2], [M['gold']], subsurf=0)

# ------------------------------------------------------------ keep long hair outside the coat
for ob in hair_objs + [body]:
    me = ob.data
    co = eval_world(ob)
    if ob is body:
        cand = np.where(is_hair)[0]
    else:
        cand = np.arange(len(co))
    pts = co[cand]
    inside = (pts[:, 2] < z_top + 0.02) & (pts[:, 2] > z_hem)
    if not inside.any():
        continue
    r, th = polar(pts)
    zi = np.clip(np.interp(pts[:, 2], zs[::-1], np.arange(NZ)[::-1]), 0, NZ - 1).round().astype(int)
    need = np.array([coat_r(t, i) for t, i in zip(th, zi)]) + 0.014
    gap = np.interp(zi, np.arange(NZ), GAP)
    # only the visible back fall goes over the coat; side strands stay hidden inside it
    in_back = (th > np.radians(135)) & (th < np.radians(225)) & (th > gap) & (th < 2 * np.pi - gap)
    in_coat = (th > gap) & (th < 2 * np.pi - gap)
    push = inside & in_back & (r < need)
    tuck_r = need - 0.014 - 0.02
    tuck = inside & in_coat & ~in_back & (r > tuck_r)
    if not (push.any() or tuck.any()):
        continue
    scale = np.where(push, need / np.maximum(r, 1e-4), np.where(tuck, tuck_r / np.maximum(r, 1e-4), 1.0))
    new = pts.copy()
    new[:, 0] = CX + (pts[:, 0] - CX) * scale
    new[:, 1] = CY + (pts[:, 1] - CY) * scale
    inv = np.array(ob.matrix_world.inverted())
    loc = new @ inv[:3, :3].T + inv[:3, 3]
    flat_co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', flat_co)
    flat_co = flat_co.reshape(-1, 3)
    delta = loc - flat_co[cand]
    flat_co[cand] = loc
    me.vertices.foreach_set('co', flat_co.ravel())
    if me.shape_keys:
        for kb in me.shape_keys.key_blocks:
            kc = np.empty(len(me.vertices) * 3); kb.data.foreach_get('co', kc); kc = kc.reshape(-1, 3)
            kc[cand] += delta
            kb.data.foreach_set('co', kc.ravel())
    me.update()
    print(f'[outfit] {ob.name}: {int(push.sum())} hair verts pushed out, {int(tuck.sum())} tucked in')

for ob in scene.objects:
    for md in getattr(ob, 'modifiers', []):
        if md.name == 'Outline':
            md.show_viewport = True

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_full.blend'))

# ------------------------------------------------------------ renders
cam = scene.camera
cam_d = cam.data
TW, TH_ = 480, 720
scene.render.resolution_x, scene.render.resolution_y = TW, TH_
top = max((o.matrix_world @ Vector(c)).z for o in scene.objects if o.type == 'MESH' for c in o.bound_box)
headc = bone_head('J_Bip_C_Head') + np.array([0, 0, 0.07])
mid = top * 0.5
VIEWS = [('front', 0, 3, (0, 0, mid), top * 1.08), ('three_quarter', 30, 6, (0, 0, mid), top * 1.08),
         ('side', 90, 2, (0, 0, mid), top * 1.08), ('back', 180, 4, (0, 0, mid), top * 1.08),
         ('upper', -25, 6, (0, 0, z_sh - 0.05), 0.85), ('face', 0, 2, tuple(headc), 0.42)]
tiles = []
for name, az, el, tgt, scale in VIEWS:
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam_d.ortho_scale = scale
    path = os.path.join(OUT, 'renders', f'full_{name}.png')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(path)
    buf = np.empty(TW * TH_ * 4, np.float32); im.pixels.foreach_get(buf); buf = buf.reshape(TH_, TW, 4)
    tiles.append(buf[..., :3] * buf[..., 3:] + 0.90 * (1 - buf[..., 3:]))
sheet = np.vstack([np.hstack(tiles[3:6]), np.hstack(tiles[0:3])])
sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
img = bpy.data.images.new('contact', sheet.shape[1], sheet.shape[0])
img.pixels.foreach_set(sheet.ravel())
img.filepath_raw = os.path.join(OUT, 'renders', 'full_contact.png'); img.file_format = 'PNG'; img.save()
print(f'[outfit] done in {time.time() - T0:.1f}s')

# ------------------------------------------------------------ hi-res beauty shot
BW, BH = 1200, 1800
scene.render.resolution_x, scene.render.resolution_y = BW, BH
a, e = math.radians(24), math.radians(7)
d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
cam.location = Vector((0, 0, mid)) + d * 6
cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
cam_d.ortho_scale = top * 1.06
path = os.path.join(OUT, 'renders', 'full_beauty_raw.png')
scene.render.filepath = path
bpy.ops.render.render(write_still=True)
im = bpy.data.images.load(path)
buf = np.empty(BW * BH * 4, np.float32); im.pixels.foreach_get(buf); buf = buf.reshape(BH, BW, 4)
yy = np.linspace(0, 1, BH)[:, None, None]
bgc = np.array([0.80, 0.82, 0.88]) * (1 - yy) + np.array([0.95, 0.95, 0.97]) * yy     # soft vertical gradient
rgb = buf[..., :3] * buf[..., 3:] + bgc * (1 - buf[..., 3:])
out = np.concatenate([rgb, np.ones((BH, BW, 1))], 2).astype(np.float32)
img = bpy.data.images.new('beauty', BW, BH)
img.pixels.foreach_set(out.ravel())
img.filepath_raw = os.path.join(OUT, 'renders', 'full_beauty.png'); img.file_format = 'PNG'; img.save()
os.remove(path)
print(f'[outfit] beauty at {time.time() - T0:.1f}s')
