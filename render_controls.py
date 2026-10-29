# Render ControlNet guide images (depth + toon colour) of the character for AI repainting.
# Views are packed side by side into one sheet so a single generation stays consistent across views.
# Run: blender -b --factory-startup --python render_controls.py -- <char.blend> <out_dir> [views=0,90,180] [slot=512x1024]
import bpy, math, os, sys
import numpy as np
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT = argv[0], argv[1]
OPT = dict(a.split('=', 1) for a in argv[2:] if '=' in a)
VIEWS = [float(v) for v in OPT.get('views', '0,90,180').split(',')]
SW, SH = (int(x) for x in OPT.get('slot', '512x1024').split('x'))
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')

# relaxed A-pose for design sheets (arms ~25 deg off the body)
if OPT.get('apose', '1') == '1':
    for side, sx in (('L', 1), ('R', -1)):
        pb = arm.pose.bones.get(f'J_Bip_{side}_UpperArm')
        if pb is None:
            continue
        bpy.context.view_layer.update()
        Mw = arm.matrix_world
        h = Mw @ pb.head
        R = Matrix.Translation(h) @ Matrix.Rotation(math.radians(sx * 65), 4, 'Y') @ Matrix.Translation(-h)
        pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()

meshes = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]
top = max((o.matrix_world @ Vector(c)).z for o in meshes for c in o.bound_box)
cam = scene.camera
cam.data.type = 'ORTHO'
cam.data.ortho_scale = top * 1.04
scene.render.resolution_x, scene.render.resolution_y = SW, SH
scene.render.film_transparent = True

# depth material override: white = near, black = far (ControlNet depth convention)
dm = bpy.data.materials.new('DepthOverride')
nt = dm.node_tree
nt.nodes.clear()
out = nt.nodes.new('ShaderNodeOutputMaterial')
cd = nt.nodes.new('ShaderNodeCameraData')
mr = nt.nodes.new('ShaderNodeMapRange')
emi = nt.nodes.new('ShaderNodeEmission')
nt.links.new(cd.outputs['View Z Depth'], mr.inputs['Value'])
nt.links.new(mr.outputs['Result'], emi.inputs['Color'])
nt.links.new(emi.outputs[0], out.inputs['Surface'])


def get_px(path):
    im = bpy.data.images.load(path)
    w, h = im.size
    p = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(p)
    bpy.data.images.remove(im)
    return p.reshape(h, w, 4)


def outlines(on):
    for o in meshes:
        for md in o.modifiers:
            if md.name == 'Outline':
                md.show_render = on


depth_tiles, color_tiles = [], []
for az in VIEWS:
    a = math.radians(az)
    d = Vector((math.sin(a), -math.cos(a), 0.0))
    tgt = Vector((0, 0, top / 2))
    cam.location = tgt + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    # depth range: tight around the character for good contrast
    mr.inputs["From Min"].default_value = 5.0
    mr.inputs["From Max"].default_value = 7.0
    mr.inputs['To Min'].default_value = 0.0
    mr.inputs['To Max'].default_value = 1.0
    outlines(False)
    scene.view_layers[0].material_override = dm
    p = os.path.join(OUT, f'depth_{int(az)}.png'); scene.render.filepath = p
    bpy.ops.render.render(write_still=True)
    px = get_px(p)
    v, m = px[..., 0], px[..., 3] > 0.5
    lo, hi = np.percentile(v[m], [1, 99])
    dn = np.where(m, 1.0 - 0.8 * np.clip((v - lo) / max(hi - lo, 1e-4), 0, 1), 0.0)   # near=1, far=0.2
    depth_tiles.append(dn[..., None])
    scene.view_layers[0].material_override = None
    outlines(True)
    p = os.path.join(OUT, f'color_{int(az)}.png'); scene.render.filepath = p
    bpy.ops.render.render(write_still=True)
    px = get_px(p)
    color_tiles.append(px[..., :3] * px[..., 3:] + 1.0 * (1 - px[..., 3:]))


def save(arr, name):
    if arr.shape[2] == 1:
        arr = np.repeat(arr, 3, 2)
    arr = np.concatenate([arr, np.ones(arr.shape[:2] + (1,))], 2).astype(np.float32)
    img = bpy.data.images.new(name, arr.shape[1], arr.shape[0])
    img.pixels.foreach_set(arr.ravel()); img.filepath_raw = os.path.join(OUT, name + '.png'); img.file_format = 'PNG'; img.save()


save(np.hstack(depth_tiles), 'sheet_depth')
save(np.hstack(color_tiles), 'sheet_color')
print('[controls] done', len(VIEWS), 'views')
