# Stage 2 (reference style): repaint eyes in the reference illustration's style, set the
# expression and pose, then render a framing that matches the reference for side-by-side checks.
# Run: blender -b --factory-startup --python style_ref.py -- <base_toon.blend> <out_dir> <reference.png|webp>
import bpy, math, os, sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import char_config, render_engine, VROID_FCL, rig
import base_import
CFG = char_config().get('face', {})

argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT, REF = argv[0], argv[1], argv[2]
os.makedirs(os.path.join(OUT, 'renders'), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
RIG = rig(arm)
FACES = base_import.role_objects(scene, 'face')


def srgb(h):
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def get_px(img):
    w, h = img.size
    p = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(p)
    return p.reshape(h, w, 4)


def set_px(img, arr):
    img.pixels.foreach_set(arr.astype(np.float32).ravel())
    img.update()
    img.pack()


# ------------------------------------------------------------ eyes: iris + highlights in the reference style
# Repainted only when the config asks for it (face.iris colours, or face.iris_texture / face.iris_material naming
# the iris image) and that image exists; VRoid's EyeIris / EyeHighlight atlases are the defaults.
def find_image(tex_pat, mat_pat):
    import re
    if mat_pat:
        for m in bpy.data.materials:
            if m.node_tree and re.search(mat_pat, m.name):
                im = next((n.image for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
                if im is not None:
                    return im
    if tex_pat:
        return next((i for i in bpy.data.images if re.search(tex_pat, i.name)), None)
    return None


WANT_IRIS = any(k in CFG for k in ('iris', 'iris_texture', 'iris_material'))
iris_img = find_image(CFG.get('iris_texture', 'EyeIris' if 'iris_material' not in CFG else None), CFG.get('iris_material')) if WANT_IRIS else None
hl_img = find_image(CFG.get('highlight_texture', 'EyeHighlight' if 'highlight_material' not in CFG else None),
                    CFG.get('highlight_material')) if iris_img is not None else None
if not WANT_IRIS:
    print('[style] iris repaint skipped (no face.iris / face.iris_texture / face.iris_material in the config)')
elif iris_img is None:
    print('[style] iris repaint skipped: no iris texture found (set face.iris_texture or face.iris_material)')
else:
    def paint_iris():
        src = get_px(iris_img)
        H, W = src.shape[:2]
        alpha = src[..., 3] > 0.5
        layout = CFG.get('iris_layout', 'auto')
        if layout == 'auto':   # VRoid: two irises (left/right halves) on a transparent atlas; else one iris per image
            layout = 'pair' if (~alpha).mean() > 0.2 and alpha[:, :W // 2].any() and alpha[:, W // 2:].any() else 'single'
        if layout == 'pair':
            ys, xs = np.nonzero(alpha[:, :W // 2])
            cy, ry = (ys.min() + ys.max()) / 2, (ys.max() - ys.min()) / 2
            cx_l, rx = (xs.min() + xs.max()) / 2, (xs.max() - xs.min()) / 2
            ys2, xs2 = np.nonzero(alpha[:, W // 2:])
            cx_r = (xs2.min() + xs2.max()) / 2 + W // 2
            centers = (cx_l, cx_r)
        else:
            cy, ry, rx = H / 2, H * 0.46, W * 0.46
            centers = (W / 2,)
        print(f'[style] iris {iris_img.name} ({layout}) centers x={",".join(f"{c:.0f}" for c in centers)} y={cy:.0f} r=({rx:.0f},{ry:.0f})')

        YY, XX = np.mgrid[0:H, 0:W].astype(float) + 0.5
        iris = np.zeros((H, W, 4))
        hl = np.zeros((H, W, 4))
        rng = np.random.default_rng(3)
        IRIS = {'dark': '#56608a', 'mid': '#8893bd', 'light': '#bfcaea', 'pale': '#e3e9fb', 'ring': '#2b3150', 'pupil': '#3d4361'}
        IRIS.update(CFG.get('iris', {}))
        DARK, MID, LIGHT, PALE = (srgb(IRIS[k]) for k in ('dark', 'mid', 'light', 'pale'))
        RING, PUPIL = srgb(IRIS['ring']), srgb(IRIS['pupil'])
        for cx in centers:
            u = (XX - cx) / rx
            v = (YY - cy) / ry                # +v = up (image rows are bottom-up)
            d = np.hypot(u, v)
            ang = np.arctan2(v, u)
            t = smooth(-0.75, 0.55, v)        # 0 bottom .. 1 top
            col = PALE * (1 - smooth(0, 0.35, t))[..., None] + LIGHT * (smooth(0, 0.35, t) - smooth(0.35, 0.75, t))[..., None] \
                + MID * (smooth(0.35, 0.75, t) - smooth(0.75, 1.0, t))[..., None] + DARK * smooth(0.75, 1.0, t)[..., None]
            streak = 0.035 * np.sin(ang * 23 + 1.3) * smooth(0.3, 0.8, d)       # faint painted fibres
            col = col * (1 + streak[..., None])
            halo = smooth(0.55, 0.30, np.hypot(u / 0.62, (v - 0.04) / 0.72))     # soft dark around the pupil
            col = col * (1 - 0.18 * halo[..., None])
            pupil = smooth(1.0, 0.82, np.hypot(u / 0.27, (v - 0.04) / 0.36))
            col = col * (1 - pupil[..., None]) + PUPIL * pupil[..., None]
            ring = smooth(0.80, 0.97, d)
            col = col * (1 - 0.85 * ring[..., None]) + RING * 0.85 * ring[..., None]
            a = smooth(1.0, 0.97, d)
            m = d < 1.02
            iris[m, :3] = col[m]
            iris[m, 3] = a[m]
            # highlights: a bright notch on the upper-right rim and a small fleck lower-left (same side on both eyes)
            for (hu, hv, sx, sy, rot, s_a) in ((0.52, 0.50, 0.20, 0.12, -0.6, 1.0), (0.34, 0.66, 0.07, 0.06, 0, 0.9),
                                               (-0.58, -0.44, 0.10, 0.07, 0.5, 0.85)):
                cu, sv = math.cos(rot), math.sin(rot)
                du, dv = u - hu, v - hv
                e = np.hypot((du * cu - dv * sv) / sx, (du * sv + dv * cu) / sy)
                ha = smooth(1.0, 0.8, e) * s_a
                hl[..., :3] = np.where(ha[..., None] > 0, 1.0, hl[..., :3])
                hl[..., 3] = np.maximum(hl[..., 3], ha)
        if layout == 'single':   # keep the texture opaque outside the painted disc
            iris[..., :3] = np.where(iris[..., 3:] > 0, iris[..., :3], src[..., :3]); iris[..., 3] = np.maximum(iris[..., 3], src[..., 3])
        set_px(iris_img, iris)
        if hl_img is not None:
            set_px(hl_img, hl)
    paint_iris()

# ------------------------------------------------------------ expression
# face.expression: VRoid Fcl_* names (glTF import names them target_N in VRoid's order, or Fcl_<name>);
# face.shape_keys: any shape-key name -> weight (VRChat 'vrc.v_aa', 'Blink', MMD 'あ', ...) on every mesh having it.
EXPR = CFG.get('expression', {'MTH_A': 0.42, 'MTH_O': 0.18, 'BRW_Sorrow': 0.35, 'EYE_Surprised': 0.25})
for face in FACES:
    if not face.data.shape_keys:
        continue
    keys = face.data.shape_keys.key_blocks
    for name, w in EXPR.items():
        k = keys.get('Fcl_' + name) or keys.get(f'target_{VROID_FCL.index(name)}')
        if k:
            k.value = w
for name, w in (CFG.get('shape_keys') or {}).items():
    hit = [o.name for o in scene.objects if o.type == 'MESH' and o.data.shape_keys and name in o.data.shape_keys.key_blocks]
    for n in hit:
        scene.objects[n].data.shape_keys.key_blocks[name].value = w
    print(f'[style] shape key {name!r} = {w} on {hit}' if hit else f'[style] WARNING shape key {name!r} not found on any mesh')

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_ref.blend'))
render_engine(scene)

# ------------------------------------------------------------ render matching the reference framing + compare
ref = bpy.data.images.load(REF)
RW, RH = ref.size
scene.render.resolution_x, scene.render.resolution_y = RW, RH
cam = scene.camera
cam.data.type = 'ORTHO'
head = arm.matrix_world @ arm.pose.bones[RIG.bone('head')].head
a, e = math.radians(-20), math.radians(4)
d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
tgt = Vector((head.x, head.y, head.z - 0.30))
cam.location = tgt + d * 6
cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
cam.data.ortho_scale = 0.98
path = os.path.join(OUT, 'renders', 'ref_match.png')
scene.render.filepath = path
bpy.ops.render.render(write_still=True)
r = get_px(bpy.data.images.load(path))
r = r[..., :3] * r[..., 3:] + 1.0 * (1 - r[..., 3:])
f = get_px(ref)[..., :3]
sheet = np.concatenate([np.hstack([f, r]), np.ones((RH, RW * 2, 1))], 2)
img = bpy.data.images.new('cmp', RW * 2, RH)
img.pixels.foreach_set(sheet.astype(np.float32).ravel())
img.filepath_raw = os.path.join(OUT, 'renders', 'ref_compare.png'); img.file_format = 'PNG'; img.save()
print('[style] done')
