# Geometry / weight / material fingerprint of a .blend or .glb, for "did this refactor change the output?" checks.
#   blender -b --factory-startup --python tests/fingerprint.py -- <file.blend|file.glb> <out.json>
#   python3 tests/fingerprint.py --diff a.json b.json          (no Blender: prints what differs)
# Per mesh: vertex/face counts, hashes of world-space vertex positions (1e-6 m), per-group weights (1e-6),
# face material indices and UVs, shape keys (names, values, positions), modifiers and parenting; per armature:
# bone names, rest heads/tails; per image: size + pixel hash (packed / generated textures such as iris, blush).
import hashlib, json, sys


def _h(arr):
    import numpy as np
    return hashlib.sha1(np.ascontiguousarray(arr).tobytes()).hexdigest()[:16]


def blender_main(src, out):
    import bpy
    import numpy as np
    if src.lower().endswith(('.glb', '.gltf')):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=src)
    else:
        bpy.ops.wm.open_mainfile(filepath=src)
    scene = bpy.context.scene
    res = {'objects': {}, 'images': {}}
    q = lambda a, s=1e6: np.round(np.asarray(a, float) * s).astype(np.int64)
    for ob in sorted(scene.objects, key=lambda o: o.name):
        d = {'type': ob.type, 'parent': ob.parent.name if ob.parent else None, 'parent_type': ob.parent_type,
             'parent_bone': ob.parent_bone or None, 'hide_render': ob.hide_render,
             'matrix': _h(q(np.array(ob.matrix_world))),
             'modifiers': [[m.name, m.type] for m in ob.modifiers]}
        if ob.type == 'MESH':
            me = ob.data
            co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
            d['verts'], d['faces'] = len(me.vertices), len(me.polygons)
            d['co'] = _h(q(co))
            mi = np.empty(len(me.polygons), np.int32); me.polygons.foreach_get('material_index', mi)
            d['face_mats'] = _h(mi)
            fv = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', fv)
            d['topology'] = _h(fv)
            d['materials'] = [m.name if m else None for m in me.materials]
            d['uv'] = {}
            for uv in me.uv_layers:
                a = np.empty(len(me.loops) * 2); uv.data.foreach_get('uv', a)
                d['uv'][uv.name] = _h(q(a))
            groups = {g.index: g.name for g in ob.vertex_groups}
            W = {n: np.zeros(len(me.vertices)) for n in groups.values()}
            for v in me.vertices:
                for g in v.groups:
                    if g.group in groups:
                        W[groups[g.group]][v.index] = g.weight
            d['groups'] = {n: _h(q(w)) for n, w in sorted(W.items()) if w.any()}
            if me.shape_keys:
                ks = {}
                for k in me.shape_keys.key_blocks:
                    a = np.empty(len(k.data) * 3); k.data.foreach_get('co', a)
                    ks[k.name] = [round(k.value, 6), _h(q(a))]
                d['shape_keys'] = ks
            d['custom'] = {k: str(ob[k]) for k in ob.keys() if k in ('grid', 'part', 'part_category', 'trim_edges')}
        if ob.type == 'ARMATURE':
            bones = ob.data.bones
            d['bones'] = [b.name for b in bones]
            d['rest'] = _h(q([list(b.head_local) + list(b.tail_local) for b in bones]))
            d['pose'] = _h(q([list(np.array(p.matrix_basis).ravel()) for p in ob.pose.bones]))
        res['objects'][ob.name] = d
    for im in sorted(bpy.data.images, key=lambda i: i.name):
        w, h = im.size
        if w * h == 0 or not (im.packed_file or im.source == 'GENERATED' or im.has_data):
            continue
        p = np.empty(w * h * 4, np.float32)
        try:
            im.pixels.foreach_get(p)
        except Exception:
            continue
        res['images'][im.name] = [w, h, _h(np.round(p * 65535).astype(np.int32))]
    res['materials'] = sorted(m.name for m in bpy.data.materials)
    json.dump(res, open(out, 'w', encoding='utf-8'), indent=1, sort_keys=True, ensure_ascii=False)


def diff(a, b, path=''):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f'+ {path}/{k}')
            elif k not in b:
                out.append(f'- {path}/{k}')
            else:
                out += diff(a[k], b[k], f'{path}/{k}')
    elif a != b:
        out.append(f'~ {path}: {json.dumps(a, ensure_ascii=False)[:80]} -> {json.dumps(b, ensure_ascii=False)[:80]}')
    return out


if __name__ == '__main__':
    if '--diff' in sys.argv:
        i = sys.argv.index('--diff')
        a, b = (json.load(open(p, encoding='utf-8')) for p in sys.argv[i + 1:i + 3])
        d = diff(a, b)
        print('\n'.join(d) if d else 'identical')
        sys.exit(1 if d else 0)
    argv = sys.argv[sys.argv.index('--') + 1:]
    blender_main(argv[0], argv[1])
