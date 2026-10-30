# Restyle Lapine toward the silver_coat reference: long silver hair, blue-grey eyes, white coat with violet accents,
# black dress/shirt, no bunny ears, A-pose. Two-tone toon preview using the package's Color + ShadowColor textures.
# Run: blender -b --factory-startup --python lapine_style.py -- <fbx> <tex_dir> <out_dir> [hair_len=3.0] [arm=60]
import bpy, math, os, re, sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet, lin, toon as bk_toon, flat as bk_flat, make_obj, sweep, grid_faces, ellipsoid

a = sys.argv[sys.argv.index("--") + 1:]
FBX, TEX, OUT = a[0], a[1], a[2]
OPT = dict(x.split('=', 1) for x in a[3:] if '=' in x)
HAIR_LEN = float(OPT.get('hair_len', 3.0))
ARM = float(OPT.get('arm', 60))
HIDE = r'Outline|FakeShadow|BathTowel|Heel|Transparent|Ear_Mesh|Collar_Mesh'
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=FBX)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
for o in list(scene.objects):
    if o.type == 'MESH' and re.search(HIDE, o.name):
        bpy.data.objects.remove(o)
meshes = [o for o in scene.objects if o.type == 'MESH']


# ---------------------------------------------------------------- colour helpers (display-space numpy)
def to_srgb(c):
    return np.where(c > 0.0031308, 1.055 * np.power(np.clip(c, 0, None), 1 / 2.4) - 0.055, c * 12.92)


def to_lin(c):
    return np.where(c > 0.04045, np.power((c + 0.055) / 1.055, 2.4), c / 12.92)


def rgb2hsv(rgb):
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn + 1e-6
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    s = np.where(mx > 1e-4, (mx - mn) / (mx + 1e-6), 0)
    return h, s, mx


def hsv2rgb(h, s, v):
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    out = np.zeros(h.shape + (3,), np.float32)
    for k, (r, g, b) in enumerate([(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]):
        m = i == k
        out[m, 0], out[m, 1], out[m, 2] = r[m], g[m], b[m]
    return out


def recolor_image(img, fn):
    w, h = img.size
    px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(h, w, 4)
    srgb = px[..., :3].copy()                 # byte images expose display (sRGB) values directly
    hh, ss, vv = rgb2hsv(srgb)
    lum = srgb @ np.array([0.299, 0.587, 0.114])
    new = fn(srgb, hh, ss, vv, lum)
    out = bpy.data.images.new(img.name + '_re', w, h, alpha=True)
    out.pixels.foreach_set(np.concatenate([np.clip(new, 0, 1), px[..., 3:]], -1).astype(np.float32).ravel())
    out.pack()
    return out


def full(x, v):
    return np.full_like(x, v)


def hair_fn(srgb, h, s, v, lum):          # khaki -> silver, keep value structure, cool tint
    lo, hi = np.percentile(lum, 2), np.percentile(lum, 98)
    t = np.clip((lum - lo) / (hi - lo + 1e-6), 0, 1)
    return hsv2rgb(full(h, 0.63), full(s, 0.07), 0.62 + 0.38 * t)


def eye_fn(srgb, h, s, v, lum):           # yellow/olive irises -> blue-grey, leave skin, lines, whites alone
    iris = (h > 0.09) & (h < 0.28) & (s > 0.30)
    return np.where(iris[..., None], hsv2rgb(full(h, 0.62), np.clip(s * 0.55, 0, 0.45), v), srgb)


def coat_fn(srgb, h, s, v, lum):          # white cloth stays white; green/lime accents -> violet; red bits -> gold
    green = (h > 0.17) & (h < 0.45) & (s > 0.35)
    red = ((h > 0.93) | (h < 0.03)) & (s > 0.45)
    out = np.where(green[..., None], hsv2rgb(full(h, 0.665), np.clip(s * 0.7, 0.35, 0.7), np.clip(v * 0.8, 0.3, 0.85)), srgb)
    return np.where(red[..., None], hsv2rgb(full(h, 0.11), full(s, 0.45), np.clip(v * 1.05, 0, 0.9)), out)


def dark_fn(srgb, h, s, v, lum):          # white dress -> black shirt/skirt with the painted detail kept
    green = (h > 0.17) & (h < 0.45) & (s > 0.35)
    dark = hsv2rgb(full(h, 0.66), full(s, 0.10), 0.07 + 0.22 * np.power(np.clip(lum, 0, 1), 1.4))
    return np.where(green[..., None], hsv2rgb(full(h, 0.665), np.clip(s * 0.7, 0.35, 0.7), np.clip(v * 0.8, 0.3, 0.85)), dark)


RECOLOR = {'Hair': hair_fn, 'Face': eye_fn, 'Eff': eye_fn, 'Cloth': coat_fn, 'Other': dark_fn, 'Bunny': dark_fn}
img_cache = {}


def img(name):
    for p in (os.path.join(TEX, 'White', 'White_' + name + '.tga'), os.path.join(TEX, name + '.tga')):
        if os.path.exists(p):
            if p not in img_cache:
                im = bpy.data.images.load(p)
                kind = name.split('_')[0]
                img_cache[p] = recolor_image(im, RECOLOR[kind]) if kind in RECOLOR and 'Skin' not in name else im
            return img_cache[p]
    return None


def tex_for(mat_name):
    base = re.sub(r'_(Outline.*|Emission)$', '', mat_name)
    m = re.match(r'(Body|Bunny|Cloth|Face|Hair|Other|Eff)_M(?:_(Skin|Tights))?', base)
    if not m:
        return None, None
    suf = f'_{m.group(2)}' if m.group(2) else ''
    return img(f'{m.group(1)}_Tex_Color{suf}'), img(f'{m.group(1)}_Tex_ShadowColor{suf}')


def toon(mat):
    col, sh = tex_for(mat.name)
    nt = mat.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    if col is None:
        tr = nt.nodes.new('ShaderNodeBsdfTransparent'); nt.links.new(tr.outputs[0], out.inputs['Surface']); return
    L = nt.links.new
    tc = nt.nodes.new('ShaderNodeTexImage'); tc.image = col
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse'); s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB'); cr = ramp.color_ramp; cr.interpolation = 'EASE'
    cr.elements[0].position, cr.elements[0].color = 0.10, (0, 0, 0, 1)
    cr.elements[1].position, cr.elements[1].color = 0.16, (1, 1, 1, 1)
    mix = nt.nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'
    if sh is not None:
        ts = nt.nodes.new('ShaderNodeTexImage'); ts.image = sh; L(ts.outputs['Color'], mix.inputs[6])
    else:
        mul = nt.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1
        mul.inputs[7].default_value = (0.8, 0.8, 0.9, 1); L(tc.outputs['Color'], mul.inputs[6]); L(mul.outputs[2], mix.inputs[6])
    L(dif.outputs[0], s2r.inputs[0]); L(s2r.outputs['Color'], ramp.inputs['Fac'])
    L(ramp.outputs['Color'], mix.inputs[0]); L(tc.outputs['Color'], mix.inputs[7])
    emi = nt.nodes.new('ShaderNodeEmission'); L(mix.outputs[2], emi.inputs['Color'])
    trn = nt.nodes.new('ShaderNodeBsdfTransparent'); ms = nt.nodes.new('ShaderNodeMixShader')
    L(tc.outputs['Alpha'], ms.inputs[0]); L(trn.outputs[0], ms.inputs[1]); L(emi.outputs[0], ms.inputs[2])
    L(ms.outputs[0], out.inputs['Surface'])


for m in bpy.data.materials:
    if m.node_tree:
        toon(m)


