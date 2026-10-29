# Procedural SD anime character (silver hair, black uniform, white off-shoulder coat).
# Run: blender -b --factory-startup --python build_character.py -- <out_dir>
import bpy, math, os, sys, time
import numpy as np
from mathutils import Vector

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = argv[0] if argv else os.getcwd()
os.makedirs(os.path.join(OUT, "renders"), exist_ok=True)
os.makedirs(os.path.join(OUT, "textures"), exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# ---------------------------------------------------------------- proportions
C = np.array([0.0, 0.0, 1.30])   # head center
R = 0.30                          # head radius


# ---------------------------------------------------------------- materials
def lin(h):
    h = h.lstrip('#')
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)


def new_mat(name):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    m.node_tree.nodes.clear()
    return m, m.node_tree


def toon(name, base, shade, thr=0.18):
    m, nt = new_mat(name)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    emi = nt.nodes.new('ShaderNodeEmission')
    cr = ramp.color_ramp
    cr.interpolation = 'CONSTANT'
    cr.elements[0].position, cr.elements[0].color = 0.0, lin(shade)
    cr.elements[1].position, cr.elements[1].color = thr, lin(base)
    L = nt.links.new
    L(dif.outputs[0], s2r.inputs[0])
    L(s2r.outputs['Color'], ramp.inputs['Fac'])
    L(ramp.outputs['Color'], emi.inputs['Color'])
    L(emi.outputs[0], out.inputs['Surface'])
    m.diffuse_color = lin(base)
    return m


def hair_toon(name, top, low, top_sh, low_sh, thr=0.20, z0=0.35, z1=1.55):
    m, nt = new_mat(name)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    cr.interpolation = 'CONSTANT'
    cr.elements[0].position, cr.elements[0].color = 0.0, (0, 0, 0, 1)
    cr.elements[1].position, cr.elements[1].color = thr, (1, 1, 1, 1)
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    mr = nt.nodes.new('ShaderNodeMapRange')
    mr.inputs['From Min'].default_value, mr.inputs['From Max'].default_value = z0, z1
    lit = nt.nodes.new('ShaderNodeMix'); lit.data_type = 'RGBA'
    sh = nt.nodes.new('ShaderNodeMix'); sh.data_type = 'RGBA'
    fin = nt.nodes.new('ShaderNodeMix'); fin.data_type = 'RGBA'
    lit.inputs[6].default_value, lit.inputs[7].default_value = lin(low), lin(top)
    sh.inputs[6].default_value, sh.inputs[7].default_value = lin(low_sh), lin(top_sh)
    emi = nt.nodes.new('ShaderNodeEmission')
    L = nt.links.new
    L(dif.outputs[0], s2r.inputs[0]); L(s2r.outputs['Color'], ramp.inputs['Fac'])
    L(geo.outputs['Position'], sep.inputs[0]); L(sep.outputs['Z'], mr.inputs['Value'])
    L(mr.outputs['Result'], lit.inputs[0]); L(mr.outputs['Result'], sh.inputs[0])
    L(ramp.outputs['Color'], fin.inputs[0])
    L(sh.outputs[2], fin.inputs[6]); L(lit.outputs[2], fin.inputs[7])
    L(fin.outputs[2], emi.inputs['Color']); L(emi.outputs[0], out.inputs['Surface'])
    m.diffuse_color = lin(top)
    return m


def flat(name, col):
    m, nt = new_mat(name)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emi = nt.nodes.new('ShaderNodeEmission')
    emi.inputs['Color'].default_value = lin(col)
    nt.links.new(emi.outputs[0], out.inputs['Surface'])
    m.diffuse_color = lin(col)
    return m


def outline_mat(name, col):
    m = flat(name, col)
    m.use_backface_culling = True
    if hasattr(m, 'use_backface_culling_shadow'):
        m.use_backface_culling_shadow = True
    return m


M = dict(
    skin=toon('Skin', '#fff1eb', '#f3c6bc', thr=0.08),
    hair=hair_toon('Hair', '#f7f8fc', '#d6dcee', '#c3cae0', '#9ea8c8'),
    shirt=toon('Shirt', '#383843', '#202028'),
    skirt=toon('Skirt', '#3b3b46', '#202029'),
    coat=toon('Coat', '#f8f8fb', '#c8cadb'),
    lining=toon('Lining', '#5c60cc', '#3a3c96'),
    lining_dark=flat('LiningDark', '#2a2a5e'),
    gold=toon('Gold', '#d9b77a', '#8e7245'),
    gem=toon('Gem', '#4f8dff', '#1838b0', thr=0.30),
    belt=toon('Belt', '#26262d', '#141418'),
    tights=toon('Tights', '#2d2d36', '#18181f'),
    shoes=toon('Shoes', '#4a362e', '#281b16'),
    white=flat('GemShine', '#ffffff'),
)
OL = dict(
    body=outline_mat('OL_Body', '#3a2c35'),
    hair=outline_mat('OL_Hair', '#59607e'),
    cloth=outline_mat('OL_Cloth', '#1b1a22'),
    coat=outline_mat('OL_Coat', '#4c4e6c'),
)

