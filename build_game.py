# Game-ready build: bake an A-pose rest pose, build the outfit from the garment library (garments/) as listed
# in the character config (outfit.garments), cloth-simulate it layer by layer against collision proxies, skin every
# garment to the armature, add rigid accessories on bones, then pose for the reference shot and render checks.
# Run: blender -b --factory-startup --python build_game.py -- <character_ref.blend> <out_dir> <reference image>
#   config: "outfit": {"colors": {role: [base, shade]}, "garments": [{"type": "open_coat", "params": {...}}, ...]}
import bpy, math, os, sys, time
import numpy as np
from mathutils import Vector, Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import world_verts, char_config, render_engine, rig, arm_drop, apply_armature
import base_import
import garments
from garments import mesh_co, set_co
CFG = char_config().get('outfit', {})
PROP = CFG.get('proportions', {})

T0 = time.time()
argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = argv[0], argv[1], argv[2]
R_DIR = os.path.join(OUT, 'renders')
os.makedirs(R_DIR, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
RIG = rig(arm)
B = RIG.bone                     # role -> bone name ('upper_arm.L' -> J_Bip_L_UpperArm, UpperArm.L, ...)
_bodies = base_import.role_objects(scene, 'body')
if not _bodies:
    raise SystemExit('build: no body mesh (set import.body_mesh in character.json)')
body = _bodies[0]
HAIRS = base_import.role_objects(scene, 'hair')
OUTLINE = bpy.data.materials['Outline']


def log(msg):
    print(f'[game {time.time() - T0:5.1f}s] {msg}')


def bh(name):
    return np.array(arm.matrix_world @ arm.pose.bones[RIG.resolve(name)].head)


def rot_world(bone_name, axis, deg):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[RIG.resolve(bone_name)]
    Mw = arm.matrix_world
    h = Mw @ pb.head
    R = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


def aim(bone_name, child_name, direction):
    bpy.context.view_layer.update()
    pb = arm.pose.bones[RIG.resolve(bone_name)]
    Mw = arm.matrix_world
    h, t = Mw @ pb.head, Mw @ arm.pose.bones[RIG.resolve(child_name)].head
    q = (t - h).normalized().rotation_difference(Vector(direction).normalized())
    R = Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h)
    pb.matrix = Mw.inverted() @ R @ Mw @ pb.matrix
    bpy.context.view_layer.update()


# ------------------------------------------------------------ 1. proportions: longer skirt + hair (mesh edits)
# skirt: vertices whose material matches proportions.skirt_material (VRoid 'Bottoms') on any visible mesh
import re
SKIRT_RE = re.compile(PROP.get('skirt_material', 'Bottoms'))
if PROP.get('skirt_scale', 1.75) != 1:
    for ob in [o for o in scene.objects if o.type == 'MESH' and not o.hide_render]:
        mname = [m.name if m else '' for m in ob.data.materials]
        sk_i = [i for i, n in enumerate(mname) if SKIRT_RE.search(n)]
        if not sk_i:
            continue
        vmat = np.full(len(ob.data.vertices), -1)
        for p in ob.data.polygons:
            vmat[list(p.vertices)] = p.material_index
        skirt_v = np.isin(vmat, sk_i)
        co = mesh_co(ob)
        if skirt_v.any():
            z_t = co[skirt_v, 2].max()
            co[skirt_v, 2] = z_t - (z_t - co[skirt_v, 2]) * PROP.get('skirt_scale', 1.75)
        set_co(ob, co)
z_sh0 = bh('upper_arm.L')[2]
if PROP.get('hair_scale', 1.5) != 1:
    for hair in HAIRS:
        hco = mesh_co(hair)
        low = hco[:, 2] < z_sh0 + 0.02
        hco[low, 2] = (z_sh0 + 0.02) - ((z_sh0 + 0.02) - hco[low, 2]) * PROP.get('hair_scale', 1.5)
        set_co(hair, hco)

# ------------------------------------------------------------ 2. bake an A-pose as the rest pose
# bones already posed away from their rest in the base file (VRM 1.0: T-pose nodes over an A-pose bind) and their
# children also change rest below, so meshes they deform are applied too
_posed = [pb.name for pb in arm.pose.bones if not np.allclose(np.array(pb.matrix_basis), np.eye(4), atol=1e-6)]
posed0 = set(_posed) | {c for n in _posed for c in RIG.sk.descendants(n)}
if posed0:
    log(f'base file is posed away from its bind pose on {len(_posed)} bones: applying that pose too')
