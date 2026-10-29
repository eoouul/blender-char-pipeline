import bpy, sys, numpy as np
argv = sys.argv[sys.argv.index("--")+1:]
out, files = argv[0], argv[1:]
tiles=[]
for f in files:
    im=bpy.data.images.load(f); w,h=im.size; b=np.empty(w*h*4,np.float32); im.pixels.foreach_get(b); b=b.reshape(h,w,4)
    tiles.append(b[...,:3]*b[...,3:]+0.9*(1-b[...,3:]))
s=np.hstack(tiles); s=np.concatenate([s,np.ones(s.shape[:2]+(1,))],2).astype(np.float32)
img=bpy.data.images.new('s',s.shape[1],s.shape[0]); img.pixels.foreach_set(s.ravel()); img.filepath_raw=out; img.file_format='PNG'; img.save()