# ---------------------------------------------------------------- mesh helpers
COLLS = {}


def coll(name):
    if name not in COLLS:
        c = bpy.data.collections.new(name)
        scene.collection.children.link(c)
        COLLS[name] = c
    return COLLS[name]


def newell(pts):
    n = np.zeros(3)
    for a, b in zip(pts, np.roll(pts, -1, 0)):
        n += np.array([(a[1] - b[1]) * (a[2] + b[2]), (a[2] - b[2]) * (a[0] + b[0]), (a[0] - b[0]) * (a[1] + b[1])])
    return n


def orient(V, F, center_of):
    """Flip faces whose normal points toward center_of(face_index)."""
    out = []
    for i, f in enumerate(F):
        pts = V[list(f)]
        if np.dot(newell(pts), pts.mean(0) - center_of(i)) < 0:
            f = tuple(f)[::-1]
        out.append(tuple(f))
    return out


def make_obj(name, V, F, mats, face_mats=None, smooth=True, cname='Body', subsurf=0):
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
    coll(cname).objects.link(ob)
    if subsurf:
        md = ob.modifiers.new('Subsurf', 'SUBSURF')
        md.levels = md.render_levels = subsurf
    return ob


def add_outline(ob, thickness, mat):
    n = len(ob.data.materials)
    for _ in range(n):
        ob.data.materials.append(mat)
    md = ob.modifiers.new('Outline', 'SOLIDIFY')
    md.thickness = thickness
    md.offset = 1.0
    md.use_flip_normals = True
    md.use_rim = False
    md.material_offset = n
    return ob


def merge(parts):
    V, F, FM, off = [], [], [], 0
    for p in parts:
        v, f = p[0], p[1]
        fm = p[2] if len(p) > 2 else [0] * len(f)
        V.append(v)
        F += [tuple(i + off for i in face) for face in f]
        FM += list(fm)
        off += len(v)
    return np.vstack(V), F, FM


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


def circle_prof(M):
    a = np.linspace(0, 2 * np.pi, M, endpoint=False)
    return np.cos(a), np.sin(a)


