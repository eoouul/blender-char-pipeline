# Base-model import for the toon stage: VRoid/VRM/glTF, Unity FBX (BOOTH / VRChat avatars), or a .blend, then the
# character.json "import" block: delete/hide objects, metre scale, facing -Y, role tags (body/face/hair meshes),
# missing-texture relink and per-material base textures, and the canonical bone-role map (rig_map.py).
#
#   "import": {
#     "collection": "Avatar",              .blend: append this collection (default: every object in the file)
#     "armature": "Armature",              which armature drives the character (default: the one with most bones)
#     "scale": "auto" | 0.01,              auto: power of ten that makes the model 0.5-3 m tall
#     "forward": "auto" | "-Y" | "+Y" | "+X" | "-X",   the direction the model faces after import (auto: VRM 0.x
#                                          metadata, else the left/right bone names against left = +X)
#     "delete": ["^Armature_Old$"], "hide": ["(?i)^shadow"],    object-name regexes (deleted / kept but hidden)
#     "separate": {"Body": {"(?i)cloth|shirt": "Body_Clothes"}},   move faces of matching materials into their own
#                                          mesh (body and default clothes in one mesh: measure / hide them apart)
#     "body_mesh": "Body", "face_mesh": "Body", "hair_mesh": ["Hair_Front", "Hair_Back"],   names or regexes
#     "hair_materials": "(?i)hair", "skin_materials": "(?i)body|skin|face",
#     "texture_dir": "base/my_avatar/Textures",   find textures the FBX references but did not embed
#     "textures": {"(?i)^body": "base/my_avatar/Textures/body.png"},  material regex -> base colour texture
#     "bones": {"upper_chest": "Spine2"},  role -> bone overrides for rig_map
#     "fbx_options": {"automatic_bone_orientation": true}   passed to the FBX importer
#   }
import bpy, json, math, os, re, struct
from mathutils import Matrix, Vector

import rig_map

LEGACY_ROLE_NAMES = {'body': ['Body'], 'face': ['Face'], 'hair': ['Hair001']}
HAIR_MATERIALS = r'HAIR|(?i:hair)'
SKIN_MATERIALS = r'(?i)body|skin|face'


def glb_json(path):
    with open(path, 'rb') as f:
        if f.read(4) != b'glTF':
            f.seek(0)
            return json.load(f) if path.lower().endswith('.gltf') else {}
        f.read(8)
        ln, _ = struct.unpack('<II', f.read(8))
        return json.loads(f.read(ln))


def _names(v):
    return [v] if isinstance(v, str) else list(v or [])


def name_matches(name, patterns):
    for p in _names(patterns):
        if name == p:
            return True
        try:
            if re.fullmatch(p, name) or (p.startswith('(?i)') and re.fullmatch(p, name)):
                return True
        except re.error:
            pass
    return False


def _resolve(root, p):
    return p if os.path.isabs(p) else os.path.join(root, p)


# ------------------------------------------------------------------------------------------- file readers
def _read_blend(path, collection=None):
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if collection:
            if collection not in src.collections:
                raise SystemExit(f"import.collection '{collection}' not in {path} (has: {list(src.collections)[:20]})")
            dst.collections = [collection]
        else:
            dst.objects = list(src.objects)
    scene = bpy.context.scene
    if collection:
        coll = dst.collections[0]
        scene.collection.children.link(coll)
    else:
        for ob in dst.objects:
            if ob is not None and ob.type in ('MESH', 'ARMATURE', 'EMPTY'):
                scene.collection.objects.link(ob)


def read_file(path, icfg):
    ext = os.path.splitext(path)[1].lower()
    if ext == '.fbx':
        opts = dict(use_anim=False, ignore_leaf_bones=False, use_custom_normals=True)
        opts.update(icfg.get('fbx_options') or {})
        bpy.ops.import_scene.fbx(filepath=path, **opts)
    elif ext == '.blend':
        _read_blend(path, icfg.get('collection'))
    else:
        bpy.ops.import_scene.gltf(filepath=path)
    return glb_json(path) if ext in ('.glb', '.vrm', '.gltf') else {}


