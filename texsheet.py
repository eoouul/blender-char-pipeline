import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]
tiles = []
for f in a[1:]:
    im = bpy.data.images.load(f); im.scale(512, 512)
    p = np.empty(512 * 512 * 4, np.float32); im.pixels.foreach_get(p); p = p.reshape(512, 512, 4)
    tiles.append(p[..., :3] * p[..., 3:] + 0.5 * (1 - p[..., 3:]))
s = np.hstack(tiles); s = np.concatenate([s, np.ones(s.shape[:2] + (1,))], 2).astype(np.float32)
o = bpy.data.images.new('o', s.shape[1], s.shape[0]); o.pixels.foreach_set(s.ravel()); o.filepath_raw = a[0]; o.file_format = 'PNG'; o.save()
