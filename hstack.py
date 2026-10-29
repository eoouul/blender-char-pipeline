import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
tiles = []
for f in a[1:]:
    im = bpy.data.images.load(f); w, h = im.size
    p = np.empty(w*h*4, np.float32); im.pixels.foreach_get(p); p = p.reshape(h, w, 4)
    tiles.append(p[..., :3] * p[..., 3:] + (1 - p[..., 3:]))
H = min(t.shape[0] for t in tiles)
tiles = [t[:H] for t in tiles]
s = np.hstack(tiles); s = np.concatenate([s, np.ones(s.shape[:2] + (1,))], 2).astype(np.float32)
o = bpy.data.images.new('o', s.shape[1], s.shape[0]); o.pixels.foreach_set(s.ravel()); o.filepath_raw = a[0]; o.file_format = 'PNG'; o.save()