# ---------------------------------------------------------------- pleated skirt look on the dress: knife-pleat shading below the waist
dress = bpy.data.objects.get('Dress_Mesh')
if dress is not None and OPT.get('pleats', '1') == '1':
    hips_z = (arm.matrix_world @ arm.pose.bones['Hips'].head).z
    for i, m in enumerate(dress.data.materials):
        if m is None or m.node_tree is None:
            continue
        nt_ = m.node_tree
        em = next((n for n in nt_.nodes if n.type == 'EMISSION'), None)
        if em is None or not em.inputs['Color'].is_linked:
            continue
        pm = m.copy(); pm.name = m.name + '_pleat'; dress.data.materials[i] = pm
        nt_ = pm.node_tree; em = next(n for n in nt_.nodes if n.type == 'EMISSION')
        src = em.inputs['Color'].links[0].from_socket
        L_ = nt_.links.new
        geo = nt_.nodes.new('ShaderNodeNewGeometry')
        sep = nt_.nodes.new('ShaderNodeSeparateXYZ'); L_(geo.outputs['Position'], sep.inputs[0])
        at = nt_.nodes.new('ShaderNodeMath'); at.operation = 'ARCTAN2'
        L_(sep.outputs['X'], at.inputs[0]); L_(sep.outputs['Y'], at.inputs[1])
        k = nt_.nodes.new('ShaderNodeMath'); k.operation = 'MULTIPLY'; k.inputs[1].default_value = 26 / (2 * math.pi)
        L_(at.outputs[0], k.inputs[0])
        fr = nt_.nodes.new('ShaderNodeMath'); fr.operation = 'FRACT'; L_(k.outputs[0], fr.inputs[0])
        # knife pleat: bright fold face, then a thin dark crease
        ramp = nt_.nodes.new('ShaderNodeValToRGB'); cr = ramp.color_ramp; cr.interpolation = 'EASE'
        cr.elements[0].position, cr.elements[0].color = 0.0, (0.55, 0.55, 0.62, 1)
        cr.elements[1].position, cr.elements[1].color = 0.12, (1.0, 1.0, 1.0, 1)
        e3 = cr.elements.new(0.80); e3.color = (0.92, 0.92, 0.96, 1)
        L_(fr.outputs[0], ramp.inputs['Fac'])
        below = nt_.nodes.new('ShaderNodeMapRange'); below.interpolation_type = 'SMOOTHSTEP'
        below.inputs['From Min'].default_value, below.inputs['From Max'].default_value = hips_z + 0.02, hips_z - 0.10
        L_(sep.outputs['Z'], below.inputs['Value'])
        mixf = nt_.nodes.new('ShaderNodeMix'); mixf.data_type = 'RGBA'
        mixf.inputs[6].default_value = (1, 1, 1, 1); L_(below.outputs['Result'], mixf.inputs[0]); L_(ramp.outputs['Color'], mixf.inputs[7])
        mul = nt_.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
        L_(src, mul.inputs[6]); L_(mixf.outputs[2], mul.inputs[7]); L_(mul.outputs[2], em.inputs['Color'])
    print('[style] pleat shading on dress')

# ---------------------------------------------------------------- long hair: stretch the bob below the jaw, keep it off the body
def world_co(o):
    mw = np.array(o.matrix_world)
    c = np.empty(len(o.data.vertices) * 3); o.data.vertices.foreach_get('co', c)
    return c.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3], mw


def deformed(o):
    saved = {m.name: m.show_viewport for m in o.modifiers}
    for m in o.modifiers:
        m.show_viewport = m.type == 'ARMATURE'
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = ev.to_mesh()
    c = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', c)
    mw = np.array(ev.matrix_world); ev.to_mesh_clear()
    for m in o.modifiers:
        m.show_viewport = saved[m.name]
    return c.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]


hair = bpy.data.objects.get('Hair_Mesh')
head = arm.matrix_world @ arm.pose.bones['Head'].head
if hair is not None and HAIR_LEN > 1.0:
    W, mw = world_co(hair)
    P = deformed(hair)                       # rest-pose world positions (armature at rest = identity deformation)
    torso = np.vstack([deformed(o) for o in meshes if o.name in ('UpperBody_Mesh', 'Jacket_Mesh', 'Sweater_Mesh', 'Dress_Mesh', 'Body_Mesh')])
    torso = torso[np.abs(torso[:, 0] - head.x) < 0.22]   # T-pose arms must not count as torso
    z_cut = head.z - 0.02                     # roughly the jaw line
    below = P[:, 2] < z_cut
    z_tip = head.z - HAIR_LEN * 0.18          # hair_len ~ how far below the head the tips reach (3.2 -> about waist)
    k = (z_cut - z_tip) / max(z_cut - P[below, 2].min(), 1e-3)
    # hair cards = connected components; clumps = neighbouring cards grouped by angle around the head
    ed = np.empty(len(hair.data.edges) * 2, np.int64); hair.data.edges.foreach_get('vertices', ed); ed = ed.reshape(-1, 2)
    import bmesh
    bm = bmesh.new(); bm.from_mesh(hair.data); uvl = bm.loops.layers.uv.active
    fpar = list(range(len(bm.faces)))
    def ffind(i):
        while fpar[i] != i:
            fpar[i] = fpar[fpar[i]]; i = fpar[i]
        return i
    for e in bm.edges:
        lf = e.link_loops
        if len(lf) != 2:
            continue
        l0, l1 = lf
        a0, b0 = l0[uvl].uv, l0.link_loop_next[uvl].uv
        a1, b1 = l1.link_loop_next[uvl].uv, l1[uvl].uv            # opposite winding
        if (a0 - a1).length < 1e-4 and (b0 - b1).length < 1e-4:
            r0, r1 = ffind(l0.face.index), ffind(l1.face.index)
            if r0 != r1:
                fpar[r0] = r1
    comp = np.zeros(len(P), np.int64)
    for f in bm.faces:
        c = ffind(f.index)
        for v in f.verts:
            comp[v.index] = c
    bm.free()
    rng = np.random.default_rng(int(OPT.get('seed', 5)))
    N_CLUMP = int(OPT.get('clumps', 16))
    card_ids = np.unique(comp[below])
    card_ang, card_tip = {}, {}
    for c in card_ids:
        idx = np.nonzero(comp == c)[0]
        lowest = idx[np.argmin(P[idx, 2])]
        card_tip[c] = lowest
        card_ang[c] = math.atan2(P[lowest, 0] - head.x, P[lowest, 1] - head.y)
    order = sorted(card_ids, key=lambda c: card_ang[c])
    clump_of = {c: int(i * N_CLUMP / max(len(order), 1)) for i, c in enumerate(order)}
    clump_len = rng.uniform(0.97, 1.03, N_CLUMP)
    newP = P.copy()
    TIP = float(OPT.get('tip_frac', 0.30))       # last 30% of each strand (the texture's alpha taper) is barely stretched
    for c in card_ids:
        m = np.nonzero(below & (comp == c))[0]
        if not len(m):
            continue
        d = z_cut - P[m, 2]
        dmax = max(d.max(), 1e-4)
        ang = card_ang[c]                          # 0 = straight back (+Y), +-pi = front
        hem = 1.0 - 0.10 * (1 - math.cos(ang)) / 2 # U-shaped hem: back centre longest
        ktot = k * hem * clump_len[clump_of[c]]
        kb = max((ktot - TIP * 1.15) / (1 - TIP), 1.0)
        u = d / dmax
        newd = np.where(u < 1 - TIP, u * kb, (1 - TIP) * kb + (u - (1 - TIP)) * 1.15) * dmax
        newP[m, 2] = z_cut - newd
    # tip convergence: in the lower part of each clump, pull strands toward the clump's centre line -> pointed V tips
    z_bottom = newP[below, 2].min()
    for cl in range(N_CLUMP):
        members = [c for c in card_ids if clump_of[c] == cl]
        if not members:
            continue
        m = below & np.isin(comp, members)
        cx_, cy_ = newP[m, 0].mean(), newP[m, 1].mean()
        zl = newP[m, 2].min()
        t = np.clip((z_cut - newP[m, 2]) / max(z_cut - zl, 1e-3), 0, 1)
        pull = (np.clip((t - 0.70) / 0.30, 0, 1) ** 2.0) * float(OPT.get('clump_pull', 0.25))
        newP[m, 0] += (cx_ - newP[m, 0]) * pull
        newP[m, 1] += (cy_ - newP[m, 1]) * pull
    for c in card_ids:
        m = np.nonzero(below & (comp == c))[0]
        if len(m) < 4:
            continue
        zt, zb = newP[m, 2].max(), newP[m, 2].min()
        t = np.clip((zt - newP[m, 2]) / max(zt - zb, 1e-4), 0, 1)
        taper = np.clip((t - 0.80) / 0.20, 0, 1) ** 2.0 * float(OPT.get('taper', 0.2))
        order_z = np.argsort(newP[m, 2])
        # centre line: running mean of x,y over nearby heights
        zs = newP[m, 2]
        for j in range(len(m)):
            near = np.abs(zs - zs[j]) < 0.01
            cxs, cys = newP[m[near], 0].mean(), newP[m[near], 1].mean()
            newP[m[j], 0] += (cxs - newP[m[j], 0]) * taper[j]
            newP[m[j], 1] += (cys - newP[m[j], 1]) * taper[j]
    WIDEN = float(OPT.get('widen', 1.9))
    for c in card_ids:
        m = np.nonzero(below & (comp == c))[0]
        if len(m) < 4:
            continue
        zs = newP[m, 2]
        zt, zb = zs.max(), zs.min()
        t = np.clip((zt - zs) / max(zt - zb, 1e-4), 0, 1)
        f = 1 + (WIDEN - 1) * np.clip(t / 0.25, 0, 1) * (1 - np.clip((t - 0.85) / 0.15, 0, 1))
        for j in range(len(m)):
            near = np.abs(zs - zs[j]) < 0.01
            cxs, cys = newP[m[near], 0].mean(), newP[m[near], 1].mean()
            newP[m[j], 0] = cxs + (newP[m[j], 0] - cxs) * f[j]
            newP[m[j], 1] = cys + (newP[m[j], 1] - cys) * f[j]
    # smooth the stretched region along the mesh (removes shard-like kinks), keeping z
    deg = np.bincount(ed.ravel(), minlength=len(P)).astype(float)
    for _ in range(int(OPT.get('smooth', 16))):
        acc = np.zeros_like(newP)
        np.add.at(acc, ed[:, 0], newP[ed[:, 1]]); np.add.at(acc, ed[:, 1], newP[ed[:, 0]])
        avg = acc / np.maximum(deg, 1)[:, None]
        w = (below * np.clip((z_cut - newP[:, 2]) / 0.15, 0, 1) * 0.5)[:, None]
        newP[:, :2] = newP[:, :2] * (1 - w) + avg[:, :2] * w
        wz = w * 0.5                       # a little z smoothing too, so tip facets don't fold
        newP[:, 2:] = newP[:, 2:] * (1 - wz) + avg[:, 2:] * wz
    print(f'[style] hair: {len(card_ids)} cards in {N_CLUMP} clumps')
    # drape: hair falls in front of or behind the body (decided by where the strand starts), clearing the surface in Y
    cx, cy = head.x, head.y
    for i in np.nonzero(below)[0]:
        x, y, z = newP[i]
        band = torso[(np.abs(torso[:, 2] - z) < 0.015) & (np.abs(torso[:, 0] - x) < 0.02)]
        if not len(band):
            continue
        behind = P[i, 1] > cy - 0.005            # +Y is the back
        if behind:
            newP[i, 1] = max(y, band[:, 1].max() + 0.012)
        else:
            newP[i, 1] = min(y, band[:, 1].min() - 0.012)
    delta = newP - P
    co = np.empty(len(hair.data.vertices) * 3); hair.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    # rest-pose deformation is one affine map (mesh data may be cm/Y-up under a scaled armature): fit it, invert it
    X = np.hstack([co, np.ones((len(co), 1))])
    A, *_ = np.linalg.lstsq(X, P, rcond=None)          # P ~= X @ A
    lin_part = A[:3, :]
    inv = np.linalg.inv(lin_part)
    co += delta @ inv
    hair.data.vertices.foreach_set('co', co.ravel()); hair.data.update()
    if hair.data.shape_keys:
        for kb in hair.data.shape_keys.key_blocks:
            kc = np.empty(len(hair.data.vertices) * 3); kb.data.foreach_get('co', kc); kc = kc.reshape(-1, 3)
            kb.data.foreach_set('co', (kc + delta @ inv).ravel())
    print(f'[style] hair lengthened x{HAIR_LEN}: {int(below.sum())} verts')

