# One-off: stamp garment grid sizes onto a blend built before build_game.py recorded them.
import bpy, sys
a = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=a[0])
for name, g in (('Coat', [34, 64]), ('Sleeve.L', [22, 22]), ('Sleeve.R', [22, 22]), ('Hood', [16, 56])):
    ob = bpy.data.objects.get(name)
    if ob and len(ob.data.vertices) == g[0] * g[1]:
        ob['grid'] = g
        print('stamped', name)
bpy.ops.wm.save_mainfile()