# ------------------------------------------------------------------------------------------- transforms
def _height(meshes):
    zs = [(o.matrix_world @ Vector(c)).z for o in meshes for c in o.bound_box]
    return (max(zs) - min(zs)) if zs else 0.0


def _roots(scene):
    return [o for o in scene.objects if o.parent is None]


def rotate_z(scene, deg):
    R = Matrix.Rotation(math.radians(deg), 4, 'Z')
    for ob in _roots(scene):
        ob.matrix_world = R @ ob.matrix_world
    bpy.context.view_layer.update()


def needs_apply(objs):
    """True when an object carries scale or a non-vertical rotation (Unity FBX: 90 deg X, 0.01 scale)."""
    for o in objs:
        m = o.matrix_world.to_3x3()
        if any(abs(s - 1) > 1e-4 for s in o.matrix_world.to_scale()):
            return True
        if abs(m[2][2] - 1) > 1e-4:
            return True
    return False


def apply_transforms(scene, objs):
    """Bake object rotation/scale into the data (armature rest pose + meshes incl. shape keys)."""
    for o in objs:
        if o.type == 'MESH' and o.data.users > 1:
            o.data = o.data.copy()
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.hide_set(False); o.hide_viewport = False
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    with bpy.context.temp_override(selected_editable_objects=objs, selected_objects=objs, active_object=objs[0]):
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.update()


# ------------------------------------------------------------------------------------------- textures
def relink_textures(tex_dir, log):
    if not tex_dir or not os.path.isdir(tex_dir):
        return
    index = {}
    for dp, _, files in os.walk(tex_dir):
        for f in files:
            index.setdefault(f.lower(), os.path.join(dp, f))
            index.setdefault(os.path.splitext(f)[0].lower(), os.path.join(dp, f))
    for im in bpy.data.images:
        if im.packed_file or im.source != 'FILE':
            continue
        p = bpy.path.abspath(im.filepath)
        if p and os.path.exists(p) and im.has_data:
            continue
        base = os.path.basename(p.replace('\\', '/')).lower() or im.name.lower()
        hit = index.get(base) or index.get(os.path.splitext(base)[0])
        if hit:
            im.filepath = hit
            im.reload()
            log(f'texture relinked: {im.name} -> {hit}')


_ALPHA = {}


def has_alpha(img):
    """True when some pixels are clearly transparent (not just an unused alpha channel)."""
    if img.name not in _ALPHA:
        import numpy as np
        w, h = img.size
        if img.channels < 4 or w * h == 0:
            _ALPHA[img.name] = False
        else:
            px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px)
            _ALPHA[img.name] = bool((px[3::4] < 0.5).mean() > 0.001)
    return _ALPHA[img.name]


def assign_textures(table, root, log):
    """Material regex -> image: wire it into the Principled base colour (FBX exports without textures)."""
    for pat, path in (table or {}).items():
        p = _resolve(root, path)
        if not os.path.exists(p):
            log(f'texture for {pat!r} not found: {p}')
            continue
        img = bpy.data.images.load(p, check_existing=True)
        for m in bpy.data.materials:
            if not m.node_tree or not re.search(pat, m.name):
                continue
            nt = m.node_tree
            bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
            if bsdf is None:
                out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None) or nt.nodes.new('ShaderNodeOutputMaterial')
                bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
                nt.links.new(bsdf.outputs[0], out.inputs['Surface'])
            tex = nt.nodes.new('ShaderNodeTexImage'); tex.image = img
            for l in list(bsdf.inputs['Base Color'].links):
                nt.links.remove(l)
            nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
            if has_alpha(img) and not bsdf.inputs['Alpha'].is_linked:   # cutout / overlay textures keep their alpha
                nt.links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
            log(f'base texture {os.path.basename(p)} -> material {m.name}')