# ---------------------------------------------------------------- back-of-head volume: puff the bob out a little behind the crown
VOL = float(OPT.get('volume', 0.06))
if hair is not None and VOL > 0:
    Hv = deformed(hair)
    hc = np.array(arm.matrix_world @ arm.pose.bones['Head'].head)
    rel = Hv - hc
    back = np.clip(rel[:, 1] / 0.08, 0, 1)                         # 0 at the face side, 1 well behind
    band = np.exp(-((rel[:, 2] - 0.06) / 0.07) ** 2)                # strongest a bit above the head bone
    k = 1 + VOL * back * band
    newH = Hv.copy()
    newH[:, 0] = hc[0] + rel[:, 0] * (1 + 0.5 * (k - 1))
    newH[:, 1] = hc[1] + rel[:, 1] * k
    newH[:, 2] = hc[2] + rel[:, 2] * (1 + 0.3 * (k - 1))
    co = np.empty(len(hair.data.vertices) * 3); hair.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    X = np.hstack([co, np.ones((len(co), 1))]); A, *_ = np.linalg.lstsq(X, Hv, rcond=None); Minv = np.linalg.inv(A[:3, :])
    d = (newH - Hv) @ Minv
    hair.data.vertices.foreach_set('co', (co + d).ravel()); hair.data.update()
    if hair.data.shape_keys:
        for kb in hair.data.shape_keys.key_blocks:
            kc = np.empty(len(hair.data.vertices) * 3); kb.data.foreach_get('co', kc)
            kb.data.foreach_set('co', (kc.reshape(-1, 3) + d).ravel())
    print(f'[style] crown volume +{VOL:.0%}')

# ---------------------------------------------------------------- blunt bangs: trim the front fringe so it ends just above the eyes
if hair is not None and OPT.get('blunt', '1') == '1':
    Hb = deformed(hair)
    hc = np.array(arm.matrix_world @ arm.pose.bones['Head'].head)
    eye_b = arm.pose.bones.get('LeftEye') or arm.pose.bones.get('Head')
    eye_z = (arm.matrix_world @ eye_b.head).z
    cut = eye_z + float(OPT.get('bang_gap', 0.012))
    rel = Hb - hc
    front = (rel[:, 1] < -0.045) & (np.abs(rel[:, 0]) < 0.095)        # the fringe in front of the face
    below = front & (Hb[:, 2] < cut)
    newB = Hb.copy()
    # full trim in the middle, fading out toward the temples so no folded flaps show at the sides
    wx = np.clip((0.095 - np.abs(rel[:, 0])) / 0.035, 0, 1) ** 1.5
    target = cut - (cut - Hb[:, 2]) * 0.08                             # fold the hanging part up into a short blunt edge
    newB[below, 2] = Hb[below, 2] + (target[below] - Hb[below, 2]) * wx[below]
    co = np.empty(len(hair.data.vertices) * 3); hair.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    X = np.hstack([co, np.ones((len(co), 1))]); A, *_ = np.linalg.lstsq(X, Hb, rcond=None); Minv = np.linalg.inv(A[:3, :])
    d = (newB - Hb) @ Minv
    hair.data.vertices.foreach_set('co', (co + d).ravel()); hair.data.update()
    if hair.data.shape_keys:
        for kb in hair.data.shape_keys.key_blocks:
            kc = np.empty(len(hair.data.vertices) * 3); kb.data.foreach_get('co', kc)
            kb.data.foreach_set('co', (kc.reshape(-1, 3) + d).ravel())
    print(f'[style] blunt bangs: {int(below.sum())} verts trimmed above the eyes')

# ---------------------------------------------------------------- hidden chest skin (body + bodysuit) under the closed top -> black
if OPT.get('cover_skin', '1') == '1':
    neck_z = (arm.matrix_world @ arm.pose.bones['Neck'].head).z
    hips_z = (arm.matrix_world @ arm.pose.bones['Hips'].head).z
    blk_skin = bk_toon('HiddenSkinDark', '#1d1d24', '#111116')
    tot = 0
    for on in ('Body_Mesh', 'UpperBody_Mesh'):
        ob_ = bpy.data.objects.get(on)
        if ob_ is None:
            continue
        D = deformed(ob_)
        if np.abs(D).max() > 5:                      # raw FBX space (cm, Y-up)
            D = np.stack([D[:, 0], D[:, 2], D[:, 1]], 1) * 0.01
        names = [m.name if m else '' for m in ob_.data.materials]
        skin = {i for i, n in enumerate(names) if n.startswith('Body_M')}
        ob_.data.materials.append(blk_skin); bi = len(ob_.data.materials) - 1
        for poly in ob_.data.polygons:
            if poly.material_index in skin:
                pc = D[list(poly.vertices)].mean(0)
                if hips_z < pc[2] < neck_z - 0.06 and abs(pc[0]) < 0.17:
                    poly.material_index = bi; tot += 1
    print(f'[style] hidden chest skin faces darkened: {tot}')

