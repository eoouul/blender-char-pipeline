# Quick 4-view look at a standalone mesh file (glb/obj/fbx): blender -b --python render_mesh.py -- <mesh> <out.png>
import bpy, sys, os, math
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet, toon, add_outline, flat
a = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
ext = os.path.splitext(a[0])[1].lower()
{'.glb': bpy.ops.import_scene.gltf, '.gltf': bpy.ops.import_scene.gltf, '.fbx': bpy.ops.import_scene.fbx}.get(ext, bpy.ops.wm.obj_import)(filepath=a[0])
sc = bpy.context.scene
obs = [o for o in sc.objects if o.type == 'MESH']
m = toon('Preview', '#f2f2f6', '#b9bcd2', thr=0.1); ol = flat('Outline', '#3b3346'); ol.use_backface_culling = True
for o in obs:
    o.data.materials.clear(); o.data.materials.append(m)
    o.data.polygons.foreach_set('use_smooth', np.ones(len(o.data.polygons), bool))
    add_outline(o, ol, 0.004)
pts = np.vstack([np.array([o.matrix_world @ Vector(c) for c in o.bound_box]) for o in obs])
ctr = (pts.min(0) + pts.max(0)) / 2; size = (pts.max(0) - pts.min(0)).max() * 1.1
cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam')); sc.collection.objects.link(cam); sc.camera = cam
sun = bpy.data.objects.new('Sun', bpy.data.lights.new('Sun', 'SUN')); sc.collection.objects.link(sun); sun.data.energy = 3
sun.rotation_euler = Vector((0.4, 1.0, -0.55)).normalized().to_track_quat('-Z', 'Y').to_euler()
w = bpy.data.worlds.new('W'); sc.world = w
sc.render.engine = 'BLENDER_EEVEE'; sc.view_settings.view_transform = 'Standard'; sc.render.film_transparent = True
tmp = os.path.splitext(a[1])[0]
tiles = [shoot(f'{tmp}_{i}.png', tuple(ctr), az, 8, size, 420, 420) for i, az in enumerate((0, -40, 90, 180))]
save_sheet([np.hstack(tiles)], a[1])
for i in range(4): os.remove(f'{tmp}_{i}.png')
print('[mesh]', sum(len(o.data.vertices) for o in obs), 'verts', (pts.max(0) - pts.min(0)).round(3))
