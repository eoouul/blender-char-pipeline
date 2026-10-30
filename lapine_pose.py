# Pose the restyled Lapine like the reference illustration (hands behind the back, head tilt, surprised face)
# and render a side-by-side with the reference.
# Run: blender -b --factory-startup --python lapine_pose.py -- <lapine_style.blend> <reference image> <out_dir>
import bpy, math, os, sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet

a = sys.argv[sys.argv.index("--") + 1:]
BLEND, REF, OUT = a[0], a[1], a[2]
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')

EXPR = {'Face_Mesh': {'Mouth_O': 0.35, 'Mouth_Small': 0.2, 'Eyebrow_Sad_L': 0.45, 'Eyebrow_Sad_R': 0.45, 'Eye_Open_L': 0.25, 'Eye_Open_R': 0.25},
        'Eyebrow_Mesh': {'Eyebrow_Mesh_Sad_L': 0.45, 'Eyebrow_Mesh_Sad_R': 0.45},
        'Eye_Mesh': {'Eye_Mesh_Open_L': 0.25, 'Eye_Mesh_Open_R': 0.25}}
for on, keys in EXPR.items():
    o = bpy.data.objects.get(on)
    if o and o.data.shape_keys:
        for k, v in keys.items():
            kb = o.data.shape_keys.key_blocks.get(k)
            if kb:
                kb.value = v


def bw(name):
    return arm.matrix_world @ arm.pose.bones[name].head


def rot_world(name, axis, deg):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[name]; Mw = arm.matrix_world; h = Mw @ pb.head
    R = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


def aim(name, child, direction):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[name]; Mw = arm.matrix_world
    h, t = Mw @ pb.head, Mw @ arm.pose.bones[child].head
    q = (t - h).normalized().rotation_difference(Vector(direction).normalized())
    pb.matrix = Mw.inverted() @ (Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h)) @ Mw @ pb.matrix
    bpy.context.view_layer.update()


# the style stage already rotated the arms into an A-pose; hands behind the back, slight twist and head tilt
for side, sx in (('L', 1), ('R', -1)):
    aim(f'{side}_UpperArm', f'{side}_LowerArm', (sx * 0.22, 0.30, -0.93))
    aim(f'{side}_LowerArm', f'{side}_Hand', (-sx * 0.40, 0.60, -0.70))
rot_world('Spine', 'Z', -5)
for name, axis, deg in (('Neck', 'Y', 4), ('Head', 'Y', 6), ('Head', 'Z', -8), ('Head', 'X', -3)):
    rot_world(name, axis, deg)

ref = bpy.data.images.load(REF); RW, RH = ref.size
p = np.empty(RW * RH * 4, np.float32); ref.pixels.foreach_get(p); refpx = p.reshape(RH, RW, 4)[..., :3]
head = bw('Head')
match = shoot(os.path.join(OUT, 'pose_match.png'), (head.x, head.y, head.z - 0.28), -20, 4, 0.92, RW, RH, bg=1.0)
save_sheet([np.hstack([refpx, match])], os.path.join(OUT, 'pose_compare.png'))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'lapine_posed.blend'))
print('[pose] done')