# arms 58 deg below horizontal whatever the base pose (T-pose VRoid / VRChat, or an A-pose base)
for side, sx in (('L', 1), ('R', -1)):
    rot_world(f'upper_arm.{side}', 'Y', sx * (58 - arm_drop(arm, RIG, side)))
    rot_world(f'lower_arm.{side}', 'Z', sx * 8)
# every mesh the arm rotation moves keeps its posed shape (VRoid: only Body; BOOTH avatars: body + clothes)
moved = {b for s in 'LR' for b in [RIG.bone(f'upper_arm.{s}')] + RIG.sk.descendants(RIG.bone(f'upper_arm.{s}'))} | posed0
for ob in [o for o in scene.objects if o.type == 'MESH']:
    amod = next((m for m in ob.modifiers if m.type == 'ARMATURE' and m.object == arm), None)
    if amod is None or (ob != body and not any(g.name in moved for g in ob.vertex_groups)):
        continue
    if ob != body and not any(v.groups and any(ob.vertex_groups[g.group].name in moved and g.weight > 0 for g in v.groups)
                              for v in ob.data.vertices):
        continue
    apply_armature(ob, arm, amod)
    md = ob.modifiers.new('Armature', 'ARMATURE'); md.object = arm
    ob.modifiers.move(ob.modifiers.find('Armature'), 0)
bpy.context.view_layer.objects.active = arm
with bpy.context.temp_override(object=arm, active_object=arm, selected_objects=[arm]):
    bpy.ops.object.mode_set(mode='POSE')
    bpy.ops.pose.select_all(action='SELECT')
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode='OBJECT')
bpy.context.view_layer.update()
log('A-pose baked as rest pose')

# ------------------------------------------------------------ 3. measure the rest body (envelopes, proxies)
for ob in scene.objects:
    for m_ in getattr(ob, 'modifiers', []):
        if m_.name == 'Outline':
            m_.show_viewport = False
ctx = garments.Ctx(scene, arm, body, HAIRS[0] if HAIRS else None, OUTLINE, CFG.get('colors', {}), log=log, rig=RIG)
log(f'shoulder z={ctx.z_sh:.3f} elbow z={ctx.z_el:.3f} knee z={ctx.z_knee:.3f}')

# ------------------------------------------------------------ 4. garments + cloth sims, layer by layer
items = garments.load(CFG.get('garments') or garments.DEFAULT_OUTFIT)
log('outfit: ' + ', '.join(f"{it['type']}@{it['layer']}" for it in items))
garments.build_all(ctx, items)
log('garments built + settled')

# ------------------------------------------------------------ 5. finishing: thickness, smoothing, trims, details
garments.finish_all(ctx, items)
log('finishing done')

# ------------------------------------------------------------ 6. hair vs torso cloth (rest pose)
if ctx.torso_cloth:
    shell, z_lo, z_hi = ctx.shell_radius(ctx.torso_cloth, dilate=2)
    for hair in HAIRS:
        hw = world_verts(hair, bpy.context.evaluated_depsgraph_get())
        hr, ht = ctx.polar(hw)
        inside = (hw[:, 2] > z_lo) & (hw[:, 2] < z_hi)
        need = shell(hw[:, 2], ht) + 0.012
        has = need > 0.02
        back = (ht > np.radians(130)) & (ht < np.radians(230))
        push = inside & has & back & (hr < need)
        if not ctx.tuck_hair:                    # capes drape over the arms: leave strands that would be flung sideways
            push &= need - hr < 0.04
        tuck = inside & has & ~back & ctx.tuck_hair & (hr > need - 0.03)
        scale = np.where(push, need / np.maximum(hr, 1e-4), np.where(tuck, (need - 0.04) / np.maximum(hr, 1e-4), 1.0))
        new = hw.copy(); new[:, 0] = ctx.CX + (hw[:, 0] - ctx.CX) * scale; new[:, 1] = ctx.CY + (hw[:, 1] - ctx.CY) * scale
        # smooth the push over the hair mesh so whole strands move together instead of fanning out per vertex
        delta = new - hw
        ed = np.empty(len(hair.data.edges) * 2, np.int64); hair.data.edges.foreach_get('vertices', ed); ed = ed.reshape(-1, 2)
        deg = np.bincount(ed.ravel(), minlength=len(hw)).astype(float)
        for _ in range(30):
            acc = np.zeros_like(delta)
            np.add.at(acc, ed[:, 0], delta[ed[:, 1]]); np.add.at(acc, ed[:, 1], delta[ed[:, 0]])
            avg = acc / np.maximum(deg, 1)[:, None]
            # keep the required clearance (never shrink a push) while spreading it along the strand
            mag_d = np.linalg.norm(delta, axis=1); mag_a = np.linalg.norm(avg, axis=1)
            delta = np.where((mag_a > mag_d)[:, None], avg, 0.5 * (delta + avg) * (mag_d > 0)[:, None] + delta * (mag_d == 0)[:, None])
        inv = np.array(hair.matrix_world.inverted())[:3, :3]
        set_co(hair, mesh_co(hair) + delta @ inv.T)
        log(f'hair {hair.name}: {int(push.sum())} pushed over cloth, {int(tuck.sum())} tucked' if len(HAIRS) > 1 else
            f'hair: {int(push.sum())} pushed over cloth, {int(tuck.sum())} tucked')