def sweep(path, w, t, ref, M=12, profile=None, closed_profile=True, caps=False,
          closed_path=False, cap_mat=0):
    """Sweep a 2D profile along path. u*w along binormal, v*t along normal (from ref)."""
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
    rings = []
    for i in range(n):
        s = i / (n - 1)
        u, v = profile(s) if profile else circle_prof(M)
        rings.append(P[i] + np.outer(u * w[i], Bn[i]) + np.outer(v * t[i], Nn[i]))
    rings = np.array(rings)
    Mp = rings.shape[1]
    V = rings.reshape(-1, 3)
    F = []
    K = Mp if closed_profile else Mp - 1
    for i in range(n if closed_path else n - 1):
        i2 = (i + 1) % n
        for k in range(K):
            k2 = (k + 1) % Mp
            F.append((i * Mp + k, i * Mp + k2, i2 * Mp + k2, i2 * Mp + k))
    F = np.array(F)
    a = V[F[:, 2]] - V[F[:, 0]]
    b = V[F[:, 3]] - V[F[:, 1]]
    nrm = np.cross(a, b)
    outv = V[F].mean(1) - P[F[:, 0] // Mp]
    if (np.einsum('ij,ij->i', nrm, outv) < 0).sum() > len(F) / 2:
        F = F[:, ::-1]
    F = [tuple(f) for f in F]
    FM = [0] * len(F)
    if caps and closed_profile and not closed_path:
        for idx, sign in ((0, -1), (n - 1, 1)):
            if w[idx] < 1e-5:
                continue
            f = tuple(idx * Mp + k for k in range(Mp))
            if np.dot(newell(V[list(f)]), sign * Tn[idx]) < 0:
                f = f[::-1]
            F.append(f)
            FM.append(cap_mat)
    return V, F, FM, rings


def uv_sphere(nu=48, nv=32):
    V = [(0, 0, -1)]
    for j in range(1, nv):
        el = -np.pi / 2 + np.pi * j / nv
        for i in range(nu):
            az = 2 * np.pi * i / nu
            V.append((np.cos(el) * np.sin(az), -np.cos(el) * np.cos(az), np.sin(el)))
    V.append((0, 0, 1))
    V = np.array(V)
    top = len(V) - 1

    def idx(j, i):
        return 1 + (j - 1) * nu + (i % nu)

    F = [(0, idx(1, i + 1), idx(1, i)) for i in range(nu)]
    for j in range(1, nv - 1):
        for i in range(nu):
            F.append((idx(j, i), idx(j, i + 1), idx(j + 1, i + 1), idx(j + 1, i)))
    F += [(idx(nv - 1, i), idx(nv - 1, i + 1), top) for i in range(nu)]
    F = orient(V, F, lambda i: np.zeros(3))
    return V, F


def ellipsoid(center, radii, nu=16, nv=10, basis=None):
    V, F = uv_sphere(nu, nv)
    V = V * np.asarray(radii)
    if basis is not None:
        V = V @ np.asarray(basis).T
    return V + np.asarray(center), F


def sph(az, el, r):
    a, e = math.radians(az), math.radians(el)
    return C + r * np.array([math.cos(e) * math.sin(a), -math.cos(e) * math.cos(a), math.sin(e)])


# ---------------------------------------------------------------- head
def head_deform(V):
    x, y, z = V[:, 0].copy(), V[:, 1].copy(), V[:, 2].copy()
    t = np.clip(-z, 0, 1)
    x *= 1 - 0.38 * t ** 1.6
    y = np.where(y > 0, y * (1 - 0.45 * t), y * (1 - 0.10 * t))
    y -= 0.30 * t ** 2
    return np.stack([x, y * 0.95, z], 1)


Vs, Fs = uv_sphere(48, 32)
head = make_obj('Head', C + R * head_deform(Vs), Fs, [M['skin']], subsurf=1)
add_outline(head, 0.004, OL['body'])

# ---------------------------------------------------------------- face decal
fx0, fx1, fz0, fz1 = -0.8, 0.8, -1.05, 0.45     # in head-radius units
TW, TH = 1024, 960
px = (fx1 - fx0) / TW
FX, FZ = np.meshgrid(fx0 + (np.arange(TW) + 0.5) * px, fz0 + (np.arange(TH) + 0.5) * px)
canvas = np.zeros((TH, TW, 4))


def sm(d):
    return np.clip(d / px + 0.5, 0, 1)


def over(alpha, col):
    a = np.clip(alpha, 0, 1)[..., None]
    col = np.broadcast_to(np.asarray(col, float), canvas[..., :3].shape)
    A = canvas[..., 3:]
    outA = a + A * (1 - a)
    canvas[..., :3] = (col * a + canvas[..., :3] * A * (1 - a)) / np.maximum(outA, 1e-6)
    canvas[..., 3:] = outA


def ell(cx, cz, rx, rz):
    r = np.sqrt(((FX - cx) / rx) ** 2 + ((FZ - cz) / rz) ** 2)
    return sm((1 - r) * min(rx, rz))


def lerp(a, b, t):
    return np.asarray(a) * (1 - t[..., None]) + np.asarray(b) * t[..., None]


def draw_eye(s):
    ex, ez, ew, eh = s * 0.36, -0.13, 0.165, 0.20
    u = (FX - ex) / ew * s
    v = (FZ - ez) / eh
    up = 0.82 - 0.25 * u ** 2 + 0.06 * u
    lo = -0.80 + 0.32 * u ** 2
    eye = sm((up - v) * eh) * sm((v - lo) * eh) * sm((1 - np.abs(u)) * ew)
    g = np.clip((v - (up - 0.45)) / 0.45, 0, 1)
    over(eye, lerp((1, 1, 1), (0.78, 0.80, 0.90), g))
    # iris
    r = np.sqrt((u / 0.64) ** 2 + ((v + 0.05) / 0.92) ** 2)
    iris = eye * sm((1 - r) * 0.64 * ew)
    gt = np.clip((v + 0.9) / 1.7, 0, 1)
    col = lerp((0.72, 0.78, 0.93), (0.25, 0.30, 0.48), gt)
    col *= (1 - 0.45 * np.clip((r - 0.80) / 0.2, 0, 1))[..., None]
    col *= (1 - 0.35 * np.clip((v - (up - 0.40)) / 0.40, 0, 1))[..., None]
    over(iris, col)
    rp = np.sqrt((u / 0.24) ** 2 + (v / 0.40) ** 2)
    over(iris * sm((1 - rp) * 0.24 * ew) * 0.9, (0.16, 0.17, 0.30))
    glow = iris * np.clip(1 - np.abs(r - 0.62) / 0.15, 0, 1) * np.clip(-(v + 0.2) / 0.3, 0, 1)
    over(glow * 0.6, (0.85, 0.90, 1.0))
    # highlights (same side for both eyes)
    over(iris * ell(ex - 0.045, ez + 0.07, 0.040, 0.048), (1, 1, 1))
    over(iris * ell(ex + 0.05, ez - 0.10, 0.018, 0.018), (1, 1, 1))
    # upper lash + outer flick
    th = 0.14 + 0.12 * np.clip(u, 0, 1)
    lash = sm((v - (up - 0.05)) * eh) * sm((up + th - v) * eh) * sm((1.12 - np.abs(u - 0.04)) * ew)
    uu = u - 1.0
    vt = 0.75 - uu / 0.3 * 0.35
    vb = 0.45 - uu / 0.3 * 0.05
    flick = sm(uu * ew) * sm((0.3 - uu) * ew) * sm((vt - v) * eh) * sm((v - vb) * eh)
    over(np.maximum(lash, flick), (0.18, 0.16, 0.22))
    # lower lash, lid crease
    ll = sm((v - (lo - 0.06)) * eh) * sm((lo - v) * eh) * np.clip((u + 0.1) / 0.3, 0, 1) * sm((0.95 - u) * ew)
    over(ll * 0.85, (0.42, 0.34, 0.40))
    crease = sm((v - (up + 0.28)) * eh) * sm((up + 0.32 - v) * eh) * sm((u + 0.4) * ew) * sm((0.9 - u) * ew)
    over(crease * 0.6, (0.70, 0.52, 0.52))


for s in (-1, 1):
    blush = np.exp(-(((FX - s * 0.43) / 0.13) ** 2 + ((FZ + 0.37) / 0.055) ** 2))
    over(blush * 0.35, (1.0, 0.62, 0.62))
    draw_eye(s)
for s in (-1, 1):
    bx = (FX - s * 0.36) * s
    bc = 0.27 + 0.10 * (1 - (bx / 0.16) ** 2) - 0.03 * bx / 0.16
    brow = sm(0.022 - np.abs(FZ - bc)) * sm(0.16 - np.abs(bx)) * np.clip((0.16 - bx) / 0.1, 0.4, 1)
    over(brow * 0.75, (0.62, 0.63, 0.74))
over(ell(0, -0.36, 0.012, 0.007) * 0.8, (0.85, 0.60, 0.55))      # nose
mouth = ell(0, -0.565, 0.07, 0.055) * sm(-0.535 - FZ)
over(ell(0, -0.565, 0.078, 0.063) * sm(-0.525 - FZ), (0.35, 0.12, 0.15))
over(mouth, (0.58, 0.22, 0.27))
over(mouth * ell(0, -0.605, 0.045, 0.028), (0.93, 0.56, 0.56))

face_img = bpy.data.images.new('FaceDecal', TW, TH, alpha=True)
face_img.pixels.foreach_set(canvas.astype(np.float32).ravel())
face_img.filepath_raw = os.path.join(OUT, 'textures', 'face.png')
face_img.file_format = 'PNG'
face_img.save()

fm, nt = new_mat('FaceDecal')
out = nt.nodes.new('ShaderNodeOutputMaterial')
tex = nt.nodes.new('ShaderNodeTexImage')
tex.image = face_img
tr = nt.nodes.new('ShaderNodeBsdfTransparent')
em = nt.nodes.new('ShaderNodeEmission')
mix = nt.nodes.new('ShaderNodeMixShader')
nt.links.new(tex.outputs['Color'], em.inputs['Color'])
nt.links.new(tex.outputs['Alpha'], mix.inputs[0])
nt.links.new(tr.outputs[0], mix.inputs[1])
nt.links.new(em.outputs[0], mix.inputs[2])
nt.links.new(mix.outputs[0], out.inputs['Surface'])

gx = np.linspace(fx0 * R, fx1 * R, 97)
gz = C[2] + np.linspace(fz0 * R, fz1 * R, 91)
GV = np.array([(x, -2 * R, z) for z in gz for x in gx])
GF = [(j * 97 + i, j * 97 + i + 1, (j + 1) * 97 + i + 1, (j + 1) * 97 + i) for j in range(90) for i in range(96)]
face = make_obj('FaceDecal', GV, GF, [fm], cname='Body')
uvl = face.data.uv_layers.new(name='UVMap')
lv = np.zeros(len(face.data.loops), np.int32)
face.data.loops.foreach_get('vertex_index', lv)
uv = np.stack([(GV[lv, 0] / R - fx0) / (fx1 - fx0), ((GV[lv, 2] - C[2]) / R - fz0) / (fz1 - fz0)], 1)
uvl.data.foreach_set('uv', uv.astype(np.float32).ravel())
sw = face.modifiers.new('Shrinkwrap', 'SHRINKWRAP')
sw.target = head
sw.wrap_method = 'PROJECT'
sw.use_project_y = True
sw.use_negative_direction = True
sw.use_positive_direction = True
sw.offset = 0.0015
face.visible_shadow = False

# ---------------------------------------------------------------- hair
rng = np.random.default_rng(7)


def hair_ref(p):
    return p - np.array([C[0], C[1], min(p[2], C[2])])


def strand(ctrl, width, thick, n=28, bend=0.6, ref=hair_ref, M=10):
    path = spline(ctrl, n)
    s = np.linspace(0, 1, n)
    w = width * (0.55 + 0.45 * np.minimum(1, s / 0.18)) * np.clip(1 - s ** 2.2, 0, 1) ** 0.9 + 0.0005
    t = thick * (0.6 + 0.4 * np.minimum(1, s / 0.18)) * np.clip(1 - s ** 2, 0, 1) ** 0.6 + 0.0005

    def prof(_):
        a = np.linspace(0, 2 * np.pi, M, endpoint=False)
        u = np.cos(a)
        return u, np.sin(a) + bend * (1 - u * u)

    V, F, FM, _ = sweep(path, w, t, ref, profile=prof)
    return V, F, FM


H = []
# bangs
for az in np.linspace(-62, 62, 11):
    a = abs(az)
    tip = 9 if a < 12 else (3 if a < 30 else (6 if a < 45 else -22))
    tip += rng.uniform(-2, 2)
    H.append(strand([sph(az * 0.25, 72, R * 1.0), sph(az * 0.7, 50, R * 1.09),
                     sph(az * 0.92, 22, R * 1.10), sph(az, tip, R * 1.04)], 0.040, 0.010))
# sidelocks
for s in (-1, 1):
    for j, az in enumerate((70, 82, 94)):
        drop = rng.uniform(-0.03, 0.03)
        H.append(strand([sph(s * az * 0.7, 55, R * 1.0), sph(s * az, 20, R * 1.12), sph(s * (az + 3), -25, R * 1.13),
                         (s * (0.19 + 0.02 * j), -0.10 - 0.015 * j, 0.93),
                         (s * (0.21 + 0.015 * j), -0.14 - 0.01 * j, 0.76),
                         (s * (0.20 + 0.02 * j), -0.15, 0.58 + drop)], 0.040, 0.011, n=36))
# back hair
for az in np.linspace(105, 255, 15):
    ar = math.radians(az)
    side = abs(math.cos(ar))
    tipz = 0.30 + 0.15 * (1 - side) * 0 + 0.15 * (1 - abs(math.sin(ar)) ** 0.0) + rng.uniform(-0.03, 0.03)
    tipz = 0.26 + 0.12 * abs(math.sin(ar)) ** 3 + rng.uniform(-0.03, 0.03)
    pts = [sph(az, 60, R * 1.0), sph(az, 25, R * 1.10), sph(az, -20, R * 1.12)]
    for z, rx, ry in ((1.02, 0.26, 0.20), (0.85, 0.28, 0.22), (0.62, 0.30, 0.245), (0.45, 0.33, 0.275)):
        wob = 0.012 * math.sin(z * 9 + az)
        pts.append((math.sin(ar) * (rx + wob), -math.cos(ar) * ry + 0.035, z))
    pts.append((math.sin(ar) * 0.335, -math.cos(ar) * 0.285 + 0.035, tipz))
    H.append(strand(pts, 0.048, 0.013, n=40))
# ahoge
H.append(strand([sph(10, 85, R * 1.0), C + (0.01, -0.02, R * 1.22), C + (0.04, -0.11, R * 1.20)],
                0.016, 0.006, n=16, ref=lambda p: np.array([0, 0.7, 0.7])))
hv, hf, _ = merge(H)
hair = make_obj('Hair', hv, hf, [M['hair']], cname='Hair', subsurf=1)
add_outline(hair, 0.0028, OL['hair'])
hair.visible_shadow = False

# hair cap
Vc, Fc = uv_sphere(48, 32)
az = np.degrees(np.arctan2(Vc[:, 0], -Vc[:, 1]))
el = np.degrees(np.arcsin(np.clip(Vc[:, 2], -1, 1)))
keep = (el > -55) & ~((np.abs(az) < 72) & (el < 48)) & ~((np.abs(az) < 100) & (el < -15))
Fc = [f for f in Fc if keep[list(f)].all()]
cap = make_obj('HairCap', C + R * 1.06 * head_deform(Vc), Fc, [M['hair']], cname='Hair', subsurf=1)
md = cap.modifiers.new('Thick', 'SOLIDIFY')
md.thickness = 0.008
md.offset = -1
add_outline(cap, 0.0028, OL['hair'])
cap.visible_shadow = False

# ---------------------------------------------------------------- body
FRONT = lambda p: np.array([0.0, -1.0, 0.0])


def vtube(zs, ws, ts, n=20, x=0.0, y=0.0, **kw):
    path = spline([(x, y, z) for z in zs], n)
    order = np.argsort(zs)
    w = np.interp(path[:, 2], np.asarray(zs)[order], np.asarray(ws)[order])
    t = np.interp(path[:, 2], np.asarray(zs)[order], np.asarray(ts)[order])
    return sweep(path, w, t, FRONT, **kw)


def limb(ctrl, radii, n=18, M=16, **kw):
    path = spline(ctrl, n)
    s = np.linspace(0, 1, n)
    r = np.interp(s, np.linspace(0, 1, len(radii)), radii)
    return sweep(path, r, r, FRONT, M=M, **kw)


def obj(name, part, mats, ol, cname='Clothes', thick=0.0035, subsurf=1, smooth=True):
    V, F, FM = part[0], part[1], part[2] if len(part) > 2 else None
    ob = make_obj(name, V, F, mats, FM, cname=cname, subsurf=subsurf, smooth=smooth)
    if ol is not None:
        add_outline(ob, thick, ol)
    return ob


obj('Neck', vtube([0.90, 1.08], [0.042, 0.042], [0.042, 0.042], n=4, y=0.005, M=16)[:3],
    [M['skin']], OL['body'], cname='Body')
obj('Shirt', vtube([0.60, 0.70, 0.80, 0.88, 0.93], [0.13, 0.112, 0.13, 0.155, 0.07],
                   [0.095, 0.083, 0.092, 0.092, 0.06], M=32, caps=True)[:3], [M['shirt']], OL['cloth'])
obj('Collar', vtube([0.925, 1.0], [0.056, 0.058], [0.054, 0.056], n=4, y=0.005, M=32)[:3],
    [M['shirt']], OL['cloth'])
ring = [(0.058 * math.cos(a), 0.005 + 0.056 * math.sin(a), 1.0) for a in np.linspace(0, 2 * np.pi, 40, endpoint=False)]
obj('CollarTrim', sweep(ring, 0.004, 0.004, lambda p: np.array([0, 0, 1.0]), M=8, closed_path=True)[:3],
    [M['gold']], None)
obj('CollarButton', ellipsoid((0, -0.058, 0.965), (0.007, 0.005, 0.007)), [M['gold']], OL['cloth'], thick=0.002)

# brooch + bolo strings
obj('BroochBase', ellipsoid((0, -0.097, 0.855), (0.028, 0.008, 0.038)), [M['gold']], OL['cloth'], thick=0.002)
obj('BroochGem', ellipsoid((0, -0.104, 0.855), (0.021, 0.008, 0.031), nu=8, nv=4), [M['gem']], OL['cloth'],
    thick=0.002, subsurf=0, smooth=False)
obj('BroochShine', ellipsoid((-0.006, -0.112, 0.866), (0.005, 0.002, 0.007), nu=8, nv=4), [M['white']], None, subsurf=0)
strings = [strand_like for strand_like in []]
bolo = [sweep(spline([(0, -0.060, 0.955), (0, -0.086, 0.92), (0, -0.098, 0.892)], 10), 0.0025, 0.0025,
              lambda p: np.array([1.0, 0, 0]), M=6)[:3]]
for s in (-1, 1):
    bolo.append(sweep(spline([(s * 0.006, -0.100, 0.82), (s * 0.009, -0.098, 0.78), (s * 0.010, -0.096, 0.74)], 8),
                      0.002, 0.002, lambda p: np.array([1.0, 0, 0]), M=6)[:3])
obj('BoloStrings', merge(bolo), [M['gold']], None)

# skirt (pleated)
def skirt_prof(s):
    a = np.linspace(0, 2 * np.pi, 108, endpoint=False)
    tri = 2 * np.abs((a * 18 / (2 * np.pi)) % 1 - 0.5) * 2 - 1
    r = 1 + (0.01 + 0.07 * s) * tri
    return np.cos(a) * r, np.sin(a) * r


sk = obj('Skirt', vtube([0.715, 0.58, 0.36], [0.122, 0.170, 0.225], [0.092, 0.140, 0.195], n=20,
                         profile=skirt_prof)[:3], [M['skirt']], OL['cloth'], subsurf=0)
md = sk.modifiers.new('Thick', 'SOLIDIFY')
md.thickness = 0.006
md.offset = -1
sk.modifiers.move(1, 0)

# belt + buckle + chain
obj('Belt', vtube([0.685, 0.715], [0.126, 0.126], [0.096, 0.096], n=4, M=40)[:3], [M['belt']], OL['cloth'])
sq = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)], float)
sq_path = []
for a, b in zip(sq, np.roll(sq, -1, 0)):
    for t in np.linspace(0, 1, 6, endpoint=False):
        sq_path.append(a + (b - a) * t)