# ---------------------------------------------------------------- long coat: extend the cropped jacket's torso panels to below the knee
def affine_inv(o, P):
    co = np.empty(len(o.data.vertices) * 3); o.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    X = np.hstack([co, np.ones((len(co), 1))]); A, *_ = np.linalg.lstsq(X, P, rcond=None)
    return co, np.linalg.inv(A[:3, :])


jacket = bpy.data.objects.get('Jacket_Mesh')
COAT_HEM = float(OPT.get('coat_hem', 0))          # world z of the coat hem (0 = keep the cropped jacket)
if jacket is not None and COAT_HEM > 0:
    J = deformed(jacket)
    gn = {g.index: g.name for g in jacket.vertex_groups}
    armw = np.array([sum(g.weight for g in v.groups if re.search(r'Arm|Hand|Shoulder|Elbow', gn[g.group])) for v in jacket.data.vertices])
    # main panels = big connected pieces near the body axis (straps/strings and T-posed sleeves excluded)
    ed = np.empty(len(jacket.data.edges) * 2, np.int64); jacket.data.edges.foreach_get('vertices', ed); ed = ed.reshape(-1, 2)
    par = np.arange(len(J))
    def jf(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    for u, v in ed:
        a_, b_ = jf(u), jf(v)
        if a_ != b_:
            par[a_] = b_
    comp = np.array([jf(i) for i in range(len(J))])
    sizes = np.bincount(comp, minlength=len(J))
    torso_v = (sizes[comp] >= 150) & (np.abs(J[:, 0]) < 0.21)
    z_hem0 = J[torso_v, 2].min()
    z0 = z_hem0 + 0.20                                 # everything below this line is stretched
    env_src = [deformed(o) for o in meshes if o.name in ('Dress_Mesh', 'Legs_Skin_Mesh', 'Sweater_Mesh', 'Belt_Mesh')]
    # some pieces evaluate in raw FBX space (cm, Y-up, -Z forward): convert those to metres, Z-up, -Y forward
    env_pts = np.vstack([e if np.abs(e).max() < 5 else np.stack([e[:, 0], e[:, 2], e[:, 1]], 1) * 0.01 for e in env_src])
    cx, cy = 0.0, float(np.median(J[torso_v, 1]))
    newJ = J.copy()
    m = torso_v & (J[:, 2] < z0)
    t = (z0 - J[m, 2]) / max(z0 - z_hem0, 1e-4)        # 0 at z0, 1 at the old hem
    newJ[m, 2] = z0 - t * (z0 - COAT_HEM)
    for i in np.nonzero(m)[0]:
        x, y, z = newJ[i]
        dx, dy = x - cx, y - cy
        r = math.hypot(dx, dy) + 1e-6
        ang = math.atan2(dy, dx)
        band = env_pts[np.abs(env_pts[:, 2] - z) < 0.02]
        need = 0.0
        if len(band):
            ba = np.arctan2(band[:, 1] - cy, band[:, 0] - cx)
            near = np.abs((ba - ang + np.pi) % (2 * np.pi) - np.pi) < 0.25
            if near.any():
                need = np.hypot(band[near, 0] - cx, band[near, 1] - cy).max() + 0.025
        tt = (z0 - z) / max(z0 - COAT_HEM, 1e-4)
        target = max(r * (1 + 0.18 * tt), need)
        newJ[i, 0], newJ[i, 1] = cx + dx / r * target, cy + dy / r * target
    co, Minv = affine_inv(jacket, J)
    jacket.data.vertices.foreach_set('co', (co + (newJ - J) @ Minv).ravel()); jacket.data.update()
    if jacket.data.shape_keys:
        for kb in jacket.data.shape_keys.key_blocks:
            kc = np.empty(len(jacket.data.vertices) * 3); kb.data.foreach_get('co', kc)
            kb.data.foreach_set('co', (kc.reshape(-1, 3) + (newJ - J) @ Minv).ravel())
    chk = deformed(jacket)
    print('[style] coat debug: torso verts', int(torso_v.sum()), 'below z0', int(m.sum()),
          'z hist before', np.histogram(J[torso_v, 2], bins=6)[0].tolist(), np.histogram(J[torso_v, 2], bins=6)[1].round(2).tolist(),
          'after <1.0:', int((chk[torso_v, 2] < 1.0).sum()), 'comp sizes', sorted(np.unique(sizes[comp[torso_v]]).tolist())[-6:])
    print(f'[style] coat: hem {z_hem0:.3f} -> {COAT_HEM:.2f}, {int(m.sum())} verts, env {len(env_pts)} pts; '
          f'after: z min {chk[:, 2].min():.3f}, max err {np.abs(chk - newJ).max():.4f}')

# ---------------------------------------------------------------- coat skirt: new geometry hung from the jacket's hem ring
COAT2 = float(OPT.get('coat2_hem', 0.42))
if jacket is not None and COAT2 > 0:
    J = deformed(jacket)
    hipz = (arm.matrix_world @ arm.pose.bones['Hips'].head).z
    mainp = (np.abs(J[:, 0]) < 0.21) & (J[:, 2] > hipz - 0.05)
    cy0 = float(np.median(J[mainp, 1]))
    NA = 72
    TH = np.linspace(0, 2 * np.pi, NA, endpoint=False)        # 0 = back (+Y), pi = front
    ang = np.mod(np.arctan2(J[:, 0], J[:, 1] - cy0), 2 * np.pi)
    b = (ang / (2 * np.pi) * NA).astype(int) % NA
    ring_z = np.full(NA, np.nan); ring_r = np.full(NA, np.nan)
    for i in range(NA):
        sel = np.nonzero(mainp & (b == i))[0]
        if len(sel) < 3:
            continue
        lo = sel[np.argsort(J[sel, 2])[:3]]
        ring_z[i] = J[lo, 2].mean()
        ring_r[i] = np.hypot(J[lo, 0], J[lo, 1] - cy0).mean()
    good = ~np.isnan(ring_z)
    idx = np.arange(NA)
    def fill(v):
        return np.interp(idx, np.concatenate([idx[good] - NA, idx[good], idx[good] + NA]), np.tile(v[good], 3))
    ring_z, ring_r = fill(ring_z), fill(ring_r)
    def circ_smooth(v, k=7):
        ker = np.ones(k) / k
        return np.array([np.dot(ker, np.roll(v, k // 2 - i)[:k]) for i in range(NA)])
    ring_z = circ_smooth(np.minimum(ring_z, np.percentile(ring_z, 60)), 9)   # one clean hem line, no spikes
    ring_r = circ_smooth(ring_r, 9)
    # open front: drop the front 70 degrees
    keep = np.abs(TH - np.pi) > np.radians(35)
    th = TH[keep]; rz = ring_z[keep]; rr = ring_r[keep]
    order = np.argsort(np.mod(th - np.pi - np.radians(35), 2 * np.pi))
    th, rz, rr = th[order], rz[order], rr[order]
    env_src = [deformed(o) for o in meshes if o.name in ('Dress_Mesh', 'Legs_Skin_Mesh', 'Sweater_Mesh', 'Belt_Mesh')]
    env_pts = np.vstack([e if np.abs(e).max() < 5 else np.stack([e[:, 0], e[:, 2], e[:, 1]], 1) * 0.01 for e in env_src])
    NZ = 26
    rows = []
    for k in range(NZ):
        f = k / (NZ - 1)
        ztop = rz + 0.035                                   # tuck the coat's top edge up under the jacket hem
        z = ztop + (COAT2 - ztop) * f
        r = rr * (0.96 + 0.26 * f ** 1.3)
        r_base = r.copy()
        for j in range(len(th)):
            band = env_pts[np.abs(env_pts[:, 2] - z[j]) < 0.02]
            if len(band):
                ba = np.mod(np.arctan2(band[:, 0], band[:, 1] - cy0), 2 * np.pi)
                near = np.abs((ba - th[j] + np.pi) % (2 * np.pi) - np.pi) < 0.2
                if near.any():
                    r[j] = max(r[j], np.hypot(band[near, 0], band[near, 1] - cy0).max() + 0.035)
        ease = min(1.0, f / 0.25)                           # envelope push fades in -> no step at the waist seam
        r = r_base + (r - r_base) * ease
        r = np.convolve(np.pad(r, 3, mode='edge'), np.ones(7) / 7, mode='valid')   # smooth around
        if rows:
            prev_r = np.hypot(rows[-1][:, 0], rows[-1][:, 1] - cy0)
            r = np.maximum(r, prev_r)                  # never narrower than the row above (A-line)
        fold = 0.6 * np.sin(th * 7 + 0.4) + 0.4 * np.sin(th * 12 + 1.7)
        r = r + 0.016 * fold * f ** 1.2               # irregular vertical folds, deeper toward the hem
        rows.append(np.stack([r * np.sin(th), cy0 + r * np.cos(th), z - 0.004], 1))
    G = np.array(rows)
    cw = bk_toon('CoatWhite', '#f6f6fa', '#c5c7da', thr=0.12)
    cl = bk_toon('CoatLining', '#5b5fcf', '#3c3a98')
    gd = bk_toon('CoatGold', '#d6b97f', '#8a6c46', thr=0.2)
    GF = grid_faces(NZ, len(th))
    Gv = G.reshape(-1, 3)
    f0 = GF[len(GF) // 2]
    n0 = np.cross(Gv[f0[1]] - Gv[f0[0]], Gv[f0[2]] - Gv[f0[0]])
    c0 = Gv[list(f0)].mean(0)
    if np.dot(n0, np.array([c0[0], c0[1] - cy0, 0])) < 0:      # normals must point away from the body
        GF = [tuple(reversed(f)) for f in GF]
    coat = make_obj('Coat_Skirt', Gv, GF, [cw, cl, gd], subsurf=1)
    md = coat.modifiers.new('Thick', 'SOLIDIFY'); md.thickness = 0.006; md.offset = -1; md.material_offset = 1; md.material_offset_rim = 2
    coat.modifiers.move(coat.modifiers.find('Thick'), 0)
    out_ref = lambda p: np.array([p[0], p[1] - cy0, 0.0]) + 1e-6
    trim = [sweep(G[-1], 0.006, 0.003, out_ref, M=8)[:3], sweep(G[:, 0], 0.006, 0.003, out_ref, M=8)[:3],
            sweep(G[:, -1], 0.006, 0.003, out_ref, M=8)[:3]]
    tv = np.vstack([t[0] for t in trim]); tf = []; off = 0
    for t in trim:
        tf += [tuple(i + off for i in f) for f in t[1]]; off += len(t[0])
    make_obj('Coat_Trim', tv, tf, [gd], subsurf=0)
    for o in (coat, bpy.data.objects['Coat_Trim']):
        vg = o.vertex_groups.new(name='Hips'); vg.add(list(range(len(o.data.vertices))), 1.0, 'REPLACE')
        mm = o.modifiers.new('Armature', 'ARMATURE'); mm.object = arm
        o.modifiers.move(o.modifiers.find('Armature'), 0)
        meshes.append(o)
    print(f'[style] coat skirt: {NZ}x{len(th)} grid, hem {COAT2}')

# ---------------------------------------------------------------- big fallen collar draped over the shoulders (white, violet underside, gold edge)
if jacket is not None and OPT.get('collar', '1') == '1':
    J = deformed(jacket)
    neck_w = np.array(arm.matrix_world @ arm.pose.bones['Neck'].head)
    sh = J[(J[:, 2] > neck_w[2] - 0.16) & (np.abs(J[:, 0]) < 0.24)]
    cyc = neck_w[1]
    NA_c, NU = 64, 9
    gap = math.radians(28)
    thc = np.linspace(-math.pi + gap, math.pi - gap, NA_c)      # 0 = back (+Y), +-pi = front opening
    r_in, r_out = 0.075, 0.205
    G2 = np.zeros((NU, NA_c, 3))
    for iu in range(NU):
        u = iu / (NU - 1)
        for ia, a_ in enumerate(thc):
            front = (1 + math.cos(a_ + math.pi)) / 2           # 1 at the front, 0 at the back
            r = r_in + (r_out - r_in) * u * (1 - 0.35 * front)  # narrower lapels at the front
            x, y = r * math.sin(a_), cyc + r * math.cos(a_)
            d = np.hypot(sh[:, 0] - x, sh[:, 1] - y)
            near = sh[d < 0.025]
            z = near[:, 2].max() + 0.012 if len(near) else neck_w[2] - 0.05 - 0.12 * u
            z -= 0.10 * front * u                              # lapels fall down the chest at the front
            G2[iu, ia] = (x, y, z)
    # smooth across angle so the collar edge reads as one clean curve
    for _ in range(3):
        G2[:, 1:-1, 2] = (G2[:, :-2, 2] + 2 * G2[:, 1:-1, 2] + G2[:, 2:, 2]) / 4
    GF2 = grid_faces(NU, NA_c)
    Gv2 = G2.reshape(-1, 3)
    f0 = GF2[len(GF2) // 2]
    n0 = np.cross(Gv2[f0[1]] - Gv2[f0[0]], Gv2[f0[2]] - Gv2[f0[0]])
    if n0[2] < 0:
        GF2 = [tuple(reversed(f)) for f in GF2]
    cw2 = bpy.data.materials.get('CoatWhite') or bk_toon('CoatWhite', '#f6f6fa', '#c5c7da', thr=0.12)
    cl2 = bpy.data.materials.get('CoatLining') or bk_toon('CoatLining', '#5b5fcf', '#3c3a98')
    gd2 = bpy.data.materials.get('CoatGold') or bk_toon('CoatGold', '#d6b97f', '#8a6c46', thr=0.2)
    # inner band next to the neck shows the turned-out violet lining (as in the reference)
    LB = int(OPT.get('collar_lining_rows', 3))
    fm2 = [1 if (min(f) // NA_c) < LB else 0 for f in GF2]
    col = make_obj('Coat_Collar', Gv2, GF2, [cw2, cl2, gd2, cl2, gd2, gd2], fm2, subsurf=1)
    md = col.modifiers.new('Thick', 'SOLIDIFY'); md.thickness = 0.008; md.offset = -1; md.material_offset = 3; md.material_offset_rim = 4
    col.modifiers.move(col.modifiers.find('Thick'), 0)
    edge = G2[-1] + np.array([0, 0, 0.002])
    tv, tf, _, _ = sweep(edge, 0.006, 0.003, lambda p_: np.array([p_[0], p_[1] - cyc, 0.0]) + 1e-6, M=8)
    trim2 = make_obj('Coat_CollarTrim', tv, tf, [gd2], subsurf=0)
    for o in (col, trim2):
        vg = o.vertex_groups.new(name='Chest'); vg.add(list(range(len(o.data.vertices))), 1.0, 'REPLACE')
        mm = o.modifiers.new('Armature', 'ARMATURE'); mm.object = arm; o.modifiers.move(o.modifiers.find('Armature'), 0)
        meshes.append(o)
    print('[style] fallen collar added')

# ---------------------------------------------------------------- accessories: gem brooch + bolo cords at the collar, gold chain at the hip
if OPT.get('acc', '1') == '1':
    def bone_w(name):
        return np.array(arm.matrix_world @ arm.pose.bones[name].head)
    neck, chest, hips = bone_w('Neck'), bone_w('Chest'), bone_w('Hips')
    surf = np.vstack([deformed(o) for o in meshes if o.name in ('Sweater_Mesh', 'UpperBody_Mesh') and o.name in bpy.data.objects])
    gold = bk_toon('AccGold', '#d9bd82', '#8a6c46', thr=0.2)
    gem = bk_toon('AccGem', '#3f86ff', '#1336b4', thr=0.3)
    shine = bk_flat('AccShine', '#ffffff')
    zb = neck[2] - 0.075
    near = surf[(np.abs(surf[:, 0]) < 0.02) & (np.abs(surf[:, 2] - zb) < 0.012)]
    yb = near[:, 1].min() - 0.004 if len(near) else neck[1] - 0.09
    parts = []
    frame = [(0.017 * math.sin(a_), yb - 0.004, zb + 0.025 * math.cos(a_)) for a_ in np.linspace(0, 2 * np.pi, 36, endpoint=False)]
    fv, ff, _, _ = sweep(frame, 0.0028, 0.0028, lambda p_: np.array([p_[0], 0, p_[2] - zb]), M=8, closed_path=True)
    parts.append(make_obj('Acc_BroochFrame', fv, ff, [gold], subsurf=0))
    gv, gf = ellipsoid((0, 0, 0), (1, 1, 1), nu=6, nv=2)
    gv = gv * np.array([0.014, 0.008, 0.021]) + np.array([0, yb - 0.006, zb])
    parts.append(make_obj('Acc_BroochGem', gv, gf, [gem], smooth=False, subsurf=0))
    sv, sf = ellipsoid((-0.004, yb - 0.0135, zb + 0.007), (0.0028, 0.001, 0.0045), nu=8, nv=4)
    parts.append(make_obj('Acc_BroochShine', sv, sf, [shine], subsurf=0))
    cords = []
    for dx in (-0.004, 0.004):
        pts = [(dx, yb - 0.003, zb - 0.025), (dx * 1.5, yb - 0.002, zb - 0.08), (dx * 2, yb + 0.003, zb - 0.15)]
        from bkit import spline as bk_spline
        cv_, cf_, _, _ = sweep(bk_spline(pts, 12), 0.0013, 0.0013, lambda p_: np.array([1.0, 0, 0]), M=6)
        cords.append((cv_, cf_))
    ov = np.vstack([c[0] for c in cords]); of = []; off = 0
    for c in cords:
        of += [tuple(i + off for i in f) for f in c[1]]; off += len(c[0])
    parts.append(make_obj('Acc_BoloCords', ov, of, [gold], subsurf=0))
    # chain: from the belt's right front, drooping to the right hip
    belt = bpy.data.objects.get('Belt_Mesh')
    if belt is not None:
        B = deformed(belt)
        if np.abs(B).max() > 5:
            B = np.stack([B[:, 0], B[:, 2], B[:, 1]], 1) * 0.01
        bz = float(np.median(B[:, 2]))
        dpts = [deformed(o) for o in meshes if o.name in ('Dress_Mesh', 'Sweater_Mesh', 'UpperBody_Mesh', 'Belt_Mesh') and o.name in bpy.data.objects]
        front_pts = np.vstack([d if np.abs(d).max() < 5 else np.stack([d[:, 0], d[:, 2], d[:, 1]], 1) * 0.01 for d in dpts])
        def front_y(x, z):
            sel = front_pts[(np.abs(front_pts[:, 0] - x) < 0.015) & (np.abs(front_pts[:, 2] - z) < 0.015)]
            return sel[:, 1].min() if len(sel) else -0.12
        # hang inside the coat's front opening: from just right of the buckle, drooping toward the right hip
        p0 = np.array([0.035, 0.0, bz - 0.005]); p1 = np.array([0.095, 0.0, bz - 0.015])
        beads = []
        for i in range(26):
            t = i / 25
            q = p0 + (p1 - p0) * t + np.array([0, 0, -0.10 * math.sin(math.pi * t)])
            q[1] = front_y(q[0], q[2]) - 0.009
            bv, bf = ellipsoid(q, (0.0032,) * 3, nu=8, nv=6)
            beads.append((bv, bf))
            if i in (9, 17):
                c2 = q + np.array([0, -0.002, -0.022]); c2[1] = front_y(c2[0], c2[2]) - 0.008
                cv2, cf2 = ellipsoid(c2, (0.007, 0.003, 0.011), nu=10, nv=8)
                beads.append((cv2, cf2))
        ov = np.vstack([b_[0] for b_ in beads]); of = []; off = 0
        for b_ in beads:
            of += [tuple(i + off for i in f) for f in b_[1]]; off += len(b_[0])
        parts.append(make_obj('Acc_Chain', ov, of, [gold], subsurf=0))
    for o in parts:
        bone = 'Chest' if 'Brooch' in o.name or 'Bolo' in o.name else 'Hips'
        vg = o.vertex_groups.new(name=bone); vg.add(list(range(len(o.data.vertices))), 1.0, 'REPLACE')
        mm = o.modifiers.new('Armature', 'ARMATURE'); mm.object = arm
        meshes.append(o)
    print(f'[style] accessories: {[o.name for o in parts]}')

# ---------------------------------------------------------------- back hair as chunky hair cards (instead of stretching the bob)
CARDS = OPT.get('cards', '1') == '1'
if CARDS and hair is not None:
    from bkit import spline as bk_spline
    head_c = np.array(arm.matrix_world @ arm.pose.bones['Head'].head)
    H0 = deformed(hair)
    hb = H0[H0[:, 1] > head_c[1]]                               # back half of the bob
    root_z = head_c[2] + 0.03
    bob_r = np.percentile(np.hypot(hb[:, 0] - head_c[0], hb[:, 1] - head_c[1]), 85)
    tip_z0 = head_c[2] - float(OPT.get('cards_len', 0.58))
    env_objs = [o for o in meshes if o.name in ('Jacket_Mesh', 'Sweater_Mesh', 'UpperBody_Mesh', 'Coat_Skirt', 'Body_Mesh', 'Coat_Collar', 'Coat_CollarTrim')]
    E = []
    for o in env_objs:
        d = deformed(o)
        if np.abs(d).max() > 5:
            d = np.stack([d[:, 0], d[:, 2], d[:, 1]], 1) * 0.01
        E.append(d)
    E = np.vstack(E); E = E[np.abs(E[:, 0]) < 0.155]          # torso only: rest-pose sleeves must not push hair out
    cx, cy = head_c[0], head_c[1]

    def clearance(z, ang):
        band = E[np.abs(E[:, 2] - z) < 0.02]
        if not len(band):
            return 0.0
        ba = np.arctan2(band[:, 0] - cx, band[:, 1] - cy)
        near = np.abs((ba - ang + np.pi) % (2 * np.pi) - np.pi) < 0.22
        return np.hypot(band[near, 0] - cx, band[near, 1] - cy).max() if near.any() else 0.0

    rng2 = np.random.default_rng(int(OPT.get('seed', 5)) + 11)
    cards = []
    LAYERS = [dict(n=11, span=78, w=0.0, th=0.010, off=0.014, len=1.0, dark=1.0, wf=1.08, mat=0),
              dict(n=9, span=66, w=0.0, th=0.009, off=0.002, len=0.9, dark=0.78, wf=1.08, mat=1)]
    if OPT.get('wisps', '1') == '1':   # thin loose strands on top, between the big clumps
        LAYERS.append(dict(n=10, span=74, w=0.0, th=0.006, off=0.022, len=0.88, dark=1.0, wf=0.42, mat=0, jitter=True))
    if OPT.get('sidelocks', '1') == '1':   # hime-cut sidelocks framing the face, down to the chest
        LAYERS.append(dict(n=6, span=0, angles=[-132, -120, -108, 108, 120, 132], w=0.0, th=0.006, off=0.008, len=0.55, dark=1.0,
                           wf=0.75, step_deg=12, mat=0, side=True))
    bob_bottom = hb[:, 2].min() if len(hb) else head_c[2] - 0.08
    for li, Ly in enumerate(LAYERS):
        for k in range(Ly['n']):
            a_deg = Ly['angles'][k] if 'angles' in Ly else np.interp(k + (0.5 if Ly.get('jitter') else 0), [0, Ly['n'] - 1 + (1 if Ly.get('jitter') else 0)], [-Ly['span'], Ly['span']]) + rng2.uniform(-4, 4)
            ang = math.radians(a_deg)                               # 0 = straight back (+Y)
            side = 0.0 if Ly.get('side') else abs(a_deg) / 120
            tip_z = tip_z0 + (1 - Ly['len'] * (rng2.uniform(0.85, 1.05) if Ly.get('jitter') else 1)) * 0.25 + 0.08 * side ** 2 + rng2.uniform(-0.045, 0.045)
            outer_cover = (li == 0 and OPT.get('cover', '0') == '1')   # off: tops read as a spiky ruff
            rz_ = (bob_bottom + 0.05) if outer_cover else root_z
            zs = np.linspace(rz_, tip_z, 9)
            pts = []
            r_run = 0.0                                     # hair never swings back inward once it clears the back
            for j, z in enumerate(zs):
                f = j / (len(zs) - 1)
                # roots stay inside the bob shell and emerge below its edge
                inside = np.clip((z - bob_bottom) / max(root_z - bob_bottom, 1e-3), 0, 1)
                r_head = bob_r * (0.70 + 0.22 * (1 - inside))           # deep inside the bob at the root
                if outer_cover and z >= bob_bottom - 0.01:
                    # outer clumps start on the bob's lower 5 cm, lying just over its ragged ends
                    bandh = H0[np.abs(H0[:, 2] - z) < 0.01]
                    if len(bandh):
                        bah = np.arctan2(bandh[:, 0] - cx, bandh[:, 1] - cy)
                        nh = np.abs((bah - ang + np.pi) % (2 * np.pi) - np.pi) < 0.2
                        if nh.any():
                            r_head = np.hypot(bandh[nh, 0] - cx, bandh[nh, 1] - cy).max() + 0.004
                ang_j = ang * (1 - float(OPT.get('converge', 0.22)) * f)   # gather toward the spine as the hair falls
                r = max(r_head, clearance(z, ang_j) + Ly['off'] + 0.008)
                if z < bob_bottom:
                    r_run = max(r_run, r); r = r_run
                r += 0.004 * math.sin(f * math.pi * 1.1 + k) * f        # very slight wave (straight hair)
                pts.append((cx + r * math.sin(ang_j), cy + r * math.cos(ang_j), z))
            path = bk_spline(pts, 30)
            for j in range(1, len(path)):                             # keep monotonic outward clearance after smoothing
                rr = math.hypot(path[j, 0] - cx, path[j, 1] - cy)
                need = clearance(path[j, 2], ang) + Ly['off'] + 0.006
                if rr < need:
                    path[j, 0] = cx + (path[j, 0] - cx) * need / rr; path[j, 1] = cy + (path[j, 1] - cy) * need / rr
            n = len(path); t = np.linspace(0, 1, n)
            step = math.radians(Ly['step_deg']) if 'step_deg' in Ly else math.radians(2 * Ly['span'] / (Ly['n'] - 1))
            rr_ = np.hypot(path[:, 0] - cx, path[:, 1] - cy)
            w = 0.5 * rr_ * step * Ly['wf'] * (0.85 + 0.15 * np.minimum(1, t / 0.2))
            w = w * np.clip((1 - t) / 0.15, 0, 1) ** 0.9 + 0.0008            # short V tip in the last 15%
            w = w * (0.25 + 0.75 * np.clip(t / 0.12, 0, 1) ** 0.7)             # narrow root, hidden in the bob
            thk = Ly['th'] * np.clip((1 - t) / 0.2, 0.25, 1)
            M = 12
            def prof(_s):
                # shallow curved panel: outer arc on top, inner arc below, closed into a thin shell
                u = np.concatenate([np.linspace(-1, 1, M // 2), np.linspace(1, -1, M // 2)])
                bow = 0.9 * (1 - u ** 2)
                v = np.concatenate([np.full(M // 2, 1.0), np.full(M // 2, -1.0)]) + bow
                return u, v
            V, F, FM, rings = sweep(path, w, thk, lambda p_, c_=(cx, cy): np.array([p_[0] - c_[0], p_[1] - c_[1], 0.0]) + 1e-6, profile=prof)
            cards.append((V, F, Ly['mat'], n, M))
    # material: silver toon + strand lines along the card + darker clump edges
    def card_mat(name, dark):
        mm = bk_toon(name, '#f7f8fd', '#c3c8dc', thr=0.12)          # matched to the recoloured bob
        nt_ = mm.node_tree; em = next(x for x in nt_.nodes if x.type == 'EMISSION')
        src = em.inputs['Color'].links[0].from_socket; Lk = nt_.links.new
        uv = nt_.nodes.new('ShaderNodeUVMap')
        sep = nt_.nodes.new('ShaderNodeSeparateXYZ'); Lk(uv.outputs['UV'], sep.inputs[0])
        wv = nt_.nodes.new('ShaderNodeTexWave'); wv.wave_type = 'BANDS'; wv.bands_direction = 'X'
        wv.inputs['Scale'].default_value = 3.5; wv.inputs['Distortion'].default_value = 1.5; wv.inputs['Detail'].default_value = 2.0
        Lk(uv.outputs['UV'], wv.inputs['Vector'])
        lines = nt_.nodes.new('ShaderNodeMapRange'); lines.inputs['To Min'].default_value = 0.93; lines.inputs['To Max'].default_value = 1.0
        Lk(wv.outputs['Fac'], lines.inputs['Value'])
        edge = nt_.nodes.new('ShaderNodeMath'); edge.operation = 'PINGPONG'; edge.inputs[1].default_value = 0.5
        Lk(sep.outputs['X'], edge.inputs[0])
        edge2 = nt_.nodes.new('ShaderNodeMapRange'); edge2.interpolation_type = 'SMOOTHSTEP'
        edge2.inputs['From Min'].default_value, edge2.inputs['From Max'].default_value = 0.0, 0.18
        edge2.inputs['To Min'].default_value = 0.82
        Lk(edge.outputs[0], edge2.inputs['Value'])
        m1 = nt_.nodes.new('ShaderNodeMath'); m1.operation = 'MULTIPLY'; Lk(lines.outputs['Result'], m1.inputs[0]); Lk(edge2.outputs['Result'], m1.inputs[1])
        m2 = nt_.nodes.new('ShaderNodeMath'); m2.operation = 'MULTIPLY'; m2.inputs[1].default_value = dark; Lk(m1.outputs[0], m2.inputs[0])
        # root-to-tip gradient (v = 1 at root, 0 at tip): slightly cooler and darker toward the tips, like the bob
        grad = nt_.nodes.new('ShaderNodeMapRange'); grad.inputs['From Min'].default_value = 0.0; grad.inputs['From Max'].default_value = 1.0
        grad.inputs['To Min'].default_value = 0.90; grad.inputs['To Max'].default_value = 1.0
        Lk(sep.outputs['Y'], grad.inputs['Value'])
        m3 = nt_.nodes.new('ShaderNodeMath'); m3.operation = 'MULTIPLY'; Lk(m2.outputs[0], m3.inputs[0]); Lk(grad.outputs['Result'], m3.inputs[1])
        # fine second strand frequency
        wv2 = nt_.nodes.new('ShaderNodeTexWave'); wv2.wave_type = 'BANDS'; wv2.bands_direction = 'X'
        wv2.inputs['Scale'].default_value = 11.0; wv2.inputs['Distortion'].default_value = 3.0
        Lk(uv.outputs['UV'], wv2.inputs['Vector'])
        l2 = nt_.nodes.new('ShaderNodeMapRange'); l2.inputs['To Min'].default_value = 0.95; l2.inputs['To Max'].default_value = 1.0
        Lk(wv2.outputs['Fac'], l2.inputs['Value'])
        m4 = nt_.nodes.new('ShaderNodeMath'); m4.operation = 'MULTIPLY'; Lk(m3.outputs[0], m4.inputs[0]); Lk(l2.outputs['Result'], m4.inputs[1])
        mul = nt_.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
        Lk(src, mul.inputs[6]); Lk(m4.outputs[0], mul.inputs[7])
        # highlight band near the top of each clump (broken by the strand lines)
        hb1 = nt_.nodes.new('ShaderNodeMapRange'); hb1.interpolation_type = 'SMOOTHSTEP'
        hb1.inputs['From Min'].default_value, hb1.inputs['From Max'].default_value = 0.70, 0.78
        hb2 = nt_.nodes.new('ShaderNodeMapRange'); hb2.interpolation_type = 'SMOOTHSTEP'
        hb2.inputs['From Min'].default_value, hb2.inputs['From Max'].default_value = 0.88, 0.80
        Lk(sep.outputs['Y'], hb1.inputs['Value']); Lk(sep.outputs['Y'], hb2.inputs['Value'])
        hb = nt_.nodes.new('ShaderNodeMath'); hb.operation = 'MULTIPLY'; Lk(hb1.outputs['Result'], hb.inputs[0]); Lk(hb2.outputs['Result'], hb.inputs[1])
        hbk = nt_.nodes.new('ShaderNodeMath'); hbk.operation = 'MULTIPLY'; Lk(hb.outputs[0], hbk.inputs[0]); Lk(l2.outputs['Result'], hbk.inputs[1])
        hbs = nt_.nodes.new('ShaderNodeMath'); hbs.operation = 'MULTIPLY'; hbs.inputs[1].default_value = 0.32 * dark; Lk(hbk.outputs[0], hbs.inputs[0])
        hl = nt_.nodes.new('ShaderNodeMix'); hl.data_type = 'RGBA'; hl.blend_type = 'SCREEN'; hl.inputs[7].default_value = (1, 1, 1, 1)
        Lk(hbs.outputs[0], hl.inputs[0]); Lk(mul.outputs[2], hl.inputs[6]); Lk(hl.outputs[2], em.inputs['Color'])
        return mm
    mats_ = [card_mat('HairCard_Outer', 1.0), card_mat('HairCard_Inner', 0.80)]
    allV, allF, allM, uvs = [], [], [], []
    off = 0
    for V, F, li, n, M in cards:
        allV.append(V); allF += [tuple(i + off for i in f) for f in F]; allM += [li] * len(F)
        ii = np.arange(len(V)); uvs.append(np.stack([(ii % M) / M, 1 - (ii // M) / (n - 1)], 1))
        off += len(V)
    Vc = np.vstack(allV); UVc = np.vstack(uvs)
    ob = make_obj('Hair_Cards', Vc, allF, mats_, allM, subsurf=1)
    uvl = ob.data.uv_layers.new(name='UVMap')
    lv = np.empty(len(ob.data.loops), np.int64); ob.data.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', UVc[lv].astype(np.float32).ravel())
    vgH = ob.vertex_groups.new(name='Head'); vgC = ob.vertex_groups.new(name='Chest')
    for i, p_ in enumerate(Vc):
        wh = float(np.clip((p_[2] - (head_c[2] - 0.10)) / 0.10, 0, 1))
        if wh > 0: vgH.add([i], wh, 'REPLACE')
        if wh < 1: vgC.add([i], 1 - wh, 'REPLACE')
    mm = ob.modifiers.new('Armature', 'ARMATURE'); mm.object = arm; ob.modifiers.move(ob.modifiers.find('Armature'), 0)
    meshes.append(ob)
    print(f'[style] hair cards: {len(cards)} clumps, {len(Vc)} verts')

# ---------------------------------------------------------------- inner hair layer: a darker, slightly shrunk copy
# fills the gaps between strands (real anime hair models layer an inner volume under the outer clumps)
if hair is not None and OPT.get('inner', '0') == '1':   # off: tried 10-30, darkened the whole hair (z-fight), gaps stayed
    inner = hair.copy(); inner.data = hair.data.copy(); inner.name = 'Hair_Inner'
    for c in hair.users_collection:
        c.objects.link(inner)
    Pi = deformed(hair)
    co = np.empty(len(inner.data.vertices) * 3); inner.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    X = np.hstack([co, np.ones((len(co), 1))]); A, *_ = np.linalg.lstsq(X, Pi, rcond=None); Minv = np.linalg.inv(A[:3, :])
    cx, cy = head.x, head.y + 0.005
    hz = head.z + 0.05
    newi = Pi.copy()
    r = np.hypot(Pi[:, 0] - cx, Pi[:, 1] - cy) + 1e-6
    shrink = np.where(Pi[:, 2] > hz - 0.06, 0.94, 0.88)                     # pull toward the head/back axis
    newi[:, 0] = cx + (Pi[:, 0] - cx) * shrink
    newi[:, 1] = cy + (Pi[:, 1] - cy) * shrink
    newi[:, 2] = Pi[:, 2] + 0.01                                              # shorter so it never peeks out at the hem
    # widen inner strands a lot so they read as one solid sheet behind the clumps
    co += (newi - Pi) @ Minv
    inner.data.vertices.foreach_set('co', co.ravel()); inner.data.update()
    dark = []
    for i, m in enumerate(inner.data.materials):
        if m is None:
            continue
        dm = m.copy(); dm.name = m.name + '_inner'
        em = next((n for n in dm.node_tree.nodes if n.type == 'EMISSION'), None)
        if em is not None and em.inputs['Color'].is_linked:
            src = em.inputs['Color'].links[0].from_socket
            mul = dm.node_tree.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'
            mul.inputs[0].default_value = 1.0; mul.inputs[7].default_value = (0.62, 0.64, 0.76, 1)
            dm.node_tree.links.new(src, mul.inputs[6]); dm.node_tree.links.new(mul.outputs[2], em.inputs['Color'])
        inner.data.materials[i] = dm
    meshes.append(inner)
    print('[style] inner hair layer added')

# ---------------------------------------------------------------- A-pose
def rot_world(name, axis, deg):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    bpy.context.view_layer.update()
    Mw = arm.matrix_world; h = Mw @ pb.head
    R = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


if ARM:
    rot_world('L_UpperArm', 'Y', ARM)
    rot_world('R_UpperArm', 'Y', -ARM)

# ---------------------------------------------------------------- outlines, light, renders
ol = bpy.data.materials.new('Outline'); ol.node_tree.nodes.clear()
oo = ol.node_tree.nodes.new('ShaderNodeOutputMaterial'); oe = ol.node_tree.nodes.new('ShaderNodeEmission')
oe.inputs['Color'].default_value = lin('#3a3340'); ol.node_tree.links.new(oe.outputs[0], oo.inputs['Surface']); ol.use_backface_culling = True
def world_scale(o):
    """metres per local unit after the armature (rest pose)."""
    try:
        d = deformed(o)
        c = np.empty(len(o.data.vertices) * 3); o.data.vertices.foreach_get('co', c); c = c.reshape(-1, 3)
        return float(np.linalg.norm(d.max(0) - d.min(0)) / max(np.linalg.norm(c.max(0) - c.min(0)), 1e-9))
    except Exception:
        return 1.0


for o in meshes:
    if re.search(r'Eye|Eyebrow|Line_Mesh', o.name) or o.name not in bpy.data.objects:
        continue
    sc_ = world_scale(o)
    n = len(o.data.materials)
    for _ in range(n):
        o.data.materials.append(ol)
    md = o.modifiers.new('Outline', 'SOLIDIFY'); md.thickness = 0.0012 / sc_; md.offset = 1
    md.use_flip_normals = True; md.use_rim = False; md.material_offset = n
    if o.name.startswith('Hair'):
        md.thickness = float(OPT.get('hair_outline', 0.0018)) / sc_
        hol = ol.copy(); hol.name = 'Outline_Hair'
        next(x for x in hol.node_tree.nodes if x.type == 'EMISSION').inputs['Color'].default_value = lin('#6a6f8f')
        for i in range(n, 2 * n):
            o.data.materials[i] = hol

cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam')); scene.collection.objects.link(cam); scene.camera = cam
sun = bpy.data.objects.new('Sun', bpy.data.lights.new('Sun', 'SUN')); scene.collection.objects.link(sun); sun.data.energy = 3
sun.rotation_euler = Vector((0.4, 1.0, -0.55)).normalized().to_track_quat('-Z', 'Y').to_euler()
scene.world = bpy.data.worlds.new('W')
scene.render.engine = 'BLENDER_EEVEE'; scene.view_settings.view_transform = 'Standard'; scene.render.film_transparent = True
head = arm.matrix_world @ arm.pose.bones['Head'].head
H = head.z * 1.16; ctr = (0.0, head.y, H / 2 - 0.02)
tiles = [shoot(os.path.join(OUT, f'style_{az}.png'), ctr, az, 3, H * 1.05, 420, 640) for az in (0, -35, 90, 180)]
face_t = shoot(os.path.join(OUT, 'style_face.png'), (head.x, head.y, head.z + 0.06), -25, 3, 0.36, 640, 640)[:, 110:530]
save_sheet([np.hstack(tiles + [face_t])], os.path.join(OUT, 'style_sheet.png'))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'lapine_style.blend'))
print('[style] done')
