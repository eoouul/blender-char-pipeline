# Turn an imported VRM/glTF base into an anime toon render setup:
#   toon materials (keeps textures), radial face normals, inverted-hull outlines, relaxed A-pose.
# Run: blender -b --factory-startup --python toonify_base.py -- <model.glb> <out_dir> [hide=a,b] [recolor=<preset>]
import bpy, math, os, sys, time
import numpy as np
from mathutils import Vector, Matrix

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
OPT = dict(a.split('=', 1) for a in argv[2:] if '=' in a)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import char_config, render_engine
CFG = char_config().get('toon', {})
HIDE = set(filter(None, OPT.get('hide', '').split(',')))
os.makedirs(os.path.join(OUT, 'renders'), exist_ok=True)

def glb_json(path):
    import json, struct
    with open(path, 'rb') as f:
        f.read(12)
        ln, _ = struct.unpack('<II', f.read(8))
        return json.loads(f.read(ln))


bpy.ops.wm.read_factory_settings(use_empty=True)
if SRC.lower().endswith('.fbx'):
    bpy.ops.import_scene.fbx(filepath=SRC)
else:
    bpy.ops.import_scene.gltf(filepath=SRC)
scene = bpy.context.scene
# VRM 0.x faces glTF -Z, which lands facing +Y in Blender: turn it around to face -Y.
if SRC.lower().endswith(('.glb', '.vrm')) and 'VRM' in glb_json(SRC).get('extensionsUsed', []):
    for ob in scene.objects:
        if ob.parent is None:
            ob.matrix_world = Matrix.Rotation(math.pi, 4, 'Z') @ ob.matrix_world
    bpy.context.view_layer.update()
    print('[toon] VRM0 model rotated to face -Y')

for ob in list(scene.objects):
    if ob.name in HIDE or (ob.type == 'MESH' and ob.name == 'Icosphere'):
        bpy.data.objects.remove(ob)
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
meshes = [o for o in scene.objects if o.type == 'MESH']

# delete=<substr,...>: drop faces whose material name contains any substring (e.g. a bow to replace)
DELETE = CFG.get('delete') or [k for k in OPT.get('delete', '').split(',') if k]
if DELETE:
    import bmesh
    for ob in meshes:
        bad = {i for i, m in enumerate(ob.data.materials) if m and any(k in m.name for k in DELETE)}
        if not bad:
            continue
        bm = bmesh.new(); bm.from_mesh(ob.data)
        faces = [f for f in bm.faces if f.material_index in bad]
        bmesh.ops.delete(bm, geom=faces, context='FACES')
        bm.to_mesh(ob.data); bm.free()
        print(f'[toon] deleted {len(faces)} faces from {ob.name}')

# ------------------------------------------------------------ bone lookup (VRoid / Seed-san / generic)
ALIASES = {
    'head': ['J_Bip_C_Head', 'head 1', 'head', 'Head', '頭', 'Bip001_Head', 'Bip001 Head'],
    'upper_arm.L': ['J_Bip_L_UpperArm', 'upper_arm.L', 'LeftUpperArm', '腕.L'],
    'upper_arm.R': ['J_Bip_R_UpperArm', 'upper_arm.R', 'RightUpperArm', '腕.R'],
    'forearm.L': ['J_Bip_L_LowerArm', 'forearm.L', 'LeftLowerArm', 'ひじ.L'],
    'forearm.R': ['J_Bip_R_LowerArm', 'forearm.R', 'RightLowerArm', 'ひじ.R'],
}


def bone(key):
    for n in ALIASES[key]:
        if n in arm.pose.bones:
            return arm.pose.bones[n]
    raise KeyError(key)


# ------------------------------------------------------------ toon materials
SHADE_TINT = tuple(CFG['shade_tint']) if 'shade_tint' in CFG else tuple(float(x) for x in OPT.get('shade', '0.80,0.74,0.86').split(','))

# Recolor presets: material-name substring -> sRGB gradient stops applied to the texture's
# normalized luminance (so the original painted detail survives under the new palette).
RECOLOR_PRESETS = {
    'silver': {
        'HAIR': ['#a3abc6', '#d3d8e8', '#eff1f8', '#ffffff'],
        'EyeIris': ['#1f2740', '#4b5a86', '#8fa2d2', '#dce4ff'],
        'Tops': ['#0e0e12', '#23232b', '#383844', '#55556a'],
    },
}
RECOLOR_PRESETS['ref'] = {
    'HAIR': ['#a9b0cc', '#d5dae9', '#eff1f8', '#ffffff'],
    'Tops': ['#121216', '#1b1b22', '#272730', '#363642'],
    'FaceEyeline': ['#3b2326', '#5a3330', '#73433c'],
    'FaceEyelash': ['#3b2326', '#5a3330', '#73433c'],
    'FaceBrow': ['#9d8f9c', '#b8acb6', '#cfc5cc'],
}
RECOLOR = CFG.get('palette') or RECOLOR_PRESETS.get(OPT.get('recolor', ''), {})


