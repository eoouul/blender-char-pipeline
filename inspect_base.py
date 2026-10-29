# Import a VRM/glTF base and dump its structure + quick renders.
# Run: blender -b --factory-startup --python inspect_base.py -- <model.glb> <out_dir>
import bpy, math, os, sys
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SRC)
scene = bpy.context.scene

for ob in scene.objects:
    line = f"{ob.type:9s} {ob.name!r}"
    if ob.type == 'MESH':
        me = ob.data
        bb = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        lo = [min(v[i] for v in bb) for i in range(3)]
        hi = [max(v[i] for v in bb) for i in range(3)]
        line += f" verts={len(me.vertices)} mats={[m.name for m in me.materials]}"
        line += f" bbox=({lo[0]:.3f},{lo[1]:.3f},{lo[2]:.3f})-({hi[0]:.3f},{hi[1]:.3f},{hi[2]:.3f})"
        if me.shape_keys:
            line += f" shapekeys={len(me.shape_keys.key_blocks)}:{[k.name for k in me.shape_keys.key_blocks][:12]}"
    if ob.type == 'ARMATURE':
        line += f" bones={len(ob.data.bones)}"
    print(line)
arm = next((o for o in scene.objects if o.type == 'ARMATURE'), None)
if arm:
    for b in arm.data.bones:
        h = arm.matrix_world @ b.head_local
        print(f"  BONE {b.name:28s} head=({h.x:.3f},{h.y:.3f},{h.z:.3f})")
for m in bpy.data.materials:
    tex = [n.image.name for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image] if m.node_tree else []
    print(f"MAT {m.name!r} tex={tex}")

cam_d = bpy.data.cameras.new('Cam'); cam_d.type = 'ORTHO'
cam = bpy.data.objects.new('Cam', cam_d); scene.collection.objects.link(cam); scene.camera = cam
sun_d = bpy.data.lights.new('Sun', 'SUN'); sun_d.energy = 3
sun = bpy.data.objects.new('Sun', sun_d); scene.collection.objects.link(sun)
sun.rotation_euler = Vector((0.4, 1.0, -0.55)).normalized().to_track_quat('-Z', 'Y').to_euler()
scene.render.engine = 'BLENDER_EEVEE'
scene.render.resolution_x, scene.render.resolution_y = 600, 900
scene.view_settings.view_transform = 'Standard'
for name, az in (('base_front', 0), ('base_side', 90)):
    a = math.radians(az)
    d = Vector((math.sin(a), -math.cos(a), 0.05))
    cam.location = Vector((0, 0, 0.85)) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam_d.ortho_scale = 1.9
    scene.render.filepath = os.path.join(OUT, name + '.png')
    bpy.ops.render.render(write_still=True)
