# Preview a lilToon/UTS-style VRChat avatar FBX with a simple two-tone toon (Color + ShadowColor textures),
# hiding the baked outline/shadow helper meshes and alternate outfit pieces.
# Run: blender -b --factory-startup --python lapine_preview.py -- <fbx> <tex_dir> <out_dir> [white] [hide=regex]
import bpy, math, os, re, sys
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet, lin

a = sys.argv[sys.argv.index("--") + 1:]
FBX, TEX, OUT = a[0], a[1], a[2]
WHITE = 'white' in a[3:]
HIDE = next((x.split('=', 1)[1] for x in a[3:] if x.startswith('hide=')), r'Outline|FakeShadow|BathTowel|Heel|Transparent')
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=FBX)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
for o in list(scene.objects):
    if o.type == 'MESH' and re.search(HIDE, o.name):
        bpy.data.objects.remove(o)
meshes = [o for o in scene.objects if o.type == 'MESH']

img_cache = {}


def img(name):
    for d in ([os.path.join(TEX, 'White')] if WHITE else []) + [TEX]:
        for n in ((('White_' + name) if d.endswith('White') else name),):
            p = os.path.join(d, n + '.tga')
            if os.path.exists(p):
                if p not in img_cache:
                    img_cache[p] = bpy.data.images.load(p)
                return img_cache[p]
    return None


def tex_for(mat_name):
    """Material name -> (Color, ShadowColor) texture base names, following the package's naming."""
    base = re.sub(r'_(Outline.*|Emission)$', '', mat_name)
    m = re.match(r'(Body|Bunny|Cloth|Face|Hair|Other|Eff)_M(?:_(Skin|Tights))?', base)
    if not m:
        return None, None
    kind, var = m.group(1), m.group(2)
    suf = f'_{var}' if var else ''
    return img(f'{kind}_Tex_Color{suf}'), img(f'{kind}_Tex_ShadowColor{suf}')


def toon(mat):
    col, sh = tex_for(mat.name)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    if col is None:
        tr = nt.nodes.new('ShaderNodeBsdfTransparent'); nt.links.new(tr.outputs[0], out.inputs['Surface'])
        mat.blend_method = 'CLIP' if hasattr(mat, 'blend_method') else None
        return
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
    if m.node_tree is None:
        m.use_nodes = True
    if m.node_tree:
        toon(m)

ol = bpy.data.materials.new('Outline'); ol.node_tree.nodes.clear()
oo = ol.node_tree.nodes.new('ShaderNodeOutputMaterial'); oe = ol.node_tree.nodes.new('ShaderNodeEmission')
oe.inputs['Color'].default_value = lin('#3a3340'); ol.node_tree.links.new(oe.outputs[0], oo.inputs['Surface']); ol.use_backface_culling = True
for o in meshes:
    if re.search(r'Eye|Eyebrow|Line_Mesh', o.name):
        continue
    n = len(o.data.materials)
    for _ in range(n):
        o.data.materials.append(ol)
    md = o.modifiers.new('Outline', 'SOLIDIFY'); md.thickness = 0.0012; md.offset = 1
    md.use_flip_normals = True; md.use_rim = False; md.material_offset = n

pts = np.vstack([np.array([o.matrix_world @ Vector(c) for c in o.bound_box]) for o in meshes])
lo, hi = pts.min(0), pts.max(0)
print('[lapine] meshes', [o.name for o in meshes])
print('[lapine] bounds', lo.round(3), hi.round(3))
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam')); scene.collection.objects.link(cam); scene.camera = cam
sun = bpy.data.objects.new('Sun', bpy.data.lights.new('Sun', 'SUN')); scene.collection.objects.link(sun); sun.data.energy = 3
sun.rotation_euler = Vector((0.4, 1.0, -0.55)).normalized().to_track_quat('-Z', 'Y').to_euler()
scene.world = bpy.data.worlds.new('W')
scene.render.engine = 'BLENDER_EEVEE'; scene.view_settings.view_transform = 'Standard'; scene.render.film_transparent = True
head0 = arm.matrix_world @ arm.pose.bones['Head'].head
H = head0.z * 1.16; ctr = (0.0, head0.y, H / 2 - 0.02)   # frame from the skeleton (mesh bound boxes are in cm local space)
# the avatar faces +Y or -Y depending on export; pick the side where the face mesh sits
face = next((o for o in meshes if o.name.startswith('Face')), None)
front = -1.0
if face is not None:
    fy = np.mean([(face.matrix_world @ v.co).y for v in face.data.vertices[:2000]]) if False else None
head = arm.matrix_world @ arm.pose.bones['Head'].head
tag = 'white' if WHITE else 'orig'
tiles = [shoot(os.path.join(OUT, f'{tag}_{az}.png'), tuple(ctr), az, 3, H * 1.05, 420, 640) for az in (0, -35, 90, 180)]
face_t = shoot(os.path.join(OUT, f'{tag}_face.png'), (head.x, head.y, head.z + 0.06), -25, 3, 0.36, 640, 640)[:, 110:530]
save_sheet([np.hstack(tiles + [face_t])], os.path.join(OUT, f'{tag}_sheet.png'))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, f'lapine_{tag}.blend'))
print('[lapine] done')
