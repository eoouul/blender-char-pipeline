# Multi-view texture projection: render guide views of the model, then bake AI-repainted views back
# onto per-object UV textures (visibility by depth test, weighted by how directly each view sees a texel).
#
#   render: blender -b --factory-startup --python project_views.py -- render <blend> <view_dir>
#   bake:   blender -b --factory-startup --python project_views.py -- bake <blend> <view_dir> <ai_dir> <out_blend> obj1,obj2,...
import bpy, json, math, os, sys
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import render_engine

argv = sys.argv[sys.argv.index("--") + 1:]
MODE, BLEND, VDIR = argv[0], argv[1], argv[2]
os.makedirs(VDIR, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
if MODE == 'render':
    ENGINE = render_engine(scene)
    # Workbench ignores node shaders, so the depth (emission override) and albedo (flattened toon ramp) passes
    # need Cycles there (1 sample, CPU is fine); with EEVEE every pass stays on EEVEE as before
    NODE_ENGINE = 'CYCLES' if ENGINE == 'BLENDER_WORKBENCH' else ENGINE
if MODE == 'render' and NODE_ENGINE == 'CYCLES':
    scene.cycles.samples, scene.cycles.use_denoising, scene.cycles.use_adaptive_sampling = 1, False, False
    scene.cycles.pixel_filter_type = 'BOX'
VIEWS = [0, 45, -45, 90, -90, 180]
W, H = 832, 1216
Z0, Z1 = 4.0, 8.0


def objects_visible():
    return [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]


def outlines(on):
    for o in objects_visible():
        for m in o.modifiers:
            if m.name == 'Outline':
                m.show_render = on


def cam_setup(az, top):
    cam = scene.camera
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = top * 1.04
    a = math.radians(az)
    d = Vector((math.sin(a), -math.cos(a), 0.0))
    tgt = Vector((0, 0, top / 2))
    cam.location = tgt + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    bpy.context.view_layer.update()
    R = cam.matrix_world.to_3x3()
    return dict(loc=list(cam.location), right=list(R @ Vector((1, 0, 0))), up=list(R @ Vector((0, 1, 0))),
                fwd=list(-(R @ Vector((0, 0, 1)))), wpp=cam.data.ortho_scale / max(W, H), w=W, h=H)


def read_img(path, data=False):
    im = bpy.data.images.load(path)
    if data:
        im.colorspace_settings.name = 'Non-Color'
    w, h = im.size
    p = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(p)
    bpy.data.images.remove(im)
    return p.reshape(h, w, 4)


if MODE == 'render':
    for o in objects_visible():
        for m in o.modifiers:
            if m.type == 'SUBSURF':
                m.show_render = False
    top = max((o.matrix_world @ Vector(c)).z for o in objects_visible() for c in o.bound_box)
    scene.render.resolution_x, scene.render.resolution_y = W, H
    scene.render.film_transparent = True
    dm = bpy.data.materials.new('DepthRaw'); nt = dm.node_tree; nt.nodes.clear()
    o_ = nt.nodes.new('ShaderNodeOutputMaterial'); cd = nt.nodes.new('ShaderNodeCameraData')
    mr = nt.nodes.new('ShaderNodeMapRange'); em = nt.nodes.new('ShaderNodeEmission')
    mr.inputs['From Min'].default_value, mr.inputs['From Max'].default_value = Z0, Z1
    nt.links.new(cd.outputs['View Z Depth'], mr.inputs['Value']); nt.links.new(mr.outputs['Result'], em.inputs['Color'])
    nt.links.new(em.outputs[0], o_.inputs['Surface'])
    cams = {}
    for az in VIEWS:
        cams[az] = cam_setup(az, top)
        scene.view_settings.view_transform = 'Standard'
        outlines(True); scene.view_layers[0].material_override = None; scene.render.engine = ENGINE
        scene.render.image_settings.color_depth = '8'
        scene.render.filepath = os.path.join(VDIR, f'color_{az}.png'); bpy.ops.render.render(write_still=True)
        outlines(False); scene.view_layers[0].material_override = dm; scene.render.engine = NODE_ENGINE
        scene.view_settings.view_transform = 'Raw'
        scene.render.image_settings.color_depth = '16'
        scene.render.filepath = os.path.join(VDIR, f'depthraw_{az}.png'); bpy.ops.render.render(write_still=True)
        # ControlNet-friendly depth (near = white), normalized over the visible body
        px = read_img(os.path.join(VDIR, f'depthraw_{az}.png'), data=True)
        v, m = px[..., 0], px[..., 3] > 0.5
        lo, hi = np.percentile(v[m], [1, 99])
        dn = np.where(m, 1.0 - 0.8 * np.clip((v - lo) / max(hi - lo, 1e-6), 0, 1), 0.0)
        img = bpy.data.images.new('d', W, H)
        img.pixels.foreach_set(np.dstack([dn, dn, dn, np.ones_like(dn)]).astype(np.float32).ravel())
        img.filepath_raw = os.path.join(VDIR, f'depth_{az}.png'); img.file_format = 'PNG'; img.save()
        # colour render flattened on white for img2img
        c = read_img(os.path.join(VDIR, f'color_{az}.png'))
        flat = c[..., :3] * c[..., 3:] + (1 - c[..., 3:])
        img2 = bpy.data.images.new('c', W, H)
        img2.pixels.foreach_set(np.dstack([flat, np.ones((H, W))]).astype(np.float32).ravel())
        img2.filepath_raw = os.path.join(VDIR, f'init_{az}.png'); img2.file_format = 'PNG'; img2.save()
        scene.view_layers[0].material_override = None
        scene.view_settings.view_transform = 'Standard'
        scene.render.image_settings.color_depth = '8'
        saved = []
        for m in bpy.data.materials:
            if not m.node_tree:
                continue
            for n in m.node_tree.nodes:
                if n.type == 'VALTORGB' and len(n.color_ramp.elements) == 2 and n.inputs['Fac'].is_linked and n.inputs['Fac'].links[0].from_node.type == 'SHADERTORGB':
                    e0, e1 = n.color_ramp.elements
                    saved.append((e0, tuple(e0.color)))
                    e0.color = e1.color
        outlines(False); scene.render.engine = NODE_ENGINE
        scene.render.filepath = os.path.join(VDIR, f'albedo_{az}.png'); bpy.ops.render.render(write_still=True)
        for e0, col in saved:
            e0.color = col
        outlines(True)
    json.dump(cams, open(os.path.join(VDIR, 'cameras.json'), 'w'), indent=1)
    print('[proj] rendered', len(VIEWS), 'views')
    sys.exit(0)

# ------------------------------------------------------------------ bake
AIDIR, OUT_BLEND, NAMES = argv[3], argv[4], argv[5].split(',')
TEX = int(os.environ.get('PROJ_TEX', '1024'))
CONSIST = float(os.environ.get('PROJ_CONSIST', '0.45'))   # max colour distance before AI paint is distrusted
DEPTH_TOL = float(os.environ.get('PROJ_DEPTH_TOL', '0.005'))  # layered cloth sits within ~1 cm: keep this tight
cams = {int(k): v for k, v in json.load(open(os.path.join(VDIR, 'cameras.json'))).items()}
views = []
for az, c in cams.items():
    ai_path = os.path.join(AIDIR, f'view_{az}.png')
    if not os.path.exists(ai_path):
        continue
    dpx = read_img(os.path.join(VDIR, f'depthraw_{az}.png'), data=True)
    depth = np.where(dpx[..., 3] > 0.5, Z0 + dpx[..., 0] * (Z1 - Z0), np.inf)
    ai = read_img(ai_path)[..., :3]
    init = read_img(os.path.join(VDIR, f'init_{az}.png'))[..., :3]
    alb = read_img(os.path.join(VDIR, f'albedo_{az}.png'))[..., :3]
    if ai.shape[:2] != (c['h'], c['w']):
        raise SystemExit(f'size mismatch for {ai_path}: {ai.shape}')
    # silhouette / depth-discontinuity band: AI repaints draw outlines there, keep them off the texture
    fin = np.where(np.isfinite(depth), depth, Z1 + 1)
    jump = np.zeros(depth.shape, bool)
    for dy_, dx_ in ((1, 0), (0, 1), (1, 1), (1, -1)):
        jump |= np.abs(fin - np.roll(np.roll(fin, dy_, 0), dx_, 1)) > 0.02
    edge = jump.copy()
    for _ in range(3):
        edge |= np.roll(edge, 1, 0) | np.roll(edge, -1, 0) | np.roll(edge, 1, 1) | np.roll(edge, -1, 1)
    views.append((az, {k: np.array(v) for k, v in c.items() if k in ('loc', 'right', 'up', 'fwd')} | {'wpp': c['wpp'], 'w': c['w'], 'h': c['h'], 'edge': edge, 'init': init, 'alb': alb}, depth, ai))
print('[proj] views with AI images:', [v[0] for v in views])
for m in objects_visible():
    for md in m.modifiers:
        if md.name == 'Outline':
            md.show_viewport = False
dg = bpy.context.evaluated_depsgraph_get()


def ensure_uv(ob):
    """Garments made in code have no UVs: give them a cylindrical map around the body axis
    (they are open at the front, so the seam never crosses cloth)."""
    if ob.data.uv_layers:
        return
    me = ob.data
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    co = co @ np.array(ob.matrix_world)[:3, :3].T + np.array(ob.matrix_world)[:3, 3]
    lv = np.empty(len(me.loops), np.int64); me.loops.foreach_get('vertex_index', lv)
    th = np.mod(np.arctan2(co[:, 0], -co[:, 1]), 2 * np.pi) / (2 * np.pi)
    z = (co[:, 2] - co[:, 2].min()) / max(np.ptp(co[:, 2]), 1e-6)
    uvl = me.uv_layers.new(name='UVMap')
    uvl.data.foreach_set('uv', np.stack([th[lv] * 0.98 + 0.01, z[lv] * 0.98 + 0.01], 1).astype(np.float32).ravel())


def bake_object(ob):
    ensure_uv(ob)
    me = ob.data
    mw = np.array(ob.matrix_world)
    # world positions/normals of the *evaluated* (posed) base mesh vertices; topology must match the data mesh
    saved = {md.name: md.show_viewport for md in ob.modifiers}
    for md in ob.modifiers:
        md.show_viewport = md.type in ('ARMATURE',)
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()); em = ev.to_mesh()
    if len(em.vertices) != len(me.vertices):
        ev.to_mesh_clear()
        print('[proj] skip (modifier changes topology):', ob.name)
        return None
    co = np.empty(len(em.vertices) * 3); em.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    nrm = np.empty(len(em.vertices) * 3); em.vertices.foreach_get('normal', nrm); nrm = nrm.reshape(-1, 3)
    ev.to_mesh_clear()
    for md in ob.modifiers:
        md.show_viewport = saved[md.name]
    P = co @ mw[:3, :3].T + mw[:3, 3]
    N = nrm @ mw[:3, :3].T; N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
    uv = np.empty(len(me.loops) * 2); me.uv_layers.active.data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
    lv = np.empty(len(me.loops), np.int64); me.loops.foreach_get('vertex_index', lv)
    me.calc_loop_triangles()
    tri_l = np.empty(len(me.loop_triangles) * 3, np.int64); me.loop_triangles.foreach_get('loops', tri_l); tri_l = tri_l.reshape(-1, 3)
    tri_m = np.empty(len(me.loop_triangles), np.int64); me.loop_triangles.foreach_get('material_index', tri_m)
    def bake_slot(mi):
        pos_buf = np.full((TEX, TEX, 3), np.nan); nrm_buf = np.zeros((TEX, TEX, 3))
        # rasterize UV triangles -> per-texel world position + normal
        for t in tri_l[tri_m == mi]:
            u = uv[t] * TEX
            x0, y0 = np.floor(u.min(0)).astype(int); x1, y1 = np.ceil(u.max(0)).astype(int)
            x0, y0 = max(x0, 0), max(y0, 0); x1, y1 = min(x1, TEX - 1), min(y1, TEX - 1)
            if x1 < x0 or y1 < y0:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            (ax, ay), (bx, by), (cx, cy) = u
            den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(den) < 1e-12:
                continue
            l1 = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / den
            l2 = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / den
            l3 = 1 - l1 - l2
            inside = (l1 >= -0.02) & (l2 >= -0.02) & (l3 >= -0.02)
            if not inside.any():
                continue
            vi = lv[t]
            bary = np.stack([l1, l2, l3], -1)[inside]
            yy, xx = (gy[inside] - 0.5).astype(int), (gx[inside] - 0.5).astype(int)
            pos_buf[yy, xx] = bary @ P[vi]
            nrm_buf[yy, xx] = bary @ N[vi]
        valid = ~np.isnan(pos_buf[..., 0])
        pts, nn = pos_buf[valid], nrm_buf[valid]
        nn /= np.linalg.norm(nn, axis=1, keepdims=True) + 1e-9
        col = np.zeros((len(pts), 3)); ws = np.zeros(len(pts))
        for az, c, depth, ai in views:
            edge = c['edge']
            rel = pts - c['loc']
            z = rel @ c['fwd']
            px = c['w'] / 2 + (rel @ c['right']) / c['wpp']
            py = c['h'] / 2 + (rel @ c['up']) / c['wpp']        # rows counted from the bottom (Blender pixel order)
            ix, iy = np.clip(px.astype(int), 0, c['w'] - 1), np.clip(py.astype(int), 0, c['h'] - 1)
            vis = (np.abs(depth[iy, ix] - z) < DEPTH_TOL) & ~edge[iy, ix]
            facing = np.clip(-(nn @ c['fwd']), 0, 1)
            w = vis * facing ** 3
            # bilinear sample
            fx, fy = np.clip(px - 0.5, 0, c['w'] - 1.001), np.clip(py - 0.5, 0, c['h'] - 1.001)
            x0, y0 = fx.astype(int), fy.astype(int); dx, dy = fx - x0, fy - y0
            s = (ai[y0, x0] * ((1 - dx) * (1 - dy))[:, None] + ai[y0, x0 + 1] * (dx * (1 - dy))[:, None]
                 + ai[y0 + 1, x0] * ((1 - dx) * dy)[:, None] + ai[y0 + 1, x0 + 1] * (dx * dy)[:, None])
            def samp(img):
                return (img[y0, x0] * ((1 - dx) * (1 - dy))[:, None] + img[y0, x0 + 1] * (dx * (1 - dy))[:, None]
                        + img[y0 + 1, x0] * ((1 - dx) * dy)[:, None] + img[y0 + 1, x0 + 1] * (dx * dy)[:, None])
            s0, sa = samp(c['init']), samp(c['alb'])
            # transfer only the painted detail: albedo * (AI / guide render), damped where the AI changed colour a lot
            keep = np.clip(1 - np.linalg.norm(s - s0, axis=1) / CONSIST, 0, 1)[:, None]
            ratio = np.clip(s / np.maximum(s0, 0.04), 0.55, 1.25)
            s = np.clip(sa * (1 + keep * (ratio - 1)), 0, 1)
            col += s * w[:, None]; ws += w
        out = np.zeros((TEX, TEX, 3)); have = np.zeros((TEX, TEX), bool)
        ok = ws > 1e-4
        vidx = np.argwhere(valid)
        out[vidx[ok, 0], vidx[ok, 1]] = col[ok] / ws[ok, None]
        have[vidx[ok, 0], vidx[ok, 1]] = True
        # dilate painted texels into gaps/unseen areas (iterative neighbour average)
        for _ in range(160):
            if have.all():
                break
            s = np.zeros_like(out); n = np.zeros((TEX, TEX))
            for dy_, dx_ in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                s += np.roll(np.roll(out * have[..., None], dy_, 0), dx_, 1)
                n += np.roll(np.roll(have, dy_, 0), dx_, 1)
            grow = (~have) & (n > 0)
            out[grow] = s[grow] / n[grow, None]; have |= grow
        if (~have).any() and have.any():
            out[~have] = np.median(out[have], axis=0)        # never leave unseen texels black
        img = bpy.data.images.new(f'{ob.name}_{mi}_proj', TEX, TEX)
        img.pixels.foreach_set(np.dstack([out, np.ones((TEX, TEX))]).astype(np.float32).ravel())
        img.pack()
        cover = ok.mean() if len(ok) else 0
        print(f'[proj] {ob.name}[{mi}]: {valid.sum()} texels, {cover:.0%} seen by a view')
        return img


    out_imgs = {}
    for mi in sorted(set(tri_m.tolist())):
        out_imgs[mi] = bake_slot(mi)
    return out_imgs