def srgb_to_lin(c):
    c = np.asarray(c, float)
    return np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)


def hexlin(h):
    h = h.lstrip('#')
    return tuple(srgb_to_lin([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])) + (1.0,)


def luminance_range(img):
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    px = px[px[:, 3] > 0.5]
    if len(px) == 0:
        return 0.0, 1.0
    lum = srgb_to_lin(px[:, :3]) @ np.array([0.2126, 0.7152, 0.0722])
    lo, hi = np.percentile(lum, [2, 98])
    return float(lo), float(max(hi, lo + 1e-3))


def recolor(nt, tex, stops):
    lo, hi = luminance_range(tex.image)
    bw = nt.nodes.new('ShaderNodeRGBToBW')
    mr = nt.nodes.new('ShaderNodeMapRange')
    mr.inputs['From Min'].default_value, mr.inputs['From Max'].default_value = lo, hi
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    while len(cr.elements) < len(stops):
        cr.elements.new(0.5)
    for i, (el, col) in enumerate(zip(cr.elements, stops)):
        el.position = i / (len(stops) - 1)
        el.color = hexlin(col)
    nt.links.new(tex.outputs['Color'], bw.inputs[0])
    nt.links.new(bw.outputs[0], mr.inputs['Value'])
    nt.links.new(mr.outputs['Result'], ramp.inputs['Fac'])
    return ramp.outputs['Color']


def first_image_into(node, socket_name):
    sock = node.inputs.get(socket_name)
    seen = set()
    stack = [l.from_node for l in sock.links] if sock else []
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        if n.type == 'TEX_IMAGE':
            return n
        for i in n.inputs:
            stack += [l.from_node for l in i.links]
    return None


def toonify(mat):
    nt = mat.node_tree
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is not None:
        color_in = bsdf.inputs['Base Color']
        tex = first_image_into(bsdf, 'Base Color')
        alpha_linked = bsdf.inputs['Alpha'].is_linked
        alpha_src = bsdf.inputs['Alpha'].links[0].from_socket if alpha_linked else None
        alpha_val = bsdf.inputs['Alpha'].default_value
    else:
        # KHR_materials_unlit import (VRM 0.x): Emission <- texture, alpha via mix shaders
        bsdf = next((n for n in nt.nodes if n.type == 'EMISSION'), None)
        if bsdf is None:
            return False
        color_in = bsdf.inputs['Color']
        tex = first_image_into(bsdf, 'Color')
        alpha_linked = bool(tex and tex.outputs['Alpha'].is_linked)
        alpha_src = tex.outputs['Alpha'] if alpha_linked else None
        alpha_val = 1.0
    if out is None:
        return False
    # VRoid/MToon materials link an (usually black) emission map, so only skip genuinely glowing parts.
    if 'emit' in mat.name.lower() or 'glow' in mat.name.lower():
        return False

    L = nt.links.new
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    cr.interpolation = 'EASE'          # narrow soft terminator instead of a hard step
    cr.elements[0].position, cr.elements[0].color = 0.09, (0, 0, 0, 1)
    cr.elements[1].position, cr.elements[1].color = 0.15, (1, 1, 1, 1)
    shade = nt.nodes.new('ShaderNodeMix'); shade.data_type = 'RGBA'; shade.blend_type = 'MULTIPLY'
    shade.inputs[0].default_value = 1.0
    shade.inputs[7].default_value = SHADE_TINT + (1,)
    fin = nt.nodes.new('ShaderNodeMix'); fin.data_type = 'RGBA'
    emi = nt.nodes.new('ShaderNodeEmission')
    if tex:
        # keep any factor/tint nodes between the texture and the shader (VRoid tints grey lash/brow maps)
        base_sock = color_in.links[0].from_socket if color_in.is_linked else tex.outputs['Color']
        for key, stops in RECOLOR.items():
            if key in mat.name:
                base_sock = recolor(nt, tex, stops)
                print(f'[toon] recolor {mat.name} -> {key}')
                break
    else:
        rgb = nt.nodes.new('ShaderNodeRGB')
        rgb.outputs[0].default_value = color_in.default_value
        base_sock = rgb.outputs[0]
    L(dif.outputs[0], s2r.inputs[0])
    L(s2r.outputs['Color'], ramp.inputs['Fac'])
    L(base_sock, shade.inputs[6])
    L(ramp.outputs['Color'], fin.inputs[0])
    L(shade.outputs[2], fin.inputs[6])
    L(base_sock, fin.inputs[7])
    L(fin.outputs[2], emi.inputs['Color'])
    shader = emi.outputs[0]
    if alpha_linked or alpha_val < 0.999:
        tr = nt.nodes.new('ShaderNodeBsdfTransparent')
        mix = nt.nodes.new('ShaderNodeMixShader')
        if alpha_src:
            L(alpha_src, mix.inputs[0])
        else:
            mix.inputs[0].default_value = alpha_val
        L(tr.outputs[0], mix.inputs[1]); L(shader, mix.inputs[2])
        shader = mix.outputs[0]
    L(shader, out.inputs['Surface'])
    # VRoid cutout-alpha maps everything, so only the layered face/eye decals skip the outline shell
    mat['toon_opaque'] = not any(k in mat.name for k in ('_EYE', '_FACE', 'Eye', 'Brow', 'Lash'))
    return True