sq_path = [(0.035 + 0.020 * x, -0.101, 0.700 + 0.016 * z) for x, z in sq_path]
obj('Buckle', sweep(sq_path, 0.0035, 0.0035, lambda p: np.array([0, -1.0, 0]), M=6, closed_path=True)[:3],
    [M['gold']], OL['cloth'], thick=0.0015, subsurf=0)


def skirt_r(z):
    return np.interp(z, [0.36, 0.58, 0.715], [0.225, 0.170, 0.122])


beads = []
p0, p1 = np.array([0.058, -0.10, 0.688]), np.array([0.13, -0.06, 0.672])
for i in range(16):
    t = i / 15
    p = p0 + (p1 - p0) * t
    p[2] -= 0.075 * math.sin(math.pi * t)
    d = math.hypot(p[0], p[1])
    need = skirt_r(p[2]) * 1.12 + 0.01
    if d < need:
        p[:2] *= need / d
    beads.append(ellipsoid(p, (0.0042, 0.0042, 0.0042), nu=8, nv=6))
beads.append(ellipsoid(p1 + (0.008, -0.008, -0.03), (0.012, 0.004, 0.014), nu=10, nv=8))
obj('Chain', merge(beads), [M['gold']], None, subsurf=0)

# legs + shoes
for s, nm in ((-1, 'R'), (1, 'L')):
    obj(f'Leg.{nm}', limb([(s * 0.06, 0, 0.64), (s * 0.065, 0, 0.36), (s * 0.06, 0.005, 0.08)],
                          [0.058, 0.050, 0.041, 0.045, 0.032]), [M['tights']], OL['cloth'], cname='Body')
    sv_, sf_ = ellipsoid((s * 0.062, -0.028, 0.040), (0.044, 0.080, 0.046), nu=24, nv=16)
    sv_[:, 2] = np.maximum(sv_[:, 2], 0.004)
    obj(f'Shoe.{nm}', (sv_, sf_), [M['shoes']], OL['cloth'], cname='Body')

