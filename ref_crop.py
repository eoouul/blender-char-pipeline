# Crop a region of the reference image (pixel coords from top-left) and save it scaled up.
# Run: blender -b --factory-startup --python ref_crop.py -- <img> <out.png> x0 y0 x1 y1 scale
import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
im = bpy.data.images.load(a[0]); W, H = im.size
px = np.empty(W * H * 4, np.float32); im.pixels.foreach_get(px); px = px.reshape(H, W, 4)[::-1]   # top-down
x0, y0, x1, y1, sc = map(int, a[2:7])
crop = px[y0:y1, x0:x1]
crop = np.repeat(np.repeat(crop, sc, 0), sc, 1)[::-1].copy()
out = bpy.data.images.new('crop', crop.shape[1], crop.shape[0], alpha=True)
out.pixels.foreach_set(crop.ravel()); out.filepath_raw = a[1]; out.file_format = 'PNG'; out.save()
print('size', W, H)
