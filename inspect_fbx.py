# Import an FBX reference model, report structure/poly budget, assign its textures, quick toon renders.
import bpy, sys, os, math, numpy as np
from mathutils import Vector
a = sys.argv[sys.argv.index("--") + 1:]
SRC, TEXDIR, OUT = a[0], a[1], a[2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=SRC)
sc = bpy.context.scene
tris = 0
for ob in sc.objects:
    line = f"{ob.type:9s} {ob.name!r}"
    if ob.type == 'MESH':
        me = ob.data
        t = sum(len(p.vertices) - 2 for p in me.polygons); tris += t
        bb = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        lo = [min(v[i] for v in bb) for i in range(3)]; hi = [max(v[i] for v in bb) for i in range(3)]
        line += f" verts={len(me.vertices)} tris={t} mats={[m.name for m in me.materials if m]} uv={len(me.uv_layers)}"
        line += f" bbox=({lo[0]:.2f},{lo[1]:.2f},{lo[2]:.2f})-({hi[0]:.2f},{hi[1]:.2f},{hi[2]:.2f})"
        if me.shape_keys: line += f" shapekeys={len(me.shape_keys.key_blocks)}"
        line += f" vgroups={len(ob.vertex_groups)}"
    if ob.type == 'ARMATURE':
        line += f" bones={len(ob.data.bones)} first={[b.name for b in ob.data.bones][:12]}"
    print(line)
print('TOTAL TRIS', tris)
for m in bpy.data.materials:
    print('MAT', m.name, [n.image.name for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image] if m.node_tree else None)
for f in sorted(os.listdir(TEXDIR)):
    im = bpy.data.images.load(os.path.join(TEXDIR, f)); print('TEX', f, im.size[:])