def use_texture(ob, imgs):
    """Swap the albedo of each used toon material slot to its projected texture."""
    for mi, img in imgs.items():
        m = ob.data.materials[mi]
        if m is None or m.name == 'Outline':
            continue
        m = m.copy(); ob.data.materials[mi] = m
        nt = m.node_tree
        emi = next((n for n in nt.nodes if n.type == 'EMISSION'), None)
        ramp = next((n for n in nt.nodes if n.type == 'VALTORGB' and n.inputs['Fac'].is_linked and n.inputs['Fac'].links[0].from_node.type == 'SHADERTORGB'), None)
        if emi is None:
            continue
        tex = nt.nodes.new('ShaderNodeTexImage'); tex.image = img
        uvn = nt.nodes.new('ShaderNodeUVMap'); uvn.uv_map = ob.data.uv_layers.active.name
        nt.links.new(uvn.outputs['UV'], tex.inputs['Vector'])
        if ramp is not None:
            # keep the toon light/shade split: shade = albedo * cool tint
            mult = nt.nodes.new('ShaderNodeMix'); mult.data_type = 'RGBA'; mult.blend_type = 'MULTIPLY'
            mult.inputs[0].default_value = 1.0; mult.inputs[7].default_value = (0.82, 0.84, 0.95, 1)
            mix = nt.nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'
            fac = nt.nodes.new('ShaderNodeRGBToBW')
            nt.links.new(ramp.outputs['Color'], fac.inputs[0])
            nt.links.new(tex.outputs['Color'], mult.inputs[6])
            nt.links.new(fac.outputs[0], mix.inputs[0]); nt.links.new(mult.outputs[2], mix.inputs[6]); nt.links.new(tex.outputs['Color'], mix.inputs[7])
            nt.links.new(mix.outputs[2], emi.inputs['Color'])
        else:
            nt.links.new(tex.outputs['Color'], emi.inputs['Color'])


for name in NAMES:
    ob = scene.objects.get(name)
    if ob is None:
        print('[proj] missing', name); continue
    r = bake_object(ob)
    if r:
        use_texture(ob, r)
for m in objects_visible():
    for md in m.modifiers:
        if md.name == 'Outline':
            md.show_viewport = True
bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
print('[proj] saved', OUT_BLEND)