for m in bpy.data.materials:
    if m.node_tree:
        toonify(m)

# ------------------------------------------------------------ face: radial normals from a point inside the skull
hb = bone('head')
head_pos = arm.matrix_world @ hb.bone.head_local
FACE_CENTER = head_pos + Vector((0, 0.01, 0.075))
emp = bpy.data.objects.new('FaceNormalCenter', None)
scene.collection.objects.link(emp)
emp.location = FACE_CENTER
emp.parent = arm
emp.parent_type = 'BONE'
emp.parent_bone = hb.name
emp.matrix_world = Matrix.Translation(FACE_CENTER)

skin_names = None
for ob in meshes:
    me = ob.data
    skin_idx = [i for i, m in enumerate(me.materials)
                if m and (skin_names and m.name in skin_names or (not skin_names and ('body' in m.name.lower() or 'skin' in m.name.lower() or 'face' in m.name.lower())))]
    if not skin_idx:
        continue
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    co = co @ np.array(ob.matrix_world)[:3, :3].T + np.array(ob.matrix_world)[:3, 3]
    in_face = np.zeros(len(me.vertices), bool)
    for p in me.polygons:
        if p.material_index in skin_idx:
            in_face[list(p.vertices)] = True
    d = co - np.array(FACE_CENTER)
    near = np.linalg.norm(d, axis=1) < 0.16
    sel = np.where(in_face & near & (co[:, 2] > head_pos.z - 0.06))[0]
    if len(sel) == 0:
        continue
    vg = ob.vertex_groups.new(name='FaceNormals')
    vg.add([int(i) for i in sel], 1.0, 'REPLACE')
    md = ob.modifiers.new('FaceNormals', 'NORMAL_EDIT')
    md.mode = 'RADIAL'
    md.target = emp
    md.vertex_group = 'FaceNormals'
    md.mix_factor = 0.85
    print(f'[toon] radial face normals on {ob.name}: {len(sel)} verts')

# ------------------------------------------------------------ outlines (inverted hull)
OL = bpy.data.materials.new('Outline')
OL.node_tree.nodes.clear()
o_out = OL.node_tree.nodes.new('ShaderNodeOutputMaterial')
o_em = OL.node_tree.nodes.new('ShaderNodeEmission')
o_em.inputs['Color'].default_value = (0.045, 0.035, 0.05, 1)
OL.node_tree.links.new(o_em.outputs[0], o_out.inputs['Surface'])
OL.use_backface_culling = True
OL.use_backface_culling_shadow = True
OL.use_fake_user = True   # only its per-material copies are assigned; build/polish/pose still need the base 'Outline'
NONE = bpy.data.materials.new('NoOutline')
NONE.node_tree.nodes.clear()
n_out = NONE.node_tree.nodes.new('ShaderNodeOutputMaterial')
n_tr = NONE.node_tree.nodes.new('ShaderNodeBsdfTransparent')
NONE.node_tree.links.new(n_tr.outputs[0], n_out.inputs['Surface'])
NONE.use_backface_culling = True

