# Shared Blender helpers for the character pipeline (materials, mesh building, sweeps, cloth).
import bpy, math
import numpy as np


def lin(h):
    h = h.lstrip('#')
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)


def _new_mat(name):
    m = bpy.data.materials.new(name)
    m.node_tree.nodes.clear()
    return m, m.node_tree


def toon(name, base, shade, thr=0.12):
    m, nt = _new_mat(name)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    emi = nt.nodes.new('ShaderNodeEmission')
    cr = ramp.color_ramp
    cr.interpolation = 'EASE'          # narrow soft terminator
    cr.elements[0].position, cr.elements[0].color = max(thr - 0.03, 0.0), lin(shade)
    cr.elements[1].position, cr.elements[1].color = thr + 0.03, lin(base)
    nt.links.new(dif.outputs[0], s2r.inputs[0])
    nt.links.new(s2r.outputs['Color'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], emi.inputs['Color'])
    nt.links.new(emi.outputs[0], out.inputs['Surface'])
    m.diffuse_color = lin(base)
    m['toon_opaque'] = True
    return m


def flat(name, col):
    m, nt = _new_mat(name)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emi = nt.nodes.new('ShaderNodeEmission')
    emi.inputs['Color'].default_value = lin(col)
    nt.links.new(emi.outputs[0], out.inputs['Surface'])
    m['toon_opaque'] = True
    return m


def make_obj(name, V, F, mats, face_mats=None, smooth=True, subsurf=1, coll=None):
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
    (coll or bpy.context.scene.collection).objects.link(ob)
    if subsurf:
        md = ob.modifiers.new('Subsurf', 'SUBSURF')
        md.levels = md.render_levels = subsurf
    return ob


def add_outline(ob, mat, thickness=0.0016):
    """Inverted-hull outline; each slot gets a copy of `mat` tinted to a darkened version of that slot's colour."""
    n = len(ob.data.materials)
    for src in list(ob.data.materials):
        c = np.array(src.diffuse_color[:3]) if src else np.ones(3)
        tint = tuple(np.round(np.clip(c * 0.28 + np.array([0.012, 0.010, 0.020]), 0, 1), 3))
        name = f'{mat.name}.{"%.3f_%.3f_%.3f" % tint}'
        m = bpy.data.materials.get(name)
        if m is None:
            m = mat.copy(); m.name = name
            em = next((x for x in m.node_tree.nodes if x.type == 'EMISSION'), None)
            if em is not None:
                em.inputs['Color'].default_value = tint + (1,)
        ob.data.materials.append(m)
    md = ob.modifiers.new('Outline', 'SOLIDIFY')
    md.thickness = thickness
    md.offset = 1
    md.use_flip_normals = True
    md.use_rim = False
    md.material_offset = n
    return ob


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


