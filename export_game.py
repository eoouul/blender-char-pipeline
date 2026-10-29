# Stage 9 (game export): turn the EEVEE toon setup into plain engine assets.
#   - removes the inverted-hull `Outline` solidifiers and their material slots (engines draw outlines in shader)
#   - applies every remaining modifier except Armature (garment `Thick` keeps its lining, `FaceNormals`
#     keeps the radial face normals, `Subsurf` per budget), shape keys survive
#   - bakes each material's lit colour (toon ramp forced to "lit") to textures/<material>_albedo.png,
#     measures the shade colour (ramp forced to "shade") and rewires to Principled BSDF + albedo texture
#   - writes FBX (Unity + Unreal flavours), GLB, VRM 1.0 when the VRM add-on is installed,
#     report.json and unity_toon_materials.json (lilToon / UTS2 starting values)
# Run: blender -b --factory-startup --python export_game.py -- <blend> <export_dir> [key=value ...]
# Config: "export" block of the character JSON (CHAR_CONFIG); key=value args override it:
#   subsurf: "auto" | 0 | n   auto keeps the modifier while total triangles stay <= max_tris, 0 drops it, n sets levels
#   max_tris: 80000   join: false   max_texture: 2048   name: <character name>
#   fbx: ["unity", "unreal"]   gltf: true   vrm: true   face_normals: true   save_blend: true   max_influences: 4
import bpy, json, math, os, re, sys, time
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import char_config, rig as rig_of

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT = argv[0], os.path.abspath(argv[1])
CFG_ALL = char_config()
CFG = dict(CFG_ALL.get('export', {}))
for a in argv[2:]:
    if '=' in a:
        k, v = a.split('=', 1)
        try:
            CFG[k] = json.loads(v)
        except ValueError:
            CFG[k] = v
NAME = str(CFG.get('name') or CFG_ALL.get('name') or 'character')
SUBSURF = CFG.get('subsurf', 'auto')
MAX_TRIS = int(CFG.get('max_tris', 80000))
MAX_TEX = int(CFG.get('max_texture', 2048))
JOIN = bool(CFG.get('join', False))
FBX_TARGETS = CFG.get('fbx', ['unity', 'unreal'])
FBX_TARGETS = [FBX_TARGETS] if isinstance(FBX_TARGETS, str) else list(FBX_TARGETS or [])
TEX_DIR = os.path.join(OUT, 'textures')
os.makedirs(TEX_DIR, exist_ok=True)
WARN = []
LUMA = np.array([0.2126, 0.7152, 0.0722])


def log(msg):
    print(f'[export {time.time() - T0:5.1f}s] {msg}')


def warn(msg):
    WARN.append(msg)
    log('WARNING ' + msg)


def srgb(c):
    c = np.clip(np.asarray(c, float), 0, None)
    return np.where(c > 0.0031308, 1.055 * c ** (1 / 2.4) - 0.055, c * 12.92)


def to_lin(c):
    c = np.asarray(c, float)
    return np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)


def colour_json(lin_rgb, alpha=1.0):
    s = np.clip(srgb(lin_rgb[:3]), 0, 1)
    return {'srgb': [round(float(x), 4) for x in s] + [round(float(alpha), 4)],
            'linear': [round(float(x), 4) for x in lin_rgb[:3]] + [round(float(alpha), 4)],
            'hex': '#' + ''.join(f'{int(round(x * 255)):02x}' for x in s)}


def safe_name(s):
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', s).strip('_.') or 'material'


bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
vl = bpy.context.view_layer
arm = next((o for o in scene.objects if o.type == 'ARMATURE'), None)
if arm is None:
    raise SystemExit('export: no armature in ' + BLEND)
RIG = rig_of(arm)   # bone roles (cached by the toon stage) for the rigid-part fallback and humanoid.json
meshes = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]
skipped = [o.name for o in scene.objects if o.type == 'MESH' and o.hide_render]
if skipped:
    log(f'not exported (hidden in render): {skipped}')
for ob in [arm] + meshes:
    ob.hide_viewport = False
    ob.hide_set(False)
