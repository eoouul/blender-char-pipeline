# Tile same-size PNGs into a grid: blender -b --python grid_sheet.py -- <out.png> <cols> <img>...
import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
out, cols, files = a[0], int(a[1]), a[2:]
tiles = []
for f in files:
    im = bpy.data.images.load(f); w, h = im.size
    p = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(p); p = p.reshape(h, w, 4)
    tiles.append((p[..., :3] * p[..., 3:] + 0.92 * (1 - p[..., 3:]))[::-1])
h, w = tiles[0].shape[:2]
rows = (len(tiles) + cols - 1) // cols
sheet = np.full((rows * h, cols * w, 3), 0.92, np.float32)
for i, t in enumerate(tiles):
    r, c = divmod(i, cols); sheet[r*h:(r+1)*h, c*w:(c+1)*w] = t
sheet = np.concatenate([sheet[::-1], np.ones(sheet.shape[:2] + (1,), np.float32)], 2)
img = bpy.data.images.new('g', sheet.shape[1], sheet.shape[0]); img.pixels.foreach_set(sheet.ravel()); img.filepath_raw = out; img.file_format = 'PNG'; img.save()