def albedo_mean(mat):
    """Rough average colour of a material's base texture (linear), for tinting its outline."""
    tex = next((n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None) if mat and mat.node_tree else None
    if tex is None:
        return np.array(mat.diffuse_color[:3]) if mat else np.ones(3)
    img = tex.image
    w, h = img.size
    px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(-1, 4)[::97]
    px = px[px[:, 3] > 0.5]
    col = srgb_to_lin(px[:, :3]).mean(0) if len(px) else np.ones(3)
    for key, stops in RECOLOR.items():          # recoloured parts: use the palette's middle tone
        if key in mat.name:
            col = np.array(hexlin(stops[len(stops) // 2])[:3])
    return col


OUTLINE_CACHE = {}


def outline_for(mat):
    if not (mat and mat.get('toon_opaque', False)):
        return NONE
    c = albedo_mean(mat)
    tint = tuple(np.round(np.clip(c * 0.28 + np.array([0.012, 0.010, 0.020]), 0, 1), 3))  # darker, slightly cool
    if tint not in OUTLINE_CACHE:
        m = OL.copy(); m.name = f'Outline.{mat.name}'
        next(n for n in m.node_tree.nodes if n.type == 'EMISSION').inputs['Color'].default_value = tint + (1,)
        OUTLINE_CACHE[tint] = m
    return OUTLINE_CACHE[tint]


for ob in meshes:
    mats = list(ob.data.materials)
    if not mats:
        continue
    for m in mats:
        ob.data.materials.append(outline_for(m))
    md = ob.modifiers.new('Outline', 'SOLIDIFY')
    md.thickness = 0.0015
    md.offset = 1
    md.use_flip_normals = True
    md.use_rim = False
    md.material_offset = len(mats)

# ------------------------------------------------------------ pose: T-pose -> relaxed A-pose
def rotate_bone_world(pb, axis, deg):
    bpy.context.view_layer.update()
    Mw = arm.matrix_world
    head = Mw @ pb.head
    R = Matrix.Translation(head) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-head)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


ARM_DEG = float(CFG.get('arm', OPT.get('arm', 68)))
if ARM_DEG != 0:
    rotate_bone_world(bone('upper_arm.L'), 'Y', ARM_DEG)
    rotate_bone_world(bone('upper_arm.R'), 'Y', -ARM_DEG)
    rotate_bone_world(bone('forearm.L'), 'Z', 12)
    rotate_bone_world(bone('forearm.R'), 'Z', -12)

# ------------------------------------------------------------ light / camera / render
sun_d = bpy.data.lights.new('Sun', 'SUN'); sun_d.energy = 3.0; sun_d.angle = math.radians(1.5)
sun = bpy.data.objects.new('Sun', sun_d); scene.collection.objects.link(sun)
sun.rotation_euler = Vector((0.40, 1.0, -0.55)).normalized().to_track_quat('-Z', 'Y').to_euler()
world = bpy.data.worlds.new('World'); scene.world = world
bg = world.node_tree.nodes.get('Background') or world.node_tree.nodes.new('ShaderNodeBackground')
bg.inputs[0].default_value = (0.06, 0.06, 0.07, 1)
cam_d = bpy.data.cameras.new('Cam'); cam_d.type = 'ORTHO'
cam = bpy.data.objects.new('Cam', cam_d); scene.collection.objects.link(cam); scene.camera = cam
scene.render.engine = 'BLENDER_EEVEE'
scene.eevee.taa_render_samples = 32
scene.view_settings.view_transform = 'Standard'
scene.render.film_transparent = True
TW, TH = 480, 720
scene.render.resolution_x, scene.render.resolution_y = TW, TH

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'base_toon.blend'))
render_engine(scene)   # check renders only; the saved file keeps EEVEE

top = max((o.matrix_world @ Vector(c)).z for o in meshes for c in o.bound_box)
mid = top * 0.5
VIEWS = [('front', 0, 3, (0, 0, mid), top * 1.08), ('three_quarter', 30, 6, (0, 0, mid), top * 1.08),
         ('side', 90, 2, (0, 0, mid), top * 1.08), ('face', 0, 2, tuple(head_pos + Vector((0, 0, 0.07))), 0.42),
         ('face_34', -30, 6, tuple(head_pos + Vector((0, 0, 0.07))), 0.42), ('face_side', 75, 3, tuple(head_pos + Vector((0, 0, 0.07))), 0.42)]
tiles = []
for name, az, el, tgt, scale in VIEWS:
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam_d.ortho_scale = scale
    path = os.path.join(OUT, 'renders', f'base_{name}.png')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(path)
    buf = np.empty(TW * TH * 4, np.float32); im.pixels.foreach_get(buf); buf = buf.reshape(TH, TW, 4)
    tiles.append(buf[..., :3] * buf[..., 3:] + 0.90 * (1 - buf[..., 3:]))
sheet = np.vstack([np.hstack(tiles[3:6]), np.hstack(tiles[0:3])])
sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
img = bpy.data.images.new('contact', sheet.shape[1], sheet.shape[0])
img.pixels.foreach_set(sheet.ravel())
img.filepath_raw = os.path.join(OUT, 'renders', 'base_contact.png'); img.file_format = 'PNG'; img.save()
print(f'[toon] done in {time.time() - T0:.1f}s')