# sun / ambient that the toon ramps were tuned under (read now: non-exported objects are deleted later)
SUN = sum(o.data.energy for o in scene.objects if o.type == 'LIGHT' and o.data.type == 'SUN' and not o.hide_render)
AMB = 0.0
if scene.world and scene.world.node_tree:
    _bg = next((n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND'), None)
    if _bg is not None and not _bg.inputs['Color'].is_linked:
        AMB = float(np.dot(np.asarray(_bg.inputs['Color'].default_value[:3]), LUMA) * _bg.inputs['Strength'].default_value)
LIGHT = {'sun_strength': SUN, 'ambient': round(AMB, 4)}
for pb in arm.pose.bones:  # export in the bind (rest) pose
    pb.matrix_basis = Matrix.Identity(4)
vl.update()


# ---------------------------------------------------------------- node helpers
def linked_from(sock):
    """Output socket feeding an input socket (through reroutes), or None."""
    while sock is not None and sock.is_linked:
        out = sock.links[0].from_socket
        if out.node.type != 'REROUTE':
            return out
        sock = out.node.inputs[0]
    return None


def sock_id(coll, ident):
    """Socket by identifier (Mix nodes have several sockets with the same name)."""
    return next(s for s in coll if s.identifier == ident)


def upstream(sock):
    """Nodes behind an input socket, or behind (and including) the node of an output socket."""
    if sock is not None and sock.is_output:
        return {sock.node} | set().union(*[upstream(i) for i in sock.node.inputs])
    seen, stack = set(), [linked_from(sock)] if sock is not None else []
    while stack:
        s = stack.pop()
        if s is None or s.node in seen:
            continue
        seen.add(s.node)
        stack += [linked_from(i) for i in s.node.inputs]
    return seen


def output_node(nt):
    outs = [n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL']
    return next((n for n in outs if n.is_active_output), outs[0] if outs else None)


def is_toon_ramp(n):
    src = linked_from(n.inputs['Fac']) if n.type == 'VALTORGB' else None
    return src is not None and src.node.type == 'SHADERTORGB'


def luminance(v):
    return float(np.dot(np.asarray(v[:3], float), LUMA)) if hasattr(v, '__len__') else float(v)


def const_eval(sock, fac):
    """Value of an input socket when it is constant, with every toon ramp forced to `fac`
    (1 = lit, 0 = shade). Returns an RGBA tuple / float, or None when it depends on textures/geometry."""
    src = linked_from(sock)
    if src is None:
        v = sock.default_value
        return tuple(v) if hasattr(v, '__len__') else float(v)
    n, t = src.node, src.node.type
    if t == 'RGB':
        return tuple(src.default_value)
    if t == 'VALUE':
        return float(src.default_value)
    if t == 'VALTORGB':
        f = fac if is_toon_ramp(n) else const_eval(n.inputs['Fac'], fac)
        if f is None:
            return None
        c = tuple(n.color_ramp.evaluate(luminance(f)))
        return c if src.identifier == 'Color' else c[3]
    if t == 'RGBTOBW':
        c = const_eval(n.inputs[0], fac)
        return None if c is None else luminance(c)
    if t == 'MIX' and n.data_type == 'RGBA':
        f, a, b = (const_eval(sock_id(n.inputs, k), fac) for k in ('Factor_Float', 'A_Color', 'B_Color'))
        if None in (f, a, b):
            return None
        f = luminance(f)
        f = min(max(f, 0.0), 1.0) if n.clamp_factor else f
        a, b = np.array(a[:3]), np.array(b[:3])
        ops = {'MIX': lambda: a + (b - a) * f, 'MULTIPLY': lambda: a * (1 - f + f * b), 'ADD': lambda: a + f * b,
               'SUBTRACT': lambda: a - f * b, 'SCREEN': lambda: 1 - (1 - f + f * (1 - b)) * (1 - a),
               'DARKEN': lambda: a + (np.minimum(a, b) - a) * f, 'LIGHTEN': lambda: a + (np.maximum(a, b) - a) * f}
        if n.blend_type not in ops:
            return None
        r = ops[n.blend_type]()
        r = np.clip(r, 0, 1) if n.clamp_result else r
        return tuple(r) + (1.0,)
    if t == 'MATH' and n.operation in ('MULTIPLY', 'ADD', 'SUBTRACT', 'MINIMUM', 'MAXIMUM'):
        x, y = const_eval(n.inputs[0], fac), const_eval(n.inputs[1], fac)
        if x is None or y is None:
            return None
        x, y = luminance(x), luminance(y)
        r = {'MULTIPLY': x * y, 'ADD': x + y, 'SUBTRACT': x - y, 'MINIMUM': min(x, y), 'MAXIMUM': max(x, y)}[n.operation]
        return min(max(r, 0.0), 1.0) if n.use_clamp else r
    return None


CLIP_OPS = ('ROUND', 'LESS_THAN', 'GREATER_THAN', 'SUBTRACT')


def alpha_clip(nt, src):
    """Alpha-clip cutoff for an alpha source socket, or None. Handles the glTF importer's
    1 - (a < cutoff) chain both in front of the shader and dangling next to it (VRM unlit imports)."""
    def cut(n, from_sock):
        if n.type != 'MATH':
            return None
        if n.operation == 'ROUND':
            return 0.5
        if n.operation == 'LESS_THAN' and linked_from(n.inputs[0]) == from_sock and not n.inputs[1].is_linked:
            return float(n.inputs[1].default_value)
        if n.operation == 'GREATER_THAN' and linked_from(n.inputs[0]) == from_sock and not n.inputs[1].is_linked:
            return float(n.inputs[1].default_value)
        return None
    node = src.node
    if node.type == 'MATH' and node.operation == 'SUBTRACT':
        inner = linked_from(node.inputs[1])
        if inner is not None:
            raw = linked_from(inner.node.inputs[0])
            c = cut(inner.node, raw) if raw is not None else None
            if c is not None:
                return c, raw
    if node.type == 'MATH':
        raw = linked_from(node.inputs[0])
        c = cut(node, raw) if raw is not None else None
        if c is not None:
            return c, raw
    for l in nt.links:
        if l.from_socket == src:
            c = cut(l.to_node, src)
            if c is not None:
                return c, src
    return None, src


def analyse(m):
    """Find the colour/alpha sockets of a toon (Emission), flat or PBR material."""
    info = dict(colour=None, alpha=None, alpha_const=1.0, alpha_mode='OPAQUE', cutoff=None, kind='unknown',
                border=None, diffuse=0.8, images=[])
    nt = m.node_tree
    out = output_node(nt) if nt else None
    if out is None:
        info['kind'] = 'no_nodes'
        return info
    s = linked_from(out.inputs['Surface'])
    alpha_in = None
    while s is not None:
        n = s.node
        if n.type == 'MIX_SHADER':
            a, b = linked_from(n.inputs[1]), linked_from(n.inputs[2])
            if a is not None and a.node.type == 'BSDF_TRANSPARENT':
                alpha_in, s = n.inputs[0], b
                continue
            s = b or a
            continue
        if n.type == 'EMISSION':
            info['colour'], info['kind'] = n.inputs['Color'], 'toon'
        elif n.type == 'BSDF_PRINCIPLED':
            info['colour'], info['kind'] = n.inputs['Base Color'], 'pbr'
            alpha_in = n.inputs['Alpha']
        elif n.type in ('BSDF_DIFFUSE', 'BSDF_TOON'):
            info['colour'], info['kind'] = n.inputs['Color'], 'diffuse'
        elif n.type == 'BSDF_TRANSPARENT':
            info['kind'], info['alpha_const'], info['alpha_mode'] = 'invisible', 0.0, 'BLEND'
        break
    if alpha_in is not None:
        src = linked_from(alpha_in)
        if src is None:
            info['alpha_const'] = float(alpha_in.default_value)
            info['alpha_mode'] = 'OPAQUE' if info['alpha_const'] >= 0.999 else 'BLEND'
        else:
            cutoff, raw = alpha_clip(nt, src)
            info['alpha'] = raw
            if cutoff is not None:
                info['alpha_mode'], info['cutoff'] = 'MASK', cutoff
            elif m.surface_render_method == 'BLENDED':
                info['alpha_mode'] = 'BLEND'
            else:
                info['alpha_mode'], info['cutoff'] = 'MASK', 0.5
    ramps = [n for n in nt.nodes if is_toon_ramp(n)]
    if ramps:
        el = ramps[0].color_ramp.elements
        info['border'] = float(el[1].position) if len(el) > 1 else 0.5
        dif = linked_from(ramps[0].inputs['Fac']).node.inputs[0]
        d = linked_from(dif)
        if d is not None and d.node.type in ('BSDF_DIFFUSE', 'BSDF_PRINCIPLED'):
            col = d.node.inputs['Color' if d.node.type == 'BSDF_DIFFUSE' else 'Base Color']
            info['diffuse'] = luminance(col.default_value) if not col.is_linked else 0.8
    for sock in (info['colour'], info['alpha']):
        if sock is not None:
            info['images'] += [n.image for n in upstream(sock) if n.type == 'TEX_IMAGE' and n.image]
    return info


# ---------------------------------------------------------------- 1. outlines -> report data, then remove
def emission_colour(m):
    if m is None or not m.node_tree:
        return None
    out = output_node(m.node_tree)
    s = linked_from(out.inputs['Surface']) if out else None
    if s is None or s.node.type != 'EMISSION':
        return None  # NoOutline (transparent) or anything else: no visible outline
    return const_eval(s.node.inputs['Color'], 1.0)


OUTLINE = {}
n_slots = 0
for ob in meshes:
    me = ob.data
    for md in [md for md in ob.modifiers if md.type == 'SOLIDIFY' and md.name.startswith('Outline')]:
        off = md.material_offset
        for i in range(min(off, len(me.materials))):
            m, om = me.materials[i], (me.materials[i + off] if i + off < len(me.materials) else None)
            if m is None or m.name in OUTLINE:
                continue
            col = emission_colour(om)
            OUTLINE[m.name] = dict(enabled=col is not None, width_m=abs(md.thickness), material=om.name if om else None,
                                   colour=list(col[:3]) if col is not None else None)
        ob.modifiers.remove(md)
        used = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get('material_index', used)
        used = set(used.tolist())
        while len(me.materials) > max(off, 1) and len(me.materials) - 1 not in used:
            me.materials.pop(index=len(me.materials) - 1)
            n_slots += 1
log(f'outlines removed from {len(OUTLINE)} materials ({n_slots} outline slots dropped)')

used_mats = []
for ob in meshes:
    for m in ob.data.materials:
        if m is not None and m not in used_mats:
            used_mats.append(m)
INFO = {m.name: analyse(m) for m in used_mats}


# ---------------------------------------------------------------- 2. modifiers: subsurf budget, apply the rest
def tri_total():
    dg = bpy.context.evaluated_depsgraph_get()
    n = 0
    for ob in meshes:
        me = ob.evaluated_get(dg).to_mesh()
        me.calc_loop_triangles()
        n += len(me.loop_triangles)
        ob.evaluated_get(dg).to_mesh_clear()
    return n


subs = [md for ob in meshes for md in ob.modifiers if md.type == 'SUBSURF']
subsurf_note = 'none present'
if subs:
    for md in subs:
        md.show_viewport, md.levels = md.show_render, md.render_levels
    t_on = tri_total()
    for md in subs:
        md.show_viewport = False
    t_off = tri_total()
    if SUBSURF == 'auto':
        keep = t_on <= MAX_TRIS
        subsurf_note = f'auto: {t_on} tris with, {t_off} without -> {"kept" if keep else "dropped"}'
    else:
        lv = int(SUBSURF)
        keep = lv > 0
        for md in subs:
            md.levels = lv
        subsurf_note = f'config subsurf={lv} ({t_on} tris at render levels, {t_off} without)'
    for md in subs:
        md.show_viewport = keep
        if not keep:
            md.id_data.modifiers.remove(md)
    log('subsurf ' + subsurf_note)


def bake_modifiers(ob):
    """Apply all non-Armature modifiers (render visibility decides), keeping shape keys and custom normals."""
    for md in [md for md in ob.modifiers if md.type != 'ARMATURE' and not md.show_render]:
        ob.modifiers.remove(md)
    if not CFG.get('face_normals', True):
        for md in [md for md in ob.modifiers if md.type == 'NORMAL_EDIT']:
            ob.modifiers.remove(md)
    mods = [md for md in ob.modifiers if md.type != 'ARMATURE']
    if not mods:
        return
    others = {md.name: md.show_viewport for md in ob.modifiers if md.type == 'ARMATURE'}
    for md in ob.modifiers:
        md.show_viewport = md.type != 'ARMATURE'
    old = ob.data
    keys = list(old.shape_keys.key_blocks) if old.shape_keys else []
    kprops = [dict(name=k.name, value=k.value, slider_min=k.slider_min, slider_max=k.slider_max, mute=k.mute,
                   vertex_group=k.vertex_group, interpolation=k.interpolation, relative=k.relative_key.name) for k in keys]
    for k in keys:
        k.value = 0.0
    ob.show_only_shape_key = False
    dg = bpy.context.evaluated_depsgraph_get()
    new = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    key_co = []
    if len(keys) > 1:
        ob.show_only_shape_key = True
        for i in range(1, len(keys)):
            ob.active_shape_key_index = i
            dg = bpy.context.evaluated_depsgraph_get()
            ev = ob.evaluated_get(dg)
            em = ev.to_mesh()
            if len(em.vertices) != len(new.vertices):
                ev.to_mesh_clear()
                raise RuntimeError(f'{ob.name}: shape key {keys[i].name} changes topology under modifiers')
            co = np.empty(len(em.vertices) * 3, np.float32)
            em.vertices.foreach_get('co', co)
            key_co.append(co)
            ev.to_mesh_clear()
        ob.show_only_shape_key = False
    names = [md.name for md in mods]
    name = old.name
    ob.data = new
    for md in mods:
        ob.modifiers.remove(md)
    for md in ob.modifiers:
        md.show_viewport = others.get(md.name, True)
    if old.users == 0:
        bpy.data.meshes.remove(old)
    new.name = name
    if key_co:
        basis = ob.shape_key_add(name=kprops[0]['name'], from_mix=False)
        for kp, co in zip(kprops[1:], key_co):
            kb = ob.shape_key_add(name=kp['name'], from_mix=False)
            kb.data.foreach_set('co', co)
        kb_all = new.shape_keys.key_blocks
        for kp in kprops:
            kb = kb_all[kp['name']]
            kb.slider_min, kb.slider_max, kb.mute = kp['slider_min'], kp['slider_max'], kp['mute']
            kb.vertex_group, kb.interpolation, kb.value = kp['vertex_group'], kp['interpolation'], kp['value']
            if kp['relative'] in kb_all:
                kb.relative_key = kb_all[kp['relative']]
        new.shape_keys.use_relative = True
    log(f'{ob.name}: applied {names}' + (f', kept {len(keys) - 1} shape keys' if key_co else ''))


for ob in meshes:
    if ob.data.users > 1:
        ob.data = ob.data.copy()
    bake_modifiers(ob)

# ---------------------------------------------------------------- 3. transforms: everything identity, rigid parts skinned
vl.update()
world = {ob: ob.matrix_world.copy() for ob in meshes}
if arm.matrix_world != Matrix.Identity(4):
    arm.data.transform(arm.matrix_world)
    arm.parent = None
    arm.matrix_world = Matrix.Identity(4)
    log('armature transform applied')
for ob in meshes:
    bone = ob.parent_bone if ob.parent == arm and ob.parent_type == 'BONE' else None
    ob.data.transform(world[ob], shape_keys=True)
    if world[ob].determinant() < 0:  # mirrored object: transform() inverted the winding
        ob.data.flip_normals()
    ob.data.update()
    ob.parent, ob.parent_type = arm, 'OBJECT'
    ob.matrix_parent_inverse = Matrix.Identity(4)
    ob.matrix_world = Matrix.Identity(4)
    if not any(md.type == 'ARMATURE' for md in ob.modifiers):
        bone = bone or RIG.opt('hips') or (arm.data.bones[0].name if arm.data.bones else None)
        vg = ob.vertex_groups.get(bone) or ob.vertex_groups.new(name=bone)
        vg.add(list(range(len(ob.data.vertices))), 1.0, 'REPLACE')
        md = ob.modifiers.new('Armature', 'ARMATURE')
        md.object = arm
        log(f'{ob.name}: rigid part skinned to {bone}')
    for md in ob.modifiers:
        if md.type == 'ARMATURE':
            md.object = arm
vl.update()

# ---------------------------------------------------------------- 4. join / tidy material slots
if JOIN and len(meshes) > 1:
    for ob in meshes:  # one shared UV layer name so join merges them (and UV Map nodes follow the rename)
        uvs = ob.data.uv_layers
        if not len(uvs):
            continue
        keep = next((u for u in uvs if u.active_render), uvs[0])
        for u in [u for u in uvs if u != keep]:
            uvs.remove(u)
        old_uv, uvs[0].name = uvs[0].name, 'UVMap'
        for m in ob.data.materials:
            for n in (m.node_tree.nodes if m and m.node_tree else []):
                if n.type == 'UVMAP' and n.uv_map == old_uv:
                    n.uv_map = 'UVMap'
    target = max(meshes, key=lambda o: len(o.data.vertices))
    for o in vl.objects:
        o.select_set(o in meshes)
    vl.objects.active = target
    with bpy.context.temp_override(active_object=target, object=target, selected_objects=meshes,
                                   selected_editable_objects=meshes):
        bpy.ops.object.join()
    target.name = target.data.name = NAME
    uvs = target.data.uv_layers
    if len(uvs):
        uvs.active = uvs.get('UVMap') or uvs[0]
        uvs.active.active_render = True
    for extra in [md for md in target.modifiers if md.type == 'ARMATURE'][1:]:
        target.modifiers.remove(extra)
    meshes = [target]
    log(f'joined into {target.name}')


def compact_slots(ob):
    me = ob.data
    idx = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get('material_index', idx)
    mats, keep, first = list(me.materials), [], {}
    for i, m in enumerate(mats):
        if (idx == i).any() and m not in first:
            first[m] = len(keep)
            keep.append(m)
    remap = np.array([first.get(m, 0) for m in mats] or [0], np.int32)
    me.materials.clear()
    for m in keep:
        me.materials.append(m)
    if len(idx):
        me.polygons.foreach_set('material_index', remap[np.clip(idx, 0, len(remap) - 1)])


for ob in meshes:
    compact_slots(ob)

# ---------------------------------------------------------------- 5. albedo textures (Cycles emission bake of the lit colour)
used_mats = []
for ob in meshes:
    for m in ob.data.materials:
        if m is not None and m not in used_mats:
            used_mats.append(m)
mat_objs = {m.name: [ob for ob in meshes if m.name in [x.name for x in ob.data.materials if x]] for m in used_mats}
REC = {}
names_taken = set()
for m in used_mats:
    inf = INFO.get(m.name) or analyse(m)
    base = safe_name(m.name)
    fname, k = base, 1
    while fname.lower() in names_taken:
        k += 1
        fname = f'{base}_{k}'
    names_taken.add(fname.lower())
    lit = const_eval(inf['colour'], 1.0) if inf['colour'] is not None else None
    shade = const_eval(inf['colour'], 0.0) if inf['colour'] is not None else None
    if lit is None and not inf['images']:
        lit = shade = tuple(m.diffuse_color)
        if inf['kind'] not in ('invisible',):
            warn(f'{m.name}: colour graph not understood ({inf["kind"]}), using viewport colour')
    REC[m.name] = dict(info=inf, file=fname, lit=np.array(lit[:3]) if lit is not None else None,
                       shade=np.array(shade[:3]) if shade is not None else None, texture=None, size=None,
                       objects=[o.name for o in mat_objs[m.name]])

bake_mats = [m for m in used_mats if REC[m.name]['lit'] is None]
bake_objs = [ob for ob in meshes if ob.data.uv_layers and any(m in bake_mats for m in ob.data.materials)]
for m in bake_mats:
    if not any(ob in bake_objs for ob in mat_objs[m.name]):
        inf = REC[m.name]
        inf['lit'] = inf['shade'] = np.array(m.diffuse_color[:3])
        warn(f'{m.name}: textured but on objects without UVs, exported as a flat colour')
bake_mats = [m for m in bake_mats if REC[m.name]['lit'] is None]


def bake_size(imgs):
    w, h = max((im.size[0], im.size[1]) for im in imgs) if imgs else (1024, 1024)
    s = min(1.0, MAX_TEX / max(w, h, 1))
    if s < 1:
        warn(f'texture {w}x{h} downscaled to max_texture {MAX_TEX}')
    return max(int(w * s), 64), max(int(h * s), 64)  # strip/LUT images still get a usable UV-space bake


def pass_material(m, mode, target):
    """Copy of `m` emitting its lit colour, shade colour or (alpha, coverage) into `target`."""
    c = m.copy()
    c.name = f'__bake_{mode}_{m.name}'
    nt = c.node_tree
    for n in [n for n in nt.nodes if is_toon_ramp(n)]:
        nt.links.remove(n.inputs['Fac'].links[0])
        n.inputs['Fac'].default_value = 1.0 if mode == 'lit' else 0.0
    out = output_node(nt)
    for n in nt.nodes:
        if n.type == 'OUTPUT_MATERIAL':
            n.is_active_output = n == out
    out.target = 'ALL'
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = 1.0
    inf = REC[m.name]['info'] if m.name in REC else None
    if mode in ('lit', 'shade'):
        sock = sock_id(nt.nodes[inf['colour'].node.name].inputs, inf['colour'].identifier) if inf and inf['colour'] else None
        src = linked_from(sock) if sock is not None else None
        if src is not None:
            nt.links.new(src, em.inputs['Color'])
        elif sock is not None:
            em.inputs['Color'].default_value = sock.default_value
    else:
        cc = nt.nodes.new('ShaderNodeCombineColor')
        cc.inputs[1].default_value, cc.inputs[2].default_value = 1.0, 0.0
        if inf and inf['alpha'] is not None:
            a = inf['alpha']
            nt.links.new(sock_id(nt.nodes[a.node.name].outputs, a.identifier), cc.inputs[0])
        else:
            cc.inputs[0].default_value = inf['alpha_const'] if inf else 1.0
        nt.links.new(cc.outputs[0], em.inputs['Color'])
    nt.links.new(em.outputs[0], out.inputs['Surface'])
    tn = nt.nodes.new('ShaderNodeTexImage')
    tn.image = target
    for n in nt.nodes:
        n.select = n == tn
    nt.nodes.active = tn
    return c


def read_px(img):
    w, h = img.size
    p = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(p)
    return p.reshape(h, w, 4)


def dilate(px, have, iters=16):
    px, have = px.copy(), have.copy()
    for _ in range(iters):
        if have.all():
            break
        hv = have.astype(np.float32)
        s, n = np.zeros_like(px), np.zeros(have.shape, np.float32)
        for ax, sh in ((0, 1), (0, -1), (1, 1), (1, -1)):
            s += np.roll(px * hv[..., None], sh, ax)
            n += np.roll(hv, sh, ax)
        grow = ~have & (n > 0)
        px[grow] = s[grow] / n[grow, None]
        have |= grow
    if have.any() and not have.all():
        px[~have] = px[have].mean(0)
    return px


if bake_mats:
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.cycles.filter_width = 0.01
    scene.render.bake.margin = 0
    scene.render.bake.use_clear = False
    scene.render.bake.target = 'IMAGE_TEXTURES'
    dummy = bpy.data.images.new('__bake_dummy', 4, 4)
    targets = {}
    for m in bake_mats:
        w, h = bake_size(REC[m.name]['info']['images'])
        REC[m.name]['size'] = (w, h)
        targets[m.name] = {}
        for mode in ('lit', 'shade', 'aux'):
            im = bpy.data.images.new(f'__bake_{mode}_{m.name}', w, h, alpha=False)
            im.generated_color = (0, 0, 0, 1)
            if mode == 'aux':
                im.colorspace_settings.name = 'Non-Color'
            targets[m.name][mode] = im
    originals = {ob: list(ob.data.materials) for ob in bake_objs}
    for mode in ('lit', 'shade', 'aux'):
        pmats = {}
        for ob in bake_objs:
            for i, m in enumerate(originals[ob]):
                if m is None:
                    continue
                if m.name not in pmats:
                    pmats[m.name] = pass_material(m, mode, targets[m.name][mode] if m.name in targets else dummy)
                ob.data.materials[i] = pmats[m.name]
        for ob in bake_objs:
            for o in vl.objects:
                o.select_set(o == ob)
            vl.objects.active = ob
            bpy.ops.object.bake(type='EMIT', margin=0, use_clear=False, target='IMAGE_TEXTURES')
        for ob in bake_objs:
            for i, m in enumerate(originals[ob]):
                ob.data.materials[i] = m
        for pm in pmats.values():
            bpy.data.materials.remove(pm)
        log(f'baked {mode} pass ({len(bake_objs)} objects)')
    for m in bake_mats:
        r, t = REC[m.name], targets[m.name]
        lit, shade, aux = read_px(t['lit']), read_px(t['shade']), read_px(t['aux'])
        cov = aux[..., 1] > 0.5
        if not cov.any():
            r['lit'] = r['shade'] = np.array(m.diffuse_color[:3])
            warn(f'{m.name}: bake covered no texels (zero-area UVs?), exported as a flat colour')
            continue
        L, S = to_lin(lit[..., :3][cov]), to_lin(shade[..., :3][cov])
        ok = L.mean(1) > 0.02
        r['lit_mean'] = L.mean(0)
        r['lit'] = None
        r['shade_mult'] = np.median(S[ok] / np.maximum(L[ok], 1e-4), 0) if ok.any() else np.ones(3)
        r['shade'] = S.mean(0)
        has_alpha = r['info']['alpha_mode'] != 'OPAQUE'
        rgba = np.dstack([lit[..., :3], aux[..., :1] if has_alpha else np.ones(cov.shape + (1,), np.float32)])
        rgba = dilate(rgba, cov)
        if not has_alpha:
            rgba[..., 3] = 1.0
        h, w = cov.shape
        img = bpy.data.images.new(r['file'] + '_albedo', w, h, alpha=has_alpha)
        img.pixels.foreach_set(rgba.astype(np.float32).ravel())
        path = os.path.join(TEX_DIR, r['file'] + '_albedo.png')
        img.filepath_raw = path
        img.file_format = 'PNG'
        img.save()
        bpy.data.images.remove(img)
        r['texture'] = path
        r['coverage'] = float(cov.mean())
    for t in targets.values():
        for im in t.values():
            bpy.data.images.remove(im)
    bpy.data.images.remove(dummy)
    log(f'albedo textures: {sum(1 for r in REC.values() if r["texture"])} written to {TEX_DIR}')


# ---------------------------------------------------------------- 6. plain Principled materials
def rewire(m, r):
    inf = r['info']
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    out.location = (400, 0)
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Metallic'].default_value = 0.0
    bsdf.inputs['Roughness'].default_value = 1.0
    bsdf.inputs['Specular IOR Level'].default_value = 0.0
    nt.links.new(bsdf.outputs[0], out.inputs['Surface'])
    mode = inf['alpha_mode']
    if r['texture']:
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.location = (-500, 0)
        tex.image = bpy.data.images.load(r['texture'], check_existing=True)
        tex.image.alpha_mode = 'STRAIGHT'
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        if mode == 'BLEND':
            nt.links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
        elif mode == 'MASK':  # same 1 - (a < cutoff) chain the glTF importer builds, so exporters read MASK back
            lt = nt.nodes.new('ShaderNodeMath')
            lt.operation = 'LESS_THAN'
            lt.inputs[1].default_value = inf['cutoff'] if inf['cutoff'] is not None else 0.5
            sub = nt.nodes.new('ShaderNodeMath')
            sub.operation = 'SUBTRACT'
            sub.inputs[0].default_value = 1.0
            lt.location, sub.location = (-250, -300), (-80, -300)
            nt.links.new(tex.outputs['Alpha'], lt.inputs[0])
            nt.links.new(lt.outputs[0], sub.inputs[1])
            nt.links.new(sub.outputs[0], bsdf.inputs['Alpha'])
        lit = r['lit_mean']
    else:
        lit = r['lit']
        bsdf.inputs['Base Color'].default_value = tuple(np.clip(lit, 0, None)) + (1.0,)
        if mode != 'OPAQUE':
            bsdf.inputs['Alpha'].default_value = inf['alpha_const']
    m.surface_render_method = 'BLENDED' if mode == 'BLEND' else 'DITHERED'
    m.diffuse_color = tuple(np.clip(lit, 0, 1)) + (1.0,)


for m in used_mats:
    rewire(m, REC[m.name])
for o in [o for o in scene.objects if o != arm and o not in meshes]:
    bpy.data.objects.remove(o)
bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
log(f'{len(used_mats)} materials rewired to Principled BSDF, unused data purged')


# ---------------------------------------------------------------- 7. stats
def ob_tris(ob):
    ob.data.calc_loop_triangles()
    return len(ob.data.loop_triangles)


tris = {ob.name: ob_tris(ob) for ob in meshes}
total = sum(tris.values())
if total > MAX_TRIS:
    warn(f'{total} triangles exceeds max_tris {MAX_TRIS}')
deform = [b.name for b in arm.data.bones if b.use_deform]
deform_set = set(deform)
MAX_INF = int(CFG.get('max_influences', 4))
limited = {}
for ob in meshes:  # engines skin with 4 weights: keep the 4 largest and renormalise so FBX and glTF agree
    gname = {g.index: g.name for g in ob.vertex_groups}
    over = []
    for v in ob.data.vertices:
        gs = sorted(((g.weight, g.group) for g in v.groups if g.weight > 0 and gname.get(g.group) in deform_set), reverse=True)
        if MAX_INF and len(gs) > MAX_INF:
            over.append((v.index, gs))
    for vi, gs in over:
        tot = sum(w for w, _ in gs[:MAX_INF]) or 1.0
        for _, gi in gs[MAX_INF:]:
            ob.vertex_groups[gi].remove([vi])
        for w, gi in gs[:MAX_INF]:
            ob.vertex_groups[gi].add([vi], w / tot, 'REPLACE')
    if over:
        limited[ob.name] = len(over)
if limited:
    log(f'bone influences limited to {MAX_INF} (largest kept, renormalised): {limited}')
if len(deform) > 255:
    warn(f'{len(deform)} deform bones (some mobile/VRChat targets cap at 255/256)')

# ---------------------------------------------------------------- 8. toon ramp threshold -> half-lambert border
if SUN <= 0:
    warn('no sun light in the scene: shade borders default to 0.5')


def half_lambert_border(inf):
    """Toon ramp threshold on the Shader-to-RGB diffuse value -> lilToon/UTS2 border on 0.5 * N.L + 0.5.
    Blender: diffuse = albedo * (sun * N.L / pi + ambient)."""
    if inf['border'] is None:
        return None
    if SUN <= 0:
        return 0.5
    ndl = (inf['border'] / max(inf['diffuse'], 1e-3) - AMB) * math.pi / SUN
    return round(0.5 + 0.5 * min(max(ndl, -1.0), 1.0), 4)


# ---------------------------------------------------------------- 9. unity_toon_materials.json
def rel(p):
    return os.path.relpath(p, OUT).replace(os.sep, '/') if p else None


mat_report, toon = [], {}
for m in used_mats:
    r, inf = REC[m.name], REC[m.name]['info']
    tex = r['texture']
    size = list(r['size']) if tex else None
    lit = r['lit_mean'] if tex else r['lit']
    shade_mult = r.get('shade_mult')
    if shade_mult is None:
        shade_mult = r['shade'] / np.maximum(r['lit'], 1e-4) if r['lit'] is not None else np.ones(3)
    shade_mult = np.clip(shade_mult, 0, 1)
    ol = OUTLINE.get(m.name, dict(enabled=False, width_m=0.0, colour=None, material=None))
    border = half_lambert_border(inf)
    toon_lit = inf['border'] is not None
    alpha = inf['alpha_const'] if inf['alpha_mode'] != 'OPAQUE' and not tex else 1.0
    mat_report.append(dict(name=m.name, objects=r['objects'], texture=rel(tex), texture_size=size,
                           texture_bytes=os.path.getsize(tex) if tex else None, alpha_mode=inf['alpha_mode'],
                           alpha_cutoff=inf['cutoff'], double_sided=not m.use_backface_culling, source_kind=inf['kind'],
                           base_colour=colour_json(lit), shade_multiply=colour_json(shade_mult),
                           shade_colour=colour_json(r['shade']), toon_ramp_threshold=inf['border'],
                           shade_border_half_lambert=border, outline=dict(ol, colour=colour_json(ol['colour']) if ol['colour'] else None)))
    main = colour_json(np.ones(3) if tex else lit, alpha)
    # textured: shade = albedo x multiply colour; flat colour: the absolute shade colour (no map to multiply)
    shade_c = colour_json(shade_mult if tex else r['shade'])['srgb'] if toon_lit else main['srgb']
    olc = colour_json(ol['colour']) if ol['colour'] else colour_json(np.zeros(3))
    cull = 0 if not m.use_backface_culling else 2
    mode = inf['alpha_mode']
    lil_shader = {'OPAQUE': 'lilToon', 'MASK': 'Hidden/lilToonCutout', 'BLEND': 'Hidden/lilToonTransparent'}[mode]
    if ol['enabled']:
        lil_shader = {'lilToon': 'Hidden/lilToonOutline', 'Hidden/lilToonCutout': 'Hidden/lilToonCutoutOutline',
                      'Hidden/lilToonTransparent': 'Hidden/lilToonTransparentOutline'}[lil_shader]
    uts = {'OPAQUE': 'Toon_DoubleShadeWithFeather', 'MASK': 'Toon_DoubleShadeWithFeather_Clipping',
           'BLEND': 'Toon_DoubleShadeWithFeather_TransClipping'}[mode]
    toon[m.name] = {
        'texture': rel(tex),
        'alpha_mode': mode,
        'lilToon': {
            'shader': lil_shader, '_MainTex': rel(tex), '_Color': main['srgb'],
            '_UseShadow': 1 if toon_lit else 0,
            '_ShadowColor': shade_c, '_ShadowColorTex': rel(tex), '_ShadowMainStrength': 0.0,
            '_ShadowBorder': border if border is not None else 0.5, '_ShadowBlur': 0.02, '_ShadowStrength': 1.0,
            '_Cutoff': inf['cutoff'] if mode == 'MASK' else None, '_Cull': cull,
            '_OutlineWidth': round(ol['width_m'] * 100, 4) if ol['enabled'] else 0.0,  # lilToon outline width is in cm
            '_OutlineColor': olc['srgb'],
        },
        'UTS2': {
            'shader': f'UnityChanToonShader/{uts}', 'urp_shader': 'Universal Render Pipeline/Toon',
            '_MainTex': rel(tex), '_BaseColor': main['srgb'], '_Use_BaseAs1st': 1 if tex else 0,
            '_Use_1stAs2nd': 1 if tex else 0, '_1st_ShadeColor': shade_c, '_2nd_ShadeColor': shade_c,
            '_BaseColor_Step': border if border is not None else 0.5, '_BaseShade_Feather': 0.0001,
            '_ShadeColor_Step': 0.0, '_1st2nd_Shades_Feather': 0.0001,
            '_Clipping_Level': inf['cutoff'] if mode == 'MASK' else None, '_CullMode': cull,
            '_Outline_Width': round(ol['width_m'] * 1000, 4) if ol['enabled'] else 0.0,  # UTS2 scales by 0.001 (~mm)
            '_Outline_Color': olc['srgb'],
        },
    }
toon_doc = {
    '_notes': [
        'Suggested starting values derived from the Blender EEVEE toon setup; colours are sRGB 0-1 (Unity inspector values).',
        'Textured materials: shade = albedo x shade colour (lilToon _ShadowColorTex = albedo x _ShadowColor; UTS2 uses the '
        'base map as 1st/2nd shade map via _Use_BaseAs1st/_Use_1stAs2nd, tinted by _1st/_2nd_ShadeColor). '
        'Flat-colour materials: the shade colour is absolute.',
        'Borders convert the Blender ramp threshold on the Shader-to-RGB diffuse value to the half-lambert '
        f'0.5*N.L+0.5 that both shaders use (sun strength {SUN:g}, ambient {AMB:.3f}); hard edges because the ramp is constant.',
        'Outline widths come from the removed Outline solidify thickness: lilToon in cm, UTS2 in its 0.001 unit.',
        '_ShadowMainStrength / _ShadowColorTex: if your lilToon version blends the main colour into the shadow itself, '
        'clear _ShadowColorTex instead of keeping both.',
    ],
    'light': LIGHT,
    'materials': toon,
}
json.dump(toon_doc, open(os.path.join(OUT, 'unity_toon_materials.json'), 'w', encoding='utf-8'), indent=1)

# Save the processed scene and export from a fresh load of it: exporting straight after the in-place edits
# above wrote FBX skin bind poses from stale evaluated data (mesh came back rotated 180 deg against its bones).
EXPORT_BLEND = os.path.join(OUT, f'{NAME}_export.blend')
arm_name, mesh_names = arm.name, [o.name for o in meshes]
bpy.context.preferences.filepaths.save_version = 0  # no .blend1 next to the export
bpy.ops.wm.save_as_mainfile(filepath=EXPORT_BLEND, compress=True)
bpy.ops.wm.open_mainfile(filepath=EXPORT_BLEND)
scene, vl = bpy.context.scene, bpy.context.view_layer
arm, meshes = bpy.data.objects[arm_name], [bpy.data.objects[n] for n in mesh_names]

# ---------------------------------------------------------------- 10. exports
def call_op(op, **kw):
    props = {p.identifier for p in op.get_rna_type().properties}
    drop = sorted(set(kw) - props)
    if drop:
        log(f'{op.idname_py()}: option(s) not in this Blender, skipped: {drop}')
    return op(**{k: v for k, v in kw.items() if k in props})


def select_export():
    for o in vl.objects:
        o.select_set(o == arm or o in meshes)
    vl.objects.active = arm
    vl.update()


EXPORTS, FAILED = {}, []
FBX_COMMON = dict(use_selection=True, object_types={'ARMATURE', 'MESH'}, use_mesh_modifiers=False, mesh_smooth_type='FACE',
                  use_tspace=False, use_custom_props=False, add_leaf_bones=False, use_armature_deform_only=True,
                  primary_bone_axis='Y', secondary_bone_axis='X', armature_nodetype='NULL', bake_anim=False,
                  path_mode='RELATIVE', embed_textures=False, axis_forward='-Z', axis_up='Y', global_scale=1.0,
                  apply_unit_scale=True)
FBX_FLAVOURS = {
    # Unity: unit scale baked into the hierarchy (scale 1, no 100x root) and the axis conversion baked into the
    # data, so the root has no -90 X rotation; the -Y facing character ends up facing Unity +Z.
    'unity': dict(apply_scale_options='FBX_SCALE_ALL', bake_space_transform=True),
    # Unreal: plain FBX units (UE converts m -> cm itself); armature node named "Armature" so UE drops it
    # instead of adding an extra root bone.
    'unreal': dict(apply_scale_options='FBX_SCALE_NONE', bake_space_transform=False),
}
for flav in FBX_TARGETS:
    if flav not in FBX_FLAVOURS:
        warn(f'unknown fbx flavour {flav!r}, expected {list(FBX_FLAVOURS)}')
        continue
    path = os.path.join(OUT, f'{NAME}.fbx' if flav == 'unity' else f'{NAME}_{flav}.fbx')
    arm_name = arm.name
    try:
        if flav == 'unreal' and arm.name != 'Armature':
            clash = bpy.data.objects.get('Armature')
            if clash is not None:
                clash.name = 'Armature_'
            arm.name = 'Armature'
        select_export()
        call_op(bpy.ops.export_scene.fbx, filepath=path, **FBX_COMMON, **FBX_FLAVOURS[flav])
        EXPORTS[f'fbx_{flav}'] = path
        log(f'FBX ({flav}) -> {path}')
    except Exception as e:  # noqa: BLE001 - report and carry on with the other formats
        FAILED.append(f'fbx_{flav}')
        warn(f'FBX {flav} export failed: {e}')
    finally:
        arm.name = arm_name

if CFG.get('gltf', True):
    path = os.path.join(OUT, f'{NAME}.glb')
    try:
        select_export()
        call_op(bpy.ops.export_scene.gltf, filepath=path, export_format='GLB', use_selection=True, export_yup=True,
                export_apply=False, export_texcoords=True, export_normals=True, export_tangents=False,
                export_materials='EXPORT', export_image_format='AUTO', export_skins=True, export_def_bones=True,
                export_leaf_bone=False, export_morph=True, export_morph_normal=True, export_animations=False,
                export_rest_position_armature=True, export_cameras=False, export_lights=False, export_extras=False)
        EXPORTS['glb'] = path
        log(f'GLB -> {path}')
    except Exception as e:  # noqa: BLE001
        FAILED.append('glb')
        warn(f'GLB export failed: {e}')


def enable_vrm_addon():
    if hasattr(bpy.types, 'EXPORT_SCENE_OT_vrm'):
        return True
    import addon_utils
    for mod in addon_utils.modules(refresh=True):
        short = mod.__name__.rsplit('.', 1)[-1]
        if short in ('vrm', 'io_scene_vrm', 'VRM_Addon_for_Blender') or short.startswith('VRM_Addon_for_Blender'):
            try:
                addon_utils.enable(mod.__name__, default_set=False)
            except Exception as e:  # noqa: BLE001
                log(f'VRM add-on {mod.__name__} failed to enable: {e}')
            if hasattr(bpy.types, 'EXPORT_SCENE_OT_vrm'):
                return True
    return False


VRM_NOTE = 'disabled in config'
if CFG.get('vrm', True):
    if not enable_vrm_addon():
        VRM_NOTE = 'skipped: VRM add-on not installed'
        log('VRM ' + VRM_NOTE)
    else:
        path = os.path.join(OUT, f'{NAME}.vrm')
        try:
            ext = arm.data.vrm_addon_extension
            ext.spec_version = '1.0'
            ext.vrm1.meta.vrm_name = NAME
            if not len(ext.vrm1.meta.authors):
                ext.vrm1.meta.authors.add().value = 'blender-char-pipeline'
            bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically(armature_object_name=arm.name)
            select_export()
            res = bpy.ops.export_scene.vrm(filepath=path, armature_object_name=arm.name, ignore_warning=True,
                                           export_invisibles=False, export_only_selections=True)
            if 'FINISHED' in res and os.path.exists(path):
                EXPORTS['vrm'] = path
                VRM_NOTE = 'exported (VRM 1.0, humanoid auto-assigned)'
                log(f'VRM -> {path}')
            else:
                VRM_NOTE = f'skipped: exporter returned {res} (humanoid bones not assignable?)'
                warn('VRM ' + VRM_NOTE)
        except Exception as e:  # noqa: BLE001
            VRM_NOTE = f'skipped: {e}'
            warn(f'VRM export failed: {e}')

if CFG.get('save_blend', True):
    EXPORTS['blend'] = EXPORT_BLEND
else:
    os.remove(EXPORT_BLEND)


# ---------------------------------------------------------------- 11. report.json
report = dict(
    source=os.path.abspath(BLEND), name=NAME, blender=bpy.app.version_string,
    config=dict(subsurf=SUBSURF, max_tris=MAX_TRIS, join=JOIN, max_texture=MAX_TEX, fbx=FBX_TARGETS),
    subsurf=subsurf_note,
    triangles=dict(total=total, budget=MAX_TRIS, per_object=tris),
    bones=dict(total=len(arm.data.bones), deform_exported=len(deform), armature=arm.name),
    shape_keys={ob.name: len(ob.data.shape_keys.key_blocks) - 1 for ob in meshes if ob.data.shape_keys},
    influences_limited=dict(max=MAX_INF, vertices=limited),
    materials=mat_report,
    textures={rel(r['texture']): list(r['size']) for r in REC.values() if r['texture']},
    outlines_removed=len(OUTLINE),
    exports={k: rel(v) for k, v in EXPORTS.items()},
    vrm=VRM_NOTE,
    failed=FAILED,
    warnings=WARN,
    seconds=round(time.time() - T0, 1),
)
# Unity HumanBodyBones -> exported bone name (Avatar configuration / VRChat humanoid mapping)
UNITY_HUMAN = {'hips': 'Hips', 'spine': 'Spine', 'chest': 'Chest', 'upper_chest': 'UpperChest', 'neck': 'Neck',
               'head': 'Head'}
for _s, _side in (('L', 'Left'), ('R', 'Right')):
    for _r, _u in (('eye', 'Eye'), ('shoulder', 'Shoulder'), ('upper_arm', 'UpperArm'), ('lower_arm', 'LowerArm'),
                   ('hand', 'Hand'), ('upper_leg', 'UpperLeg'), ('lower_leg', 'LowerLeg'), ('foot', 'Foot'), ('toes', 'Toes')):
        UNITY_HUMAN[f'{_r}.{_s}'] = _side + _u
    for _f, _u in (('thumb', 'Thumb'), ('index', 'Index'), ('middle', 'Middle'), ('ring', 'Ring'), ('little', 'Little')):
        UNITY_HUMAN[f'{_f}.{_s}'] = f'{_side}{_u}Proximal'
        UNITY_HUMAN[f'{_f}_tip.{_s}'] = f'{_side}{_u}Distal'
humanoid = {UNITY_HUMAN[r]: b for r, b in RIG.items() if r in UNITY_HUMAN and b in arm.data.bones}
json.dump(dict(unity=humanoid, roles=dict(RIG)), open(os.path.join(OUT, 'humanoid.json'), 'w', encoding='utf-8'),
          indent=1, ensure_ascii=False)
report['humanoid'] = dict(file='humanoid.json', mapped=len(humanoid),
                          missing=[UNITY_HUMAN[r] for r in ('hips', 'spine', 'chest', 'neck', 'head', 'upper_arm.L',
                                   'upper_arm.R', 'lower_arm.L', 'lower_arm.R', 'hand.L', 'hand.R', 'upper_leg.L',
                                   'upper_leg.R', 'lower_leg.L', 'lower_leg.R', 'foot.L', 'foot.R') if r not in RIG])
json.dump(report, open(os.path.join(OUT, 'report.json'), 'w', encoding='utf-8'), indent=1)
log(f'{total} tris, {len(deform)} deform bones, {len(used_mats)} materials, {len(WARN)} warnings -> {OUT}/report.json')
if FAILED:
    raise SystemExit(f'export failed for: {FAILED}')
log('done')
