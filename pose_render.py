# Pose a built character like the reference illustration and render comparison sheets.
# Run: blender -b --factory-startup --python pose_render.py -- <blend> <out_dir> <reference image> [tag]
import bpy, math, os, sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet, get_px

a = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = a[0], a[1], a[2]
TAG = a[3] if len(a) > 3 else 'final'
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')


def bh(n):
    return np.array(arm.matrix_world @ arm.pose.bones[n].head)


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


obs = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]
top = max((o.matrix_world @ Vector(c)).z for o in obs for c in o.bound_box)
rest = [shoot(os.path.join(OUT, f'{TAG}_rest_{az}.png'), (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for az in (0, -35, 90, 180)]
save_sheet([np.hstack(rest)], os.path.join(OUT, f'{TAG}_rest_turnaround.png'))

arm.pose.bones['J_Bip_C_Head'].scale = (1.07, 1.07, 1.07)
rot_world('J_Bip_C_Spine', 'Z', -5)
for side, sx in (('L', 1), ('R', -1)):
    aim(f'J_Bip_{side}_UpperArm', f'J_Bip_{side}_LowerArm', (sx * 0.20, 0.32, -0.93))
    aim(f'J_Bip_{side}_LowerArm', f'J_Bip_{side}_Hand', (-sx * 0.42, 0.62, -0.66))
    aim(f'J_Bip_{side}_Hand', f'J_Bip_{side}_Middle1', (-sx * 0.55, 0.45, -0.70))
for name, axis, deg in (('J_Bip_C_Neck', 'Y', 4), ('J_Bip_C_Head', 'Y', 6), ('J_Bip_C_Head', 'Z', -8), ('J_Bip_C_Head', 'X', -3)):
    rot_world(name, axis, deg)
ref = bpy.data.images.load(REF); RW, RH = ref.size
p = np.empty(RW * RH * 4, np.float32); ref.pixels.foreach_get(p); refpx = p.reshape(RH, RW, 4)[..., :3]
head = bh('J_Bip_C_Head')
match = shoot(os.path.join(OUT, f'{TAG}_pose_match.png'), (head[0], head[1], head[2] - 0.30), -20, 4, 0.98, RW, RH, bg=1.0)
save_sheet([np.hstack([refpx, match])], os.path.join(OUT, f'{TAG}_pose_compare.png'))
print('[pose] done')