def sweep(path, w, t, ref, M=12, closed_path=False, caps=False, cap_mat=0, profile=None, closed_profile=True):
    """Sweep a profile along path. Returns V, F, FM, rings[n, M, 3]."""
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
        if profile:
            u, v = profile(i / max(n - 1, 1))
        else:
            a = np.linspace(0, 2 * np.pi, M, endpoint=False)
            u, v = np.cos(a), np.sin(a)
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
    nrm = np.cross(V[F[:, 2]] - V[F[:, 0]], V[F[:, 3]] - V[F[:, 1]])
    if (np.einsum('ij,ij->i', nrm, V[F].mean(1) - P[F[:, 0] // Mp]) < 0).sum() > len(F) / 2:
        F = F[:, ::-1]
    F = [tuple(f) for f in F]
    FM = [0] * len(F)
    if caps and closed_profile and not closed_path:
        for idx, sign in ((0, -1), (n - 1, 1)):
            f = tuple(idx * Mp + k for k in range(Mp))
            if np.dot(newell(V[list(f)]), sign * Tn[idx]) < 0:
                f = f[::-1]
            F.append(f)
            FM.append(cap_mat)
    return V, F, FM, rings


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
    top = len(V) - 1
    F = [(0, idx(1, i), idx(1, i + 1)) for i in range(nu)]
    F += [(idx(j, i), idx(j + 1, i), idx(j + 1, i + 1), idx(j, i + 1)) for j in range(1, nv - 1) for i in range(nu)]
    F += [(idx(nv - 1, i), top, idx(nv - 1, i + 1)) for i in range(nu)]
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


def grid_faces(nr, nc, closed=False):
    """Quad faces for an nr x nc vertex grid (row-major); closed wraps the columns."""
    F = []
    for i in range(nr - 1):
        for k in range(nc if closed else nc - 1):
            k2 = (k + 1) % nc
            F.append((i * nc + k, (i + 1) * nc + k, (i + 1) * nc + k2, i * nc + k2))
    return F


def world_verts(ob, depsgraph):
    ev = ob.evaluated_get(depsgraph)
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    mw = np.array(ob.matrix_world)
    ev.to_mesh_clear()
    return co @ mw[:3, :3].T + mw[:3, 3]


def simulate_cloth(objs, frames=40, settle=None):
    """Run cloth sims (objects already carrying a 'Cloth' modifier) and bake the final frame into the mesh."""
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, frames
    for ob in objs:
        md = ob.modifiers['Cloth']
        md.point_cache.frame_start, md.point_cache.frame_end = 1, frames
    for f in range(1, frames + 1):
        scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    for ob in objs:
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
        old = ob.data
        ob.modifiers.remove(ob.modifiers['Cloth'])
        ob.data = me
        bpy.data.meshes.remove(old)
    scene.frame_set(1)


def add_cloth(ob, pin_weights, mass=0.3, bend=1.0, stiff=15.0, quality=8, self_collide=False, shrink=0.0):
    vg = ob.vertex_groups.new(name='Pin')
    for i, w in enumerate(pin_weights):
        if w > 0:
            vg.add([i], float(w), 'REPLACE')
    md = ob.modifiers.new('Cloth', 'CLOTH')
    cs = md.settings
    cs.quality = quality
    cs.mass = mass
    cs.tension_stiffness = cs.compression_stiffness = stiff
    cs.shear_stiffness = stiff * 0.5
    cs.bending_stiffness = bend
    cs.vertex_group_mass = 'Pin'
    cs.shrink_min = shrink
    cc = md.collision_settings
    cc.distance_min = 0.004
    cc.use_self_collision = self_collide
    if self_collide:
        cc.self_distance_min = 0.003
    return md


def kd_weights(src_ob, src_world, targets, k=4, groups_filter=None):
    """Inverse-distance blend of the k nearest source vertices' bone weights for each target point.
    Returns {group_name: weights[len(targets)]}."""
    from mathutils.kdtree import KDTree
    names = [g.name for g in src_ob.vertex_groups]
    W = np.zeros((len(src_world), len(names)))
    for v in src_ob.data.vertices:
        for g in v.groups:
            W[v.index, g.group] = g.weight
    kd = KDTree(len(src_world))
    for i, p in enumerate(src_world):
        if groups_filter is None or groups_filter[i]:
            kd.insert(tuple(p), i)
    kd.balance()
    out = np.zeros((len(targets), len(names)))
    for j, p in enumerate(targets):
        hits = kd.find_n(tuple(p), k)
        d = np.array([h[2] for h in hits]) + 1e-5
        w = (1 / d) / (1 / d).sum()
        out[j] = sum(wi * W[h[1]] for wi, h in zip(w, hits))
    s = out.sum(1, keepdims=True)
    out = np.where(s > 0, out / np.maximum(s, 1e-9), out)
    return {n: out[:, i] for i, n in enumerate(names) if out[:, i].max() > 1e-3}


def skin_to(ob, arm, weights):
    for n, w in weights.items():
        vg = ob.vertex_groups.new(name=n)
        for i in np.nonzero(w > 1e-3)[0]:
            vg.add([int(i)], float(w[i]), 'REPLACE')
    mw = ob.matrix_world.copy()
    ob.parent = arm
    ob.matrix_world = mw
    md = ob.modifiers.new('Armature', 'ARMATURE')
    md.object = arm
    while ob.modifiers.find('Armature') > 0:
        bpy.ops.object.modifier_move_up({'object': ob}, modifier='Armature') if False else ob.modifiers.move(ob.modifiers.find('Armature'), 0)


def parent_to_bone(ob, arm, bone):
    mw = ob.matrix_world.copy()
    ob.parent = arm
    ob.parent_type = 'BONE'
    ob.parent_bone = bone
    ob.matrix_world = mw


def get_px(path):
    im = bpy.data.images.load(path)
    w, h = im.size
    p = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(p)
    bpy.data.images.remove(im)
    return p.reshape(h, w, 4)


def shoot(path, tgt, az, el, scale, w, h, bg=0.92):
    """Ortho render from azimuth/elevation (deg) around tgt; returns RGB composited on bg."""
    from mathutils import Vector
    scene = bpy.context.scene
    cam = scene.camera
    cam.data.type = 'ORTHO'
    scene.render.resolution_x, scene.render.resolution_y = w, h
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam.data.ortho_scale = scale
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    p = get_px(path)
    return p[..., :3] * p[..., 3:] + bg * (1 - p[..., 3:])


def save_sheet(rows, path):
    """rows: list of HxWx3 arrays, top row first."""
    sheet = np.vstack(rows[::-1])
    sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
    img = bpy.data.images.new('sheet', sheet.shape[1], sheet.shape[0])
    img.pixels.foreach_set(sheet.ravel())
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()


def render_engine(scene=None):
    """Apply PIPE_RENDER_ENGINE (default BLENDER_EEVEE). BLENDER_WORKBENCH is for GPU-less check renders:
    textured studio shading, backface culling (keeps inverted-hull outlines), emission colour as viewport colour."""
    import os
    scene = scene or bpy.context.scene
    eng = os.environ.get('PIPE_RENDER_ENGINE', 'BLENDER_EEVEE')
    scene.render.engine = eng
    if eng == 'BLENDER_WORKBENCH':
        sh = scene.display.shading
        sh.light, sh.color_type, sh.show_backface_culling = 'STUDIO', 'TEXTURE', True
        sh.show_cavity, sh.cavity_type = True, 'WORLD'
        scene.display.render_aa = '8'
        for m in bpy.data.materials:
            if not m.node_tree:
                continue
            emi = next((n for n in m.node_tree.nodes if n.type == 'EMISSION' and not n.inputs['Color'].is_linked), None)
            if emi is not None and 'Outline' in m.name:
                m.diffuse_color = emi.inputs['Color'].default_value
            elif m.name == 'NoOutline':
                m.diffuse_color = (0.045, 0.035, 0.05, 1)
    return eng


def char_config():
    """Per-character settings (JSON) passed via the CHAR_CONFIG env var; {} when absent."""
    import json, os
    p = os.environ.get('CHAR_CONFIG')
    return json.load(open(p, encoding='utf-8')) if p and os.path.exists(p) else {}


# VRoid Fcl_* blend shape order (glTF import names them target_0..target_40)
VROID_FCL = ['ALL_Angry', 'ALL_Fun', 'ALL_Joy', 'ALL_Sorrow', 'ALL_Surprised', 'BRW_Angry', 'BRW_Fun', 'BRW_Joy',
             'BRW_Sorrow', 'BRW_Surprised', 'EYE_Natural', 'EYE_Angry', 'EYE_Close', 'EYE_Close_R', 'EYE_Close_L',
             'EYE_Joy', 'EYE_Joy_R', 'EYE_Joy_L', 'EYE_Sorrow', 'EYE_Surprised', 'EYE_Extra', 'MTH_Up', 'MTH_Down',
             'MTH_Angry', 'MTH_Neutral', 'MTH_Fun', 'MTH_Joy', 'MTH_Sorrow', 'MTH_Surprised', 'MTH_A', 'MTH_I',
             'MTH_U', 'MTH_E', 'MTH_O', 'HA_Fung1', 'HA_Fung1_Low', 'HA_Fung1_Up', 'HA_Fung2', 'HA_Fung2_Low',
             'HA_Fung2_Up', 'EyeExtra_On']


def arm_drop(arm, rig, side):
    """Degrees the upper arm already hangs below horizontal (~45 for an A-pose base). T-pose bases (within 10 deg
    of horizontal, VRoid's arms slope ~3 deg) count as exactly 0, so they get the configured rotation unchanged."""
    pb = arm.pose.bones
    mw = arm.matrix_world
    h = mw @ pb[rig.bone(f'upper_arm.{side}')].head
    t = mw @ pb[rig.bone(f'lower_arm.{side}')].head
    d = t - h
    ang = math.degrees(math.atan2(-d.z, math.hypot(d.x, d.y)))
    return 0.0 if abs(ang) < 10 else ang


def rig(arm):
    """Bone-role map of the armature (rig_map.get with this character's import.bones overrides)."""
    import rig_map
    return rig_map.get(arm, char_config())


def apply_armature(ob, arm, amod):
    """Apply an Armature modifier, keeping shape keys (Blender refuses modifier_apply on shape-keyed meshes):
    linear-blend skinning of the basis and every key with the current pose, as the modifier does."""
    if not ob.data.shape_keys:
        with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
            bpy.ops.object.modifier_apply(modifier=amod.name)
        return
    me = ob.data
    n = len(me.vertices)
    om = np.array(ob.matrix_world); om_i = np.linalg.inv(om)
    aw = np.array(arm.matrix_world); aw_i = np.linalg.inv(aw)
    deform = {b.name for b in arm.data.bones if b.use_deform}
    mats, idx = [], {}
    for g in ob.vertex_groups:
        if g.name in deform:
            pb = arm.pose.bones[g.name]
            M = om_i @ aw @ np.array(pb.matrix) @ np.linalg.inv(np.array(pb.bone.matrix_local)) @ aw_i @ om
            idx[g.index] = len(mats); mats.append(M)
    W = np.zeros((n, max(len(mats), 1)))
    for v in me.vertices:
        for g in v.groups:
            j = idx.get(g.group)
            if j is not None:
                W[v.index, j] = g.weight
    tot = W.sum(1)
    Ms = np.array(mats) if mats else np.zeros((1, 4, 4))
    for kb in me.shape_keys.key_blocks:
        co = np.empty(n * 3); kb.data.foreach_get('co', co); co = co.reshape(-1, 3)
        h = np.concatenate([co, np.ones((n, 1))], 1)
        out = np.einsum('vb,bij,vj->vi', W, Ms, h)[:, :3]
        out = np.where(tot[:, None] > 1e-4, out / np.maximum(tot, 1e-9)[:, None], co)
        kb.data.foreach_set('co', out.ravel())
    ref = np.empty(n * 3); me.shape_keys.reference_key.data.foreach_get('co', ref)
    me.vertices.foreach_set('co', ref)
    me.update()
    ob.modifiers.remove(amod)