def separate(ob, rules, log):
    """Split faces whose material matches a regex into a new mesh object (shape keys / weights kept)."""
    import bmesh
    for pat, new_name in rules.items():
        slots = {i for i, m in enumerate(ob.data.materials) if m and re.search(pat, m.name)}
        if not slots:
            log(f'WARNING import.separate {ob.name}: no material matches {pat!r}')
            continue
        dup = ob.copy(); dup.data = ob.data.copy(); dup.name = new_name; dup.data.name = new_name
        for c in ob.users_collection:
            c.objects.link(dup)
        for target, keep in ((dup, True), (ob, False)):
            bm = bmesh.new(); bm.from_mesh(target.data)
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if (f.material_index in slots) != keep], context='FACES')
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
            bm.to_mesh(target.data); bm.free()
        log(f'separated {len(dup.data.polygons)} faces ({pat}) from {ob.name} into {new_name}')


# ------------------------------------------------------------------------------------------- roles
def _pick(meshes, patterns):
    return [o for o in meshes if name_matches(o.name, patterns)]


def tag_roles(meshes, arm, rig, icfg, log):
    """ob['pipe_roles'] = 'body', 'face', 'hair' (comma list): the meshes later stages measure / edit."""
    roles = {}
    for role, key in (('body', 'body_mesh'), ('face', 'face_mesh'), ('hair', 'hair_mesh')):
        if icfg.get(key):
            roles[role] = _pick(meshes, icfg[key])
            if not roles[role]:
                log(f'WARNING import.{key} {icfg[key]!r} matches no mesh (have: {[o.name for o in meshes]})')
        else:
            roles[role] = [o for o in meshes if o.name in LEGACY_ROLE_NAMES[role]]
    skinned = [o for o in meshes if any(m.type == 'ARMATURE' for m in o.modifiers) or o.parent == arm]
    if not roles['body'] and skinned:
        # the mesh spanning most of the height, weighted by vertex count (the body, not a shoe or a hair card)
        roles['body'] = [max(skinned, key=lambda o: _height([o]) ** 2 * len(o.data.vertices))]
    if not roles['face']:
        keyed = [o for o in meshes if o.data.shape_keys and len(o.data.shape_keys.key_blocks) > 1]
        if keyed:
            roles['face'] = [max(keyed, key=lambda o: len(o.data.shape_keys.key_blocks))]
    if not roles['hair']:
        hm = re.compile(icfg.get('hair_materials') or HAIR_MATERIALS)
        roles['hair'] = [o for o in meshes if o not in roles['body'] and (
            re.search(r'(?i)hair|髪', o.name) or
            (o.data.materials and sum(1 for m in o.data.materials if m and hm.search(m.name)) * 2 > len(o.data.materials)))]
    for o in meshes:
        r = [k for k, v in roles.items() if o in v]
        if r:
            o['pipe_roles'] = ','.join(r)
    log('roles: ' + ', '.join(f'{k}={[o.name for o in v]}' for k, v in roles.items()))
    return roles


