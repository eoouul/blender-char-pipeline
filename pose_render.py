# Pose a built character like the reference illustration and render comparison sheets.
# Run: blender -b --factory-startup --python pose_render.py -- <blend> <out_dir> <reference image> [tag]
import bpy, math, os, sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import shoot, save_sheet, get_px, make_obj, add_cloth, add_outline, sweep, ellipsoid, merge, render_engine, rig
import base_import

a = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = a[0], a[1], a[2]
TAG = a[3] if len(a) > 3 else 'final'
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
render_engine(scene)   # renders only; nothing is saved
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
RIG = rig(arm)


def bh(n):
    return np.array(arm.matrix_world @ arm.pose.bones[RIG.resolve(n)].head)


def rot_world(name, axis, deg):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[RIG.resolve(name)]; Mw = arm.matrix_world; h = Mw @ pb.head
    R = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


def aim(name, child, direction):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[RIG.resolve(name)]; Mw = arm.matrix_world
    h, t = Mw @ pb.head, Mw @ arm.pose.bones[RIG.resolve(child)].head
    q = (t - h).normalized().rotation_difference(Vector(direction).normalized())
    pb.matrix = Mw.inverted() @ (Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h)) @ Mw @ pb.matrix
    bpy.context.view_layer.update()


obs = [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]
top = max((o.matrix_world @ Vector(c)).z for o in obs for c in o.bound_box)
rest = [shoot(os.path.join(OUT, f'{TAG}_rest_{az}.png'), (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for az in (0, -35, 90, 180)]
save_sheet([np.hstack(rest)], os.path.join(OUT, f'{TAG}_rest_turnaround.png'))

arm.pose.bones[RIG.bone('head')].scale = (1.07, 1.07, 1.07)
rot_world('spine', 'Z', -5)
for side, sx in (('L', 1), ('R', -1)):
    aim(f'upper_arm.{side}', f'lower_arm.{side}', (sx * 0.20, 0.32, -0.93))
    aim(f'lower_arm.{side}', f'hand.{side}', (-sx * 0.42, 0.62, -0.66))
    if RIG.opt(f'middle.{side}'):
        aim(f'hand.{side}', f'middle.{side}', (-sx * 0.55, 0.45, -0.70))
for name, axis, deg in (('neck', 'Y', 4), ('head', 'Y', 6), ('head', 'Z', -8), ('head', 'X', -3)):
    if RIG.opt(name):
        rot_world(name, axis, deg)


def deformed_world(ob):
    """World-space vertex positions with only the armature applied."""
    saved = {m.name: m.show_viewport for m in ob.modifiers}
    for m in ob.modifiers:
        m.show_viewport = m.type == 'ARMATURE'
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
    ev.to_mesh_clear()
    for m in ob.modifiers:
        m.show_viewport = saved[m.name]
    mw = np.array(ob.matrix_world)
    return co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]


def resimulate_garments(frames=40):
    """Linear-blend skinning crumples loose cloth in big poses: re-drape every gridded garment in the pose."""
    # collide with the body part(s): the parts stage's 'Body' category, else the toon stage's body mesh
    bodies = [o for o in scene.objects if o.type == 'MESH' and o.get('part_category') == 'Body' and not o.hide_render] \
        or base_import.role_objects(scene, 'body')
    coll = bpy.data.collections.new('PoseCollide'); scene.collection.children.link(coll)
    for body in bodies:
        proxy = make_obj('PoseProxy', deformed_world(body), [tuple(p.vertices) for p in body.data.polygons], [], subsurf=0, coll=coll)
        proxy.hide_render = True
        proxy.modifiers.new('Collision', 'COLLISION'); proxy.collision.thickness_outer = 0.006; proxy.collision.cloth_friction = 8
    sims = []
    only = [n for n in os.environ.get('POSE_RESIM_ONLY', '').split(',') if n]
    for ob in [o for o in scene.objects if o.type == 'MESH' and 'grid' in o.keys() and (not only or o.name in only)]:
        rows, cols = ob['grid']
        P = deformed_world(ob)
        dup = ob.copy(); dup.data = ob.data.copy(); dup.name = ob.name + '_posed'
        scene.collection.objects.link(dup)
        dup.parent = None; dup.matrix_world = Matrix.Identity(4)
        dup.data.vertices.foreach_set('co', P.ravel()); dup.data.update()
        for m in [m for m in dup.modifiers if m.type == 'ARMATURE']:
            dup.modifiers.remove(m)
        pin = np.zeros((rows, cols)); pin[0] = 1.0; pin[1] = 0.5
        md = add_cloth(dup, pin.ravel(), mass=0.3, bend=10.0, stiff=40, quality=10)
        th = dup.modifiers.get('Thick')
        if th:   # crumpled cloth makes a thick inward shell poke through the outer face
            th.thickness = 0.003
            th.use_quality_normals = True
        md.collision_settings.collection = coll
        dup.modifiers.move(dup.modifiers.find('Cloth'), 0)
        ob.hide_render = True; ob.hide_viewport = True
        sims.append(dup)
    scene.frame_start, scene.frame_end = 1, frames
    for dup in sims:
        c = dup.modifiers['Cloth'].point_cache; c.frame_start, c.frame_end = 1, frames
    for f in range(1, frames + 1):
        scene.frame_set(f)
    print('[pose] re-draped', [d.name for d in sims])
    rebuild_details(sims)


def rebuild_details(sims):
    """Trims, cuff gems and the coat button were skinned to the pre-drape shape: rebuild them on the draped cloth."""
    gold = bpy.data.materials.get('Gold'); gem = bpy.data.materials.get('Gem'); btn = bpy.data.materials.get('Button')
    outline = bpy.data.materials['Outline']
    redraped = {d.name[:-len('_posed')] for d in sims}
    gridded = {o.name for o in scene.objects if 'grid' in o.keys() and not o.name.endswith('_posed')}
    if redraped >= gridded:   # every trim was built on re-draped cloth: hide the skinned originals
        for o in scene.objects:
            if o.name in ('GoldTrim', 'CuffGems', 'CoatButton') or o.name.startswith('Trim_'):
                o.hide_render = True
    parts, gems, extra = [], [], {}
    for dup in sims:
        rows, cols = dup['grid']
        G = deformed_world_cloth(dup).reshape(rows, cols, 3)
        c0 = G.reshape(-1, 3).mean(0)
        out = lambda p, c0=c0: np.array([p[0] - c0[0], p[1] - c0[1], 0.0]) + 1e-6
        if dup.name.startswith('Coat'):
            parts += [sweep(G[:, 0], 0.0075, 0.004, out, M=8)[:3], sweep(G[:, -1], 0.0075, 0.004, out, M=8)[:3],
                      sweep(G[-1], 0.0075, 0.004, lambda p: np.array([0, 0, -1.0]), M=8)[:3]]
            bp = G[int(rows * 0.35), 0]
            if btn:
                b = make_obj('CoatButton_posed', *ellipsoid(bp + (bp - np.array([c0[0], c0[1], bp[2]])) * 0.04, (0.012,) * 3), [btn])
                add_outline(b, outline, 0.001)
        elif dup.name.startswith('Hood'):
            parts.append(sweep(G[0], 0.0075, 0.004, out, M=8)[:3])
        elif dup.name.startswith('Sleeve'):
            for ri in (int(rows * 0.80), rows - 1):
                ring = G[ri]; c = ring.mean(0)
                parts.append(sweep(ring, 0.006, 0.004, lambda p, c=c: p - c, M=8, closed_path=True)[:3])
            ring = G[int(rows * 0.88)]; c = ring.mean(0)
            k = int(np.argmax(np.linalg.norm(ring - c, axis=1) * ((ring - c) @ np.array([0, -1.0, 0]) > 0)))
            for dk in (-1, 1):
                p = ring[(k + dk) % cols]; n = (p - c) / np.linalg.norm(p - c)
                gv, gf = ellipsoid((0, 0, 0), (0.006, 0.006, 0.012), nu=4, nv=2)
                gems.append((gv + p + n * 0.006, gf))
        elif 'trim_edges' in dup.keys():   # garment-library cloth records its trimmed edges (garments.Ctx.trim_recipe)
            w, t = dup['trim_size']
            down = lambda p: np.array([0, 0, -1.0])
            paths = {'col0': (G[:, 0], out, False), 'col-1': (G[:, -1], out, False), 'row0': (G[0], out, False),
                     'hem': (G[-1], down, False), 'ring-1': (G[-1], out, True)}
            for e in dup['trim_edges']:
                path, ref, closed = paths[e]
                extra.setdefault(dup['trim_mat'], []).append(sweep(path, w, t, ref, M=8, closed_path=closed)[:3])
    for mname, ps in extra.items():
        mat = bpy.data.materials.get(mname)
        if mat:
            t = make_obj(f'Trim_{mname}_posed', *merge(ps)[:2], [mat]); add_outline(t, outline, 0.0012)
    if parts and gold:
        t = make_obj('GoldTrim_posed', *merge(parts)[:2], [gold]); add_outline(t, outline, 0.0012)
    if gems and gem:
        g = make_obj('CuffGems_posed', *merge(gems)[:2], [gem], smooth=False, subsurf=0); add_outline(g, outline, 0.001)


def deformed_world_cloth(ob):
    """World positions after the cloth modifier only (no thickness/subdivision)."""
    saved = {m.name: m.show_viewport for m in ob.modifiers}
    for m in ob.modifiers:
        m.show_viewport = m.type == 'CLOTH'
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
    ev.to_mesh_clear()
    for m in ob.modifiers:
        m.show_viewport = saved[m.name]
    mw = np.array(ob.matrix_world)
    return co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]


if os.environ.get('POSE_RESIM', '1') == '1':
    resimulate_garments()
ref = bpy.data.images.load(REF); RW, RH = ref.size
p = np.empty(RW * RH * 4, np.float32); ref.pixels.foreach_get(p); refpx = p.reshape(RH, RW, 4)[..., :3]
head = bh('head')
match = shoot(os.path.join(OUT, f'{TAG}_pose_match.png'), (head[0], head[1], head[2] - 0.30), -20, 4, 0.98, RW, RH, bg=1.0)
save_sheet([np.hstack([refpx, match])], os.path.join(OUT, f'{TAG}_pose_compare.png'))
print('[pose] done')