# ---------------------------------------------------------------- coat
def coat_prof(s):
    g = math.radians(np.interp(s, [0, 1], [58, 30]))
    a = np.linspace(np.pi / 2 + g, np.pi / 2 + 2 * np.pi - g, 44)
    return np.cos(a), np.sin(a)


cz = [0.875, 0.80, 0.70, 0.52, 0.32]
cw = [0.262, 0.255, 0.245, 0.275, 0.32]
ct = [0.165, 0.17, 0.175, 0.215, 0.26]
cv, cf, cfm, crings = vtube(cz, cw, ct, n=24, y=0.01, profile=coat_prof, closed_profile=False)
coat = make_obj('Coat', cv, cf, [M['coat'], M['lining'], M['gold']], cname='Clothes', subsurf=1)
md = coat.modifiers.new('Thick', 'SOLIDIFY')
md.thickness = 0.012
md.offset = -1
md.material_offset = 1
md.material_offset_rim = 2
add_outline(coat, 0.0035, OL['coat'])

axis_out = lambda p: np.array([p[0], p[1] - 0.01, 0.0])
trims = [sweep(crings[:, 0], 0.010, 0.005, axis_out, M=8)[:3],
         sweep(crings[:, -1], 0.010, 0.005, axis_out, M=8)[:3],
         sweep(crings[-1], 0.010, 0.005, lambda p: np.array([0, 0, -1.0]), M=8)[:3]]
