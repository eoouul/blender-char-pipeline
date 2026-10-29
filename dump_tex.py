# Save selected textures of a glb to PNG (composited on grey) for inspection.
import bpy, sys, os, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=a[0])
os.makedirs(a[1], exist_ok=True)
for im in bpy.data.images:
    if not any(k in im.name for k in a[2].split(',')): continue
    w, h = im.size
    px = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(px); px = px.reshape(h, w, 4)
    rgb = px[..., :3] * px[..., 3:] + 0.5 * (1 - px[..., 3:])
    o = bpy.data.images.new('o', w, h); o.pixels.foreach_set(np.concatenate([rgb, np.ones((h, w, 1))], 2).astype(np.float32).ravel())
    o.filepath_raw = os.path.join(a[1], im.name + '.png'); o.file_format = 'PNG'; o.save()
    print('TEX', im.name, w, h)
