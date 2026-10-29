import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
tiles = []
for f in a[1:]:
    im = bpy.data.images.load(f); w, h = im.size
    p = np.empty(w*h*4, np.float32); im.pixels.foreach_get(p); p = p.reshape(h, w, 4)
    if w != 1024:
        k = 1024 // w; p = np.repeat(np.repeat(p, k, 0), k, 1)
    tiles.append(p[:, :1024])
s = np.vstack(tiles[::-1]).astype(np.float32)
o = bpy.data.images.new('o', s.shape[1], s.shape[0]); o.pixels.foreach_set(s.ravel()); o.filepath_raw = a[0]; o.file_format='PNG'; o.save()