obj('CoatTrim', merge(trims), [M['gold']], OL['coat'], thick=0.002)
top = crings[0] + np.array([0, 0, 0.012])
obj('CoatCollar', sweep(top, 0.032, 0.026, lambda p: np.array([p[0], p[1] - 0.01, 0.6]), M=14, caps=True)[:3],
    [M['lining']], OL['coat'])

# sleeves (moe-sleeves: hands hidden)
for s, nm in ((-1, 'R'), (1, 'L')):
    ctrl = [(s * 0.20, 0.0, 0.88), (s * 0.25, 0.01, 0.75), (s * 0.28, 0.02, 0.60)]
    path = spline(ctrl, 16)
    sr = np.interp(np.linspace(0, 1, 16), [0, 0.5, 1], [0.075, 0.085, 0.097])
    sv = sweep(path, sr, sr * 0.95, lambda p: np.array([s, 0, 0.0]), M=20, caps=True, cap_mat=1)
    obj(f'Sleeve.{nm}', sv[:3], [M['coat'], M['lining_dark']], OL['coat'])
    T = path[-1] - path[-2]
    T /= np.linalg.norm(T)
    cuff_path = np.array([path[-4], path[-3], path[-2], path[-1], path[-1] + T * 0.008])
    cr = np.full(5, sr[-1] * 1.08)
    cv2 = sweep(cuff_path, cr, cr * 0.95, lambda p: np.array([s, 0, 0.0]), M=20)
    obj(f'Cuff.{nm}', cv2[:3], [M['lining']], OL['coat'], subsurf=0)
    # gold ring at cuff end
    end = cuff_path[-1]
    Bv = np.cross(T, np.array([s, 0, 0.0]))
    Bv /= np.linalg.norm(Bv)
    Nv = np.cross(Bv, T)
    rr = [end + cr[-1] * 1.0 * (math.cos(a) * Bv + 0.95 * math.sin(a) * Nv) for a in np.linspace(0, 2 * np.pi, 32, endpoint=False)]
    obj(f'CuffTrim.{nm}', sweep(rr, 0.005, 0.005, lambda p, e=end: p - e, M=8, closed_path=True)[:3],
        [M['gold']], OL['coat'], thick=0.0015)
    # two gem studs on outer side of the cuff
    for k, off in enumerate((0.03, 0.055)):
        c = path[-1] - T * off + Nv * 0 + np.array([s, 0, 0]) * (sr[-1] * 1.08 + 0.004)
        basis = np.array([[0, 0, 1], [0, 1, 0], [1, 0, 0]], float) if s > 0 else np.eye(3)
        obj(f'CuffGem.{nm}{k}', ellipsoid(c, (0.004, 0.011, 0.011), nu=4, nv=2), [M['gem']], OL['cloth'],
            thick=0.0015, subsurf=0, smooth=False)

