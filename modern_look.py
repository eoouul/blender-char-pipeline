# Preview the character with a current-gen anime game look instead of flat cel shading:
# rim light, hair specular band, cast shadows, thinner outlines, perspective camera, bloom + grading.
# Run: blender -b --factory-startup --python modern_look.py -- <blend> <out_dir> <reference image>
import bpy, math, os, sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import get_px, save_sheet, lin

a = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = a[0], a[1], a[2]
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
head = arm.matrix_world @ arm.pose.bones['J_Bip_C_Head'].head


def render(path, w, h):
    scene.render.resolution_x, scene.render.resolution_y = w, h
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    p = get_px(path)
    return p[..., :3] * p[..., 3:] + (1 - p[..., 3:])


cam = scene.camera
def ortho_view():
    cam.data.type = 'ORTHO'
    d = Vector((math.sin(math.radians(-20)), -math.cos(math.radians(-20)), 0.07)).normalized()
    tgt = head + Vector((0, 0, -0.30))
    cam.location = tgt + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam.data.ortho_scale = 0.98


ref = bpy.data.images.load(REF); RW, RH = ref.size
p = np.empty(RW * RH * 4, np.float32); ref.pixels.foreach_get(p); refpx = p.reshape(RH, RW, 4)[..., :3]
scene.render.film_transparent = True
ortho_view()
before = render(os.path.join(OUT, 'look_before.png'), RW, RH)

# ---------------------------------------------------------------- shaders: rim light + hair specular on every toon ramp
for m in bpy.data.materials:
    if not m.node_tree or m.name.startswith('Outline'):
        continue
    nt = m.node_tree
    emi = next((n for n in nt.nodes if n.type == 'EMISSION'), None)
    ramp = next((n for n in nt.nodes if n.type == 'VALTORGB' and n.inputs['Fac'].is_linked
                 and n.inputs['Fac'].links[0].from_node.type == 'SHADERTORGB'), None)
    if emi is None or ramp is None or not emi.inputs['Color'].is_linked:
        continue
    L = nt.links.new
    src = emi.inputs['Color'].links[0].from_socket
    lw = nt.nodes.new('ShaderNodeLayerWeight'); lw.inputs['Blend'].default_value = 0.35
    rim = nt.nodes.new('ShaderNodeMapRange'); rim.interpolation_type = 'SMOOTHSTEP'
    rim.inputs['From Min'].default_value, rim.inputs['From Max'].default_value = 0.55, 0.85
    L(lw.outputs['Facing'], rim.inputs['Value'])
    lit = nt.nodes.new('ShaderNodeRGBToBW'); L(ramp.outputs['Color'], lit.inputs[0])
    rim_amt = nt.nodes.new('ShaderNodeMath'); rim_amt.operation = 'MULTIPLY'
    L(rim.outputs['Result'], rim_amt.inputs[0]); L(lit.outputs[0], rim_amt.inputs[1])
    scale = nt.nodes.new('ShaderNodeMath'); scale.operation = 'MULTIPLY'; scale.inputs[1].default_value = 0.45
    L(rim_amt.outputs[0], scale.inputs[0])
    add = nt.nodes.new('ShaderNodeMix'); add.data_type = 'RGBA'; add.blend_type = 'SCREEN'
    add.inputs[7].default_value = lin('#dfe6ff')
    L(scale.outputs[0], add.inputs[0]); L(src, add.inputs[6])
    out = add.outputs[2]
    if 'HAIR' in m.name.upper():
        # anisotropic-looking specular band: thin highlight where the surface faces the light at a grazing camera angle
        geo = nt.nodes.new('ShaderNodeNewGeometry')
        sep = nt.nodes.new('ShaderNodeSeparateXYZ'); L(geo.outputs['Position'], sep.inputs[0])
        band = nt.nodes.new('ShaderNodeMapRange'); band.interpolation_type = 'SMOOTHSTEP'
        hz = head.z + 0.06
        band.inputs['From Min'].default_value, band.inputs['From Max'].default_value = hz - 0.02, hz + 0.005
        band2 = nt.nodes.new('ShaderNodeMapRange'); band2.interpolation_type = 'SMOOTHSTEP'
        band2.inputs['From Min'].default_value, band2.inputs['From Max'].default_value = hz + 0.03, hz + 0.008
        L(sep.outputs['Z'], band.inputs['Value']); L(sep.outputs['Z'], band2.inputs['Value'])
        b = nt.nodes.new('ShaderNodeMath'); b.operation = 'MULTIPLY'
        L(band.outputs['Result'], b.inputs[0]); L(band2.outputs['Result'], b.inputs[1])
        b2 = nt.nodes.new('ShaderNodeMath'); b2.operation = 'MULTIPLY'; L(b.outputs[0], b2.inputs[0]); L(lit.outputs[0], b2.inputs[1])
        b3 = nt.nodes.new('ShaderNodeMath'); b3.operation = 'MULTIPLY'; b3.inputs[1].default_value = 0.7; L(b2.outputs[0], b3.inputs[0])
        spec = nt.nodes.new('ShaderNodeMix'); spec.data_type = 'RGBA'; spec.blend_type = 'SCREEN'
        spec.inputs[7].default_value = (1, 1, 1, 1)
        L(b3.outputs[0], spec.inputs[0]); L(out, spec.inputs[6]); out = spec.outputs[2]
    L(out, emi.inputs['Color'])

