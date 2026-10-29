# Split the character into modular parts that share one armature: body, face, hair, each clothing item and
# accessory become separate mesh objects with their own materials, named by a fixed convention and grouped in
# collections. Looks (toon ramp, outline, rim) are assumed to come from engine shaders, so parts carry plain
# albedo materials only.
# Run: blender -b --factory-startup --python split_parts.py -- <in.blend> <out.blend> <render_dir>
import bpy, bmesh, math, os, re, sys
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, char_config, render_engine

a = sys.argv[sys.argv.index("--") + 1:]
SRC, DST, RDIR = a[0], a[1], a[2]
os.makedirs(RDIR, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=SRC)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')

# material-name pattern -> part name for meshes that bundle several items (VRoid Body / Face / Hair)
MATERIAL_PARTS = [
    (r'_SKIN', 'Body'),
    (r'Tops', 'Top'),
    (r'Bottoms', 'Bottom'),
    (r'Shoes', 'Shoes'),
    (r'HairBack', 'Hair_Back'),
    (r'Onepiece', 'Top'),
    (r'Accessory', 'Acc_Base'),
]
# object-name prefix -> (part name, category) for garments/accessories the pipeline generated
OBJECT_PARTS = [
    ('Coat', 'Outer_Coat', 'Outfit'), ('Sleeve.L', 'Outer_Sleeve_L', 'Outfit'), ('Sleeve.R', 'Outer_Sleeve_R', 'Outfit'),
    ('Hood', 'Outer_Hood', 'Outfit'), ('GoldTrim', 'Outer_Trim', 'Outfit'), ('CoatButton', 'Outer_Button', 'Outfit'),
    ('Cape', 'Outer_Cape', 'Outfit'), ('LongSkirt', 'Bottom_Overlay', 'Outfit'), ('Skirt', 'Bottom_Overlay', 'Outfit'), ('ThighHighs', 'Legwear', 'Outfit'),
    ('StandCollar', 'Top_Collar', 'Outfit'), ('CollarTrim', 'Top_Collar_Trim', 'Outfit'), ('CollarButton', 'Top_Collar_Button', 'Outfit'),
    ('BroochFrame', 'Acc_Brooch', 'Accessory'), ('BroochGem', 'Acc_Brooch_Gem', 'Accessory'),
    ('BroochShine', 'Acc_Brooch_Shine', 'Accessory'), ('BroochBase', 'Acc_Brooch', 'Accessory'), ('BoloCords', 'Acc_Bolo', 'Accessory'), ('CuffGems', 'Acc_CuffGems', 'Accessory'),
    ('Belt', 'Acc_Belt', 'Accessory'), ('Buckle', 'Acc_Buckle', 'Accessory'), ('Chain', 'Acc_Chain', 'Accessory'),
    ('Ribbon', 'Acc_Ribbon', 'Accessory'),
    ('Hair', 'Hair', 'Hair'), ('Face', 'Face', 'Face'),
]
CATEGORY = {'Body': 'Body', 'Face': 'Face', 'Hair': 'Hair', 'Hair_Back': 'Hair', 'Top': 'Outfit', 'Bottom': 'Outfit',
            'Shoes': 'Outfit', 'Acc_Base': 'Accessory'}
OBJECT_PARTS.sort(key=lambda r: -len(r[0]))      # most specific prefix wins (CoatButton before Coat)
CFG = char_config().get('parts', {})
SPLIT_OBJECTS = set(CFG.get('split_objects', ['Body']))   # meshes that bundle several items by material
MATERIAL_PARTS = [tuple(x) for x in CFG.get('material_parts', [])] + MATERIAL_PARTS


def part_for_material(name):
    for pat, part in MATERIAL_PARTS:
        if re.search(pat, name):
            return part
    return None


def split_by_material(ob):
    """Duplicate ob once per part found in its material names, keeping only that part's faces."""
    groups = {}
    for i, m in enumerate(ob.data.materials):
        if m is None or m.name.startswith('Outline') or m.name == 'NoOutline':
            continue
        p = part_for_material(m.name)
        if p:
            groups.setdefault(p, set()).add(i)
    if len(groups) <= 1:
        return [(ob, next(iter(groups), None))]
    out = []
    for part, slots in groups.items():
        dup = ob.copy(); dup.data = ob.data.copy(); dup.name = part
        for c in ob.users_collection:
            c.objects.link(dup)
        bm = bmesh.new(); bm.from_mesh(dup.data)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index not in slots], context='FACES')
        loose = [v for v in bm.verts if not v.link_faces]
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(dup.data); bm.free()
        out.append((dup, part))
    bpy.data.objects.remove(ob)
    return out


def ensure_coll(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name); scene.collection.children.link(c)
    return c


parts = {}
for ob in [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]:
    if ob.name.startswith(('Proxy', 'Pose', 'FaceDecal')):
        continue
    pieces = split_by_material(ob) if ob.name in SPLIT_OBJECTS else [(ob, None)]
    for piece, part in pieces:
        if len(piece.data.vertices) == 0:
            bpy.data.objects.remove(piece)
            continue
        if part is None:
            for prefix, pname, cat in OBJECT_PARTS:
                if piece.name.startswith(prefix):
                    part = pname
                    CATEGORY.setdefault(pname, cat)
                    break
        if part is None:
            part = 'Misc_' + piece.name
            CATEGORY.setdefault(part, 'Misc')
        name = part
        k = 2
        while name in parts:
            name = f'{part}_{k}'; k += 1
        piece.name = name
        piece.data.name = name
        piece['part'] = name
        piece['part_category'] = CATEGORY.get(part, 'Misc')
        parts[name] = piece

# group into collections by category (an object may only live in its category collection)
for name, ob in parts.items():
    cat = ensure_coll('Part_' + ob['part_category'])
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    cat.objects.link(ob)
    # drop material slots the part no longer uses (outline slots are kept for the preview shading)
    used = {p.material_index for p in ob.data.polygons}
    n_real = len([m for m in ob.data.materials if m and not m.name.startswith('Outline')])
    ob['material_count'] = len(used)

bpy.ops.wm.save_as_mainfile(filepath=DST)
render_engine(scene)   # per-part check renders only; the saved file keeps EEVEE
summary = sorted((ob['part_category'], n, len(ob.data.vertices)) for n, ob in parts.items())
for cat, n, nv in summary:
    print(f'[parts] {cat:9s} {n:22s} {nv:6d} verts')

# ---------------------------------------------------------------- one isolated render per part (front, 3/4)
meshes = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]
top = max((o.matrix_world @ Vector(c)).z for o in meshes for c in o.bound_box)
order = []
for cat in ('Body', 'Face', 'Hair', 'Outfit', 'Accessory', 'Misc'):
    order += [n for c, n, _ in summary if c == cat]
for n in order:
    for o in meshes:
        o.hide_render = o.name != n
    ob = parts[n]
    bb = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    lo = Vector([min(v[i] for v in bb) for i in range(3)]); hi = Vector([max(v[i] for v in bb) for i in range(3)])
    ctr = (lo + hi) / 2
    size = max(hi.x - lo.x, hi.z - lo.z, 0.12) * 1.15
    shoot(os.path.join(RDIR, f'part_{n}.png'), tuple(ctr), -30, 8, size, 360, 360, bg=0.92)
for o in meshes:
    o.hide_render = False
with open(os.path.join(RDIR, 'parts.txt'), 'w', encoding='utf-8') as f:
    for cat, n, nv in summary:
        f.write(f'{cat}\t{n}\t{nv}\n')
print('[parts] done', len(parts), 'parts')