# ------------------------------------------------------------ 7. skin garments, parent accessories
garments.attach_all(ctx)
log('skinned + parented')

for ob in scene.objects:
    for m_ in getattr(ob, 'modifiers', []):
        if m_.name == 'Outline':
            m_.show_viewport = True
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_game.blend'))
log('saved rest-pose game file')

# ------------------------------------------------------------ 8. renders: A-pose turnaround, then the reference pose
render_engine(scene)
cam = scene.camera
cam.data.type = 'ORTHO'


def get_px(path):
    im = bpy.data.images.load(path); w, h = im.size
    p = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(p); bpy.data.images.remove(im)
    return p.reshape(h, w, 4)


def shoot(name, tgt, az, el, scale, w, h, bg=0.92):
    scene.render.resolution_x, scene.render.resolution_y = w, h
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = Vector(tgt) + d * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
    cam.data.ortho_scale = scale
    path = os.path.join(R_DIR, name + '.png'); scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    p = get_px(path)
    return p[..., :3] * p[..., 3:] + bg * (1 - p[..., 3:])


def save_sheet(rows, name):
    sheet = np.vstack(rows[::-1])
    sheet = np.concatenate([sheet, np.ones(sheet.shape[:2] + (1,))], 2).astype(np.float32)
    img = bpy.data.images.new(name, sheet.shape[1], sheet.shape[0])
    img.pixels.foreach_set(sheet.ravel()); img.filepath_raw = os.path.join(R_DIR, name + '.png'); img.file_format = 'PNG'; img.save()


top = max((o.matrix_world @ Vector(c)).z for o in scene.objects if o.type == 'MESH' and not o.hide_render for c in o.bound_box)
save_sheet([np.hstack([shoot(f'rest_{az}', (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for az in (0, -35, 90, 180)])], 'rest_turnaround')

arm.pose.bones[B('head')].scale = (1.07, 1.07, 1.07)
rot_world('spine', 'Z', -5)
for side, sx in (('L', 1), ('R', -1)):
    aim(f'upper_arm.{side}', f'lower_arm.{side}', (sx * 0.20, 0.32, -0.93))
    aim(f'lower_arm.{side}', f'hand.{side}', (-sx * 0.42, 0.62, -0.66))
    if RIG.opt(f'middle.{side}'):
        aim(f'hand.{side}', f'middle.{side}', (-sx * 0.55, 0.45, -0.70))
for name, axis, deg in (('neck', 'Y', 4), ('head', 'Y', 6), ('head', 'Z', -8), ('head', 'X', -3)):
    if RIG.opt(name):
        rot_world(name, axis, deg)
ref = bpy.data.images.load(REF); RW, RH = ref.size
p = np.empty(RW * RH * 4, np.float32); ref.pixels.foreach_get(p); refpx = p.reshape(RH, RW, 4)[..., :3]
head = bh('head')
match = shoot('pose_match', (head[0], head[1], head[2] - 0.30), -20, 4, 0.98, RW, RH, bg=1.0)
save_sheet([np.hstack([refpx, match])], 'pose_compare')
save_sheet([np.hstack([shoot(f'pose_{az}', (0, 0, top / 2), az, 3, top * 1.06, 400, 640) for az in (0, -35, 90, 180)])], 'pose_turnaround')
log('renders done')