# ---------------------------------------------------------------- outlines: thinner, and thinner still on the face
for o in scene.objects:
    for md in getattr(o, 'modifiers', []):
        if md.name == 'Outline':
            md.thickness *= 0.55 if o.name not in ('Face', 'Body') else 0.4

# ---------------------------------------------------------------- lights: key with soft cast shadows + cool fill from behind
sun = next((o for o in scene.objects if o.type == 'LIGHT'), None)
if sun:
    sun.data.angle = math.radians(3)
    sun.data.use_shadow = True
    sun.rotation_euler = Vector((0.55, 1.0, -0.75)).normalized().to_track_quat('-Z', 'Y').to_euler()
scene.eevee.use_shadows = True if hasattr(scene.eevee, 'use_shadows') else None

# ---------------------------------------------------------------- camera: perspective, longish lens, slight low angle
cam.data.type = 'PERSP'
cam.data.lens = 85
d = Vector((math.sin(math.radians(-22)), -math.cos(math.radians(-22)), 0.02)).normalized()
tgt = head + Vector((0, 0, -0.30))
cam.location = tgt + d * 2.45
cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()

# ---------------------------------------------------------------- post: soft bloom + grading via compositor
scene.use_nodes = True
ct = scene.compositing_node_group if hasattr(scene, 'compositing_node_group') else scene.node_tree
if ct is None:
    ct = bpy.data.node_groups.new('Comp', 'CompositorNodeTree'); scene.compositing_node_group = ct
for n in list(ct.nodes):
    ct.nodes.remove(n)
rl = ct.nodes.new('CompositorNodeRLayers')
try:
    glare = ct.nodes.new('CompositorNodeGlare')
    for k, v in (('glare_type', 'BLOOM'), ('quality', 'HIGH'), ('threshold', 0.85), ('size', 7), ('mix', -0.75)):
        if hasattr(glare, k):
            setattr(glare, k, v)
        elif k in glare.inputs:
            glare.inputs[k].default_value = v
    ct.links.new(rl.outputs['Image'], glare.inputs[0]); last = glare.outputs[0]
except Exception as e:
    print('[look] bloom unavailable:', e); last = rl.outputs['Image']
try:
    cb = ct.nodes.new('CompositorNodeColorBalance')
    ct.links.new(last, cb.inputs['Image']); last = cb.outputs[0]
    for k, v in (('gain', (1.02, 1.0, 1.04, 1)), ('lift', (1.0, 1.0, 1.02, 1))):
        if hasattr(cb, k):
            setattr(cb, k, v)
except Exception as e:
    print('[look] grading unavailable:', e)
try:
    outn = ct.nodes.new('NodeGroupOutput')
    if not ct.interface.items_tree:
        ct.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    ct.links.new(last, outn.inputs[0])
except Exception as e:
    try:
        outn = ct.nodes.new('CompositorNodeComposite'); ct.links.new(last, outn.inputs[0])
    except Exception as e2:
        print('[look] compositor output unavailable:', e, e2)

after = render(os.path.join(OUT, 'look_after.png'), RW, RH)
save_sheet([np.hstack([refpx, before, after])], os.path.join(OUT, 'look_compare.png'))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_look.blend'))
print('[look] done')