# ------------------------------------------------------------------------------------------- main entry
def import_base(src, cfg, root, log=print, hide_names=()):
    """Import + normalise the base. Returns (arm, visible meshes, rig map)."""
    icfg = cfg.get('import') or {}
    gltf = read_file(src, icfg)
    scene = bpy.context.scene
    vrm0 = 'VRM' in gltf.get('extensionsUsed', [])
    # VRM 0.x faces glTF -Z, which lands facing +Y in Blender: turn it around to face -Y.
    forward = icfg.get('forward', 'auto')
    if vrm0 and forward == 'auto':
        rotate_z(scene, 180)
        print('[toon] VRM0 model rotated to face -Y')
        forward = '-Y'
    for ob in list(scene.objects):
        if ob.name in hide_names or (ob.type == 'MESH' and ob.name == 'Icosphere') or name_matches(ob.name, icfg.get('delete')):
            bpy.data.objects.remove(ob)
    for src_name, rules in (icfg.get('separate') or {}).items():
        if src_name in scene.objects:
            separate(scene.objects[src_name], rules, log)
        else:
            log(f'WARNING import.separate: no object {src_name!r}')
    for ob in scene.objects:
        if name_matches(ob.name, icfg.get('hide')):
            ob.hide_render = True; ob.hide_viewport = True
            log(f'hidden: {ob.name}')
    arms = [o for o in scene.objects if o.type == 'ARMATURE']
    if not arms:
        raise SystemExit('import: no armature in ' + src)
    arm = next((o for o in arms if o.name == icfg.get('armature')), None) or max(arms, key=lambda o: len(o.data.bones))
    meshes = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]

    # metres: scale by a power of ten when the model is not 0.5-3 m tall (cm FBX), or by import.scale
    sc = icfg.get('scale', 'auto')
    h = _height(meshes)
    if sc == 'auto':
        sc = 1.0
        while h * sc > 3.0:
            sc /= 10
        while 0 < h * sc < 0.5:
            sc *= 10
    if abs(sc - 1) > 1e-9:
        S = Matrix.Scale(sc, 4)
        for ob in _roots(scene):
            ob.matrix_world = S @ ob.matrix_world
        bpy.context.view_layer.update()
        log(f'scaled x{sc:g} ({h:.3f} -> {h * sc:.3f} m)')
    objs = [arm] + [o for o in scene.objects if o.type == 'MESH']
    if needs_apply(objs):
        apply_transforms(scene, objs)
        log('object rotation/scale applied (armature + meshes)')
    # feet on the floor
    z0 = min((o.matrix_world @ Vector(c)).z for o in meshes for c in o.bound_box) if meshes else 0.0
    if abs(z0) > 0.02 and not vrm0:
        for ob in _roots(scene):
            ob.matrix_world = Matrix.Translation((0, 0, -z0)) @ ob.matrix_world
        bpy.context.view_layer.update()
        log(f'moved {-z0:+.3f} m to stand on z=0')

    humanoid = rig_map.vrm_humanoid(gltf) if gltf else {}
    rig = rig_map.from_armature(arm, icfg.get('bones'), humanoid)
    if forward == 'auto':
        side = rig_map._sides_consistent(rig.sk, rig)
        if side == 'mirrored':
            forward = '+Y'
            log('left/right bones are mirrored against left = +X: the model faces +Y')
    turn = {'-Y': 0, '+Y': 180, '+X': -90, '-X': 90, 'auto': 0}[forward]
    if turn:
        rotate_z(scene, turn)
        log(f'rotated {turn} deg to face -Y')
        rig = rig_map.from_armature(arm, icfg.get('bones'), humanoid)
    rig_map.store(arm, rig)
    log('rig: ' + rig_map.describe(rig))

    relink_textures(_resolve(root, icfg['texture_dir']) if icfg.get('texture_dir') else None, log)
    assign_textures(icfg.get('textures'), root, log)
    for o in scene.objects:
        if o.type == 'MESH':
            o['base_mesh'] = True              # parts stage: base meshes are named by rules, not garment prefixes
    tag_roles(meshes, arm, rig, icfg, log)
    return arm, meshes, rig


# ------------------------------------------------------------------------------------------- later stages
def role_objects(scene, role):
    """Meshes tagged with a role by the toon stage (VRoid files from before tagging: Body / Face / Hair001)."""
    tagged = [o for o in scene.objects if o.type == 'MESH' and role in str(o.get('pipe_roles', '')).split(',')]
    if tagged:
        return tagged
    return [scene.objects[n] for n in LEGACY_ROLE_NAMES[role] if n in scene.objects]


def hair_materials(scene, cfg=None):
    """Hair materials: names matching import.hair_materials, plus materials used only by hair meshes."""
    icfg = (cfg or {}).get('import') or {}
    rx = re.compile(icfg.get('hair_materials') or HAIR_MATERIALS)
    hair = set(role_objects(scene, 'hair'))
    users = {}
    for o in scene.objects:
        if o.type == 'MESH':
            for m in o.data.materials:
                if m:
                    users.setdefault(m.name, set()).add(o)
    out = []
    for m in bpy.data.materials:
        if rx.search(m.name) or (m.name in users and users[m.name] <= hair and hair):
            out.append(m)
    return out