# ---------------------------------------------------------------- scene / render
world = bpy.data.worlds.new('World')
scene.world = world
try:
    world.use_nodes = True
except Exception:
    pass
bg = world.node_tree.nodes.get('Background') or world.node_tree.nodes.new('ShaderNodeBackground')
bg.inputs[0].default_value = (0.06, 0.06, 0.07, 1)
bg.inputs[1].default_value = 1.0

sun_d = bpy.data.lights.new('Sun', 'SUN')
sun_d.energy = 3.0
sun_d.angle = math.radians(1.5)
sun = bpy.data.objects.new('Sun', sun_d)
scene.collection.objects.link(sun)
sun.rotation_euler = Vector((0.40, 1.0, -0.55)).normalized().to_track_quat('-Z', 'Y').to_euler()

cam_d = bpy.data.cameras.new('Cam')
cam_d.type = 'ORTHO'
cam = bpy.data.objects.new('Cam', cam_d)
scene.collection.objects.link(cam)
scene.camera = cam

for eng in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
    try:
        scene.render.engine = eng
        break
    except TypeError:
        pass
scene.eevee.taa_render_samples = 32
scene.view_settings.view_transform = 'Standard'
scene.render.film_transparent = True
scene.render.resolution_x, scene.render.resolution_y = 480, 600
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character.blend'))
print(f'[build] scene built in {time.time() - T0:.1f}s')

