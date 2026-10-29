# Dump facts about a .blend (or a set of images) as JSON for tests/run_smoke.py to assert on.
#   blender -b --factory-startup --python tests/inspect_blend.py -- blend <file.blend> <out.json>
#   blender -b --factory-startup --python tests/inspect_blend.py -- images <out.json> <img.png> ...
#   blender -b --factory-startup --python tests/inspect_blend.py -- glb <file.glb> <out.json>
import bpy, json, sys
import numpy as np

argv = sys.argv[sys.argv.index('--') + 1:]
MODE = argv[0]


def img_stats(im, data=False):
    if data:
        im.colorspace_settings.name = 'Non-Color'
    w, h = im.size
    if w == 0 or h == 0:
        return {'size': [w, h]}
    p = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(p)
    p = p.reshape(-1, 4)
    m = p[:, 3] > 0.5
    rgb = p[m, :3] if m.any() else p[:, :3]
    return {'size': [w, h], 'depth': im.depth, 'alpha_cover': float(m.mean()),
            'mean': float(rgb.mean()), 'std': float(rgb.std()), 'min': float(rgb.min()), 'max': float(rgb.max())}


if MODE == 'images':
    out, paths = argv[1], argv[2:]
    res = {}
    for pth in paths:
        im = bpy.data.images.load(pth)
        res[pth] = img_stats(im, data='depthraw' in pth)
        bpy.data.images.remove(im)
    json.dump(res, open(out, 'w'), indent=1)
    sys.exit(0)

BLEND, OUT = argv[1], argv[2]
if MODE == 'glb':      # re-import an exported .glb into an empty scene
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=BLEND)
else:
    bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
objs = {}
for ob in scene.objects:
    d = {'type': ob.type, 'parent': ob.parent.name if ob.parent else None,
         'parent_type': ob.parent_type, 'parent_bone': ob.parent_bone or None,
         'hide_render': ob.hide_render, 'collections': [c.name for c in ob.users_collection],
         'props': {k: ob[k] for k in ('part', 'part_category', 'pipe_roles') if k in ob},
         'modifiers': [{'name': m.name, 'type': m.type, 'object': getattr(getattr(m, 'object', None), 'name', None)}
                       for m in ob.modifiers]}
    if ob.type == 'MESH':
        me = ob.data
        d['verts'] = len(me.vertices)
        d['faces'] = len(me.polygons)
        d['materials'] = [m.name if m else None for m in me.materials]
        used = np.zeros(len(me.materials), int)
        if len(me.polygons) and len(me.materials):
            mi = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get('material_index', mi)
            used = np.bincount(mi, minlength=len(me.materials))
        d['faces_per_material'] = {(m.name if m else str(i)): int(used[i]) for i, m in enumerate(me.materials)}
        d['vertex_groups'] = len(ob.vertex_groups)
        weighted = np.zeros(len(me.vertices), bool)
        for v in me.vertices:
            if any(g.weight > 1e-4 for g in v.groups):
                weighted[v.index] = True
        d['weighted_fraction'] = float(weighted.mean()) if len(me.vertices) else 0.0
        d['uv_layers'] = len(me.uv_layers)
        if me.shape_keys:
            d['shape_keys'] = {k.name: float(k.value) for k in me.shape_keys.key_blocks}
        imgs = []
        for m in me.materials:
            if m and m.node_tree:
                imgs += [n.image.name for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
        d['images'] = imgs
    if ob.type == 'ARMATURE':
        d['bones'] = [b.name for b in ob.data.bones]
        d['rig_map'] = json.loads(ob['rig_map']) if 'rig_map' in ob.keys() else {}
    objs[ob.name] = d
proj = {i.name: img_stats(i) for i in bpy.data.images if i.name.endswith('_proj')}
json.dump({'engine': scene.render.engine, 'objects': objs, 'materials': [m.name for m in bpy.data.materials],
           'proj_images': proj}, open(OUT, 'w'), indent=1)
