# Render a 4-view turnaround of a .blend: blender -b --python quick_turn.py -- <blend> <out.png> [az,az,..]
import bpy, os, sys
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet
a = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=a[0])
azs = [float(x) for x in (a[2] if len(a) > 2 else '0,-35,90,180').split(',')]
obs = [o for o in bpy.context.scene.objects if o.type == 'MESH' and not o.hide_render]
top = max((o.matrix_world @ Vector(c)).z for o in obs for c in o.bound_box)
tmp = os.path.splitext(a[1])[0]
save_sheet([np.hstack([shoot(f'{tmp}_{i}.png', (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for i, az in enumerate(azs)])], a[1])
for i in range(len(azs)):
    os.remove(f'{tmp}_{i}.png')