VIEWS = [
    ('front', 0, 4, (0, 0, 0.84), 1.80),
    ('three_quarter', 35, 8, (0, 0, 0.84), 1.80),
    ('side', 90, 2, (0, 0, 0.84), 1.80),
    ('back', 180, 6, (0, 0, 0.84), 1.80),
    ('face', 0, 3, (0, 0, 1.25), 0.85),
    ('face_34', -32, 8, (0, 0, 1.25), 0.85),
]
tiles = []
for name, az, el, tgt, scale in VIEWS:
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam_d.ortho_scale = scale
    path = os.path.join(OUT, 'renders', f'{name}.png')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(path)
    buf = np.empty(480 * 600 * 4, np.float32)
    im.pixels.foreach_get(buf)
    buf = buf.reshape(600, 480, 4)
    a_ = buf[..., 3:]
    tiles.append(buf[..., :3] * a_ + 0.90 * (1 - a_))
    print(f'[build] rendered {name} at {time.time() - T0:.1f}s')

rows = [np.hstack(tiles[3:6]), np.hstack(tiles[0:3])]   # bottom-up pixel order
sheet = np.vstack(rows)
sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
img = bpy.data.images.new('contact', sheet.shape[1], sheet.shape[0])
img.pixels.foreach_set(sheet.ravel())
img.filepath_raw = os.path.join(OUT, 'renders', 'contact.png')
img.file_format = 'PNG'
img.save()
print(f'[build] done in {time.time() - T0:.1f}s')

scene.render.resolution_x, scene.render.resolution_y = 1200, 1500
a, e = math.radians(28), math.radians(10)
d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
cam.location = Vector((0, 0, 0.84)) + d * 6
cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
cam_d.ortho_scale = 1.8
scene.render.film_transparent = False
bg.inputs[0].default_value = (0.75, 0.77, 0.82, 1)
bg.inputs[1].default_value = 0.08
scene.render.filepath = os.path.join(OUT, 'renders', 'beauty.png')
bpy.ops.render.render(write_still=True)
print(f'[build] beauty at {time.time() - T0:.1f}s')
