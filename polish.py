# Stage 4 (look polish, learned from game-grade references): painted-strand hair shading with an
# angel-ring highlight, cheek blush painted into the face texture, tinted outlines.
# Run: blender -b --factory-startup --python polish.py -- <character_game.blend> <out_dir>
import bpy, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bkit import lin, shoot, save_sheet, render_engine, rig, char_config
import base_import
FULL_CFG = char_config()
PCFG = FULL_CFG.get('polish', {})

argv = sys.argv[sys.argv.index("--") + 1:]
BLEND, OUT = argv[0], argv[1]
R_DIR = os.path.join(OUT, 'renders'); os.makedirs(R_DIR, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=BLEND)
scene = bpy.context.scene
arm = next(o for o in scene.objects if o.type == 'ARMATURE')
RIG = rig(arm)
head = arm.matrix_world @ arm.pose.bones[RIG.bone('head')].head
HAIRS = base_import.role_objects(scene, 'hair')


def top_z(ob):
    c = np.empty(len(ob.data.vertices) * 3); ob.data.vertices.foreach_get('co', c)
    return float((c.reshape(-1, 3) @ np.array(ob.matrix_world)[:3, :3].T + np.array(ob.matrix_world)[:3, 3])[:, 2].max())


head_top = max([top_z(h) for h in HAIRS if len(h.data.vertices)], default=head[2] + 0.15)

# ---------------------------------------------------------------- hair: fine strand streaks + angel ring
HAIR_MATS = set(m.name for m in base_import.hair_materials(scene, FULL_CFG))
for m in bpy.data.materials:
    if m.name not in HAIR_MATS or not m.node_tree or not PCFG.get('hair', True):
        continue
    nt = m.node_tree
    emi = next((n for n in nt.nodes if n.type == 'EMISSION'), None)
    if emi is None or not emi.inputs['Color'].is_linked:
        continue
    src = emi.inputs['Color'].links[0].from_socket
    tc = nt.nodes.new('ShaderNodeTexCoord')
    mp = nt.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (160.0, 2.5, 1.0)
    nz = nt.nodes.new('ShaderNodeTexNoise'); nz.noise_dimensions = '2D'
    nz.inputs['Detail'].default_value = 3.0; nz.inputs['Roughness'].default_value = 0.6
    st = nt.nodes.new('ShaderNodeMapRange')
    st.inputs['From Min'].default_value, st.inputs['From Max'].default_value = 0.35, 0.65
    st.inputs['To Min'].default_value, st.inputs['To Max'].default_value = 0.80, 1.04
    mul = nt.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
    L = nt.links.new
    L(tc.outputs['UV'], mp.inputs['Vector']); L(mp.outputs['Vector'], nz.inputs['Vector'])
    L(nz.outputs['Fac'], st.inputs['Value'])
    L(src, mul.inputs[6]); L(st.outputs['Result'], mul.inputs[7])
    # angel ring: a broken bright band just below the crown, only on lit, camera-facing hair
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    ring_z = head_top - 0.075
    band = nt.nodes.new('ShaderNodeMapRange'); band.interpolation_type = 'SMOOTHSTEP'
    band.inputs['From Min'].default_value, band.inputs['From Max'].default_value = ring_z - 0.03, ring_z
    up = nt.nodes.new('ShaderNodeMapRange'); up.interpolation_type = 'SMOOTHSTEP'
    up.inputs['From Min'].default_value, up.inputs['From Max'].default_value = ring_z + 0.025, ring_z - 0.005
    bm = nt.nodes.new('ShaderNodeMath'); bm.operation = 'MULTIPLY'
    lw = nt.nodes.new('ShaderNodeLayerWeight'); lw.inputs['Blend'].default_value = 0.4
    face_on = nt.nodes.new('ShaderNodeMath'); face_on.operation = 'SUBTRACT'; face_on.inputs[0].default_value = 1.0
    bm2 = nt.nodes.new('ShaderNodeMath'); bm2.operation = 'MULTIPLY'
    brk = nt.nodes.new('ShaderNodeMath'); brk.operation = 'MULTIPLY'
    nz2 = nt.nodes.new('ShaderNodeMapRange')
    nz2.inputs['From Min'].default_value, nz2.inputs['From Max'].default_value = 0.45, 0.6
    L(geo.outputs['Position'], sep.inputs[0])
    L(sep.outputs['Z'], band.inputs['Value']); L(sep.outputs['Z'], up.inputs['Value'])
    L(band.outputs['Result'], bm.inputs[0]); L(up.outputs['Result'], bm.inputs[1])
    L(lw.outputs['Facing'], face_on.inputs[1])
    L(bm.outputs[0], bm2.inputs[0]); L(face_on.outputs[0], bm2.inputs[1])
    L(nz.outputs['Fac'], nz2.inputs['Value'])
    L(bm2.outputs[0], brk.inputs[0]); L(nz2.outputs['Result'], brk.inputs[1])
    hl = nt.nodes.new('ShaderNodeMix'); hl.data_type = 'RGBA'; hl.blend_type = 'MIX'
    hl.inputs[7].default_value = lin('#ffffff')
    sc = nt.nodes.new('ShaderNodeMath'); sc.operation = 'MULTIPLY'; sc.inputs[1].default_value = 0.85
    L(brk.outputs[0], sc.inputs[0]); L(sc.outputs[0], hl.inputs[0])
    L(mul.outputs[2], hl.inputs[6])
    L(hl.outputs[2], emi.inputs['Color'])
print('[polish] hair shading')

# ---------------------------------------------------------------- blush painted into the face skin texture
# face skin material: face.skin_material (regex) or VRoid 'Face_00_SKIN', else the face mesh's material that covers
# most of the face front (around the cheeks); skipped when it has no texture or polish.blush is false/0.
import re
def face_skin():
    want = FULL_CFG.get('face', {}).get('skin_material')
    faces = base_import.role_objects(scene, 'face')
    for face in faces:
        for i, m in enumerate(face.data.materials):
            if m and (re.search(want, m.name) if want else 'Face_00_SKIN' in m.name):
                return face, i
    if want:
        return None, None
    for face in faces:      # most faces in front of the head joint at cheek height
        mw_ = np.array(face.matrix_world)
        cnt = {}
        for p in face.data.polygons:
            c = mw_[:3, :3] @ np.array(p.center) + mw_[:3, 3]
            if abs(c[2] - head[2] - PCFG.get('cheek_offset', (0, 0.005))[1]) < 0.05 and c[1] < head[1] and abs(c[0] - head[0]) < 0.07:
                cnt[p.material_index] = cnt.get(p.material_index, 0) + 1
        if cnt:
            return face, max(cnt, key=cnt.get)
    return None, None


face, skin_i = face_skin()
skin_mat = face.data.materials[skin_i] if face else None
img = next((n.image for n in skin_mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None) if skin_mat and skin_mat.node_tree else None
BLUSH = float(PCFG.get('blush', 0.30))
if img is None or BLUSH <= 0:
    print('[polish] blush skipped' + ('' if BLUSH <= 0 else ' (no face skin texture found; set face.skin_material)'))
else:
    W, H = img.size
    px = np.empty(W * H * 4, np.float32); img.pixels.foreach_get(px); px = px.reshape(H, W, 4)
    mw = np.array(face.matrix_world)
    uvl = face.data.uv_layers.active.data
    hits = []
    for p in face.data.polygons:
        if p.material_index != skin_i:
            continue
        for li in p.loop_indices:
            v = face.data.vertices[face.data.loops[li].vertex_index].co
            w = mw[:3, :3] @ np.array(v) + mw[:3, 3]
            hits.append((w, np.array(uvl[li].uv)))
    P = np.array([h[0] for h in hits]); UV = np.array([h[1] for h in hits])
    front_y = P[:, 1].min()
    CHEEK_X, CHEEK_Z = PCFG.get('cheek_offset', (0.045, 0.005))   # from the head joint (VRoid-tuned default)
    cheek_z = head[2] + CHEEK_Z
    YY, XX = np.mgrid[0:H, 0:W]
    acc = np.zeros((H, W))
    for sx in (-1, 1):
        c = np.array([head[0] + sx * CHEEK_X, front_y + 0.03, cheek_z])
        d = np.linalg.norm((P - c) / np.array([0.028, 0.06, 0.014]), axis=1)
        sel = d < 1.0
        if not sel.any():
            continue
        uv_c = (UV[sel] * (1 - d[sel, None]) ).sum(0) / (1 - d[sel]).sum()
        span = UV[sel].max(0) - UV[sel].min(0)
        gx, gy = uv_c[0] * W, uv_c[1] * H
        rx, ry = max(span[0] * W * 0.45, 6), max(span[1] * H * 0.45, 4)
        acc = np.maximum(acc, np.exp(-(((XX - gx) / rx) ** 2 + ((YY - gy) / ry) ** 2)))
    blush = np.array([0.98, 0.62, 0.64])
    a = (acc * BLUSH)[..., None]
    px[..., :3] = px[..., :3] * (1 - a) + blush * a
    img.pixels.foreach_set(px.ravel()); img.update(); img.pack()
    print('[polish] blush painted', int((acc > 0.1).sum()), 'px')

# ---------------------------------------------------------------- tinted outline
ol = bpy.data.materials['Outline']
em = next(n for n in ol.node_tree.nodes if n.type == 'EMISSION')
em.inputs['Color'].default_value = lin('#3b3346')

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'character_polished.blend'))
render_engine(scene)   # check renders only; the saved file keeps EEVEE
hc = (head[0], head[1], head[2] + 0.06)
save_sheet([np.hstack([shoot(os.path.join(R_DIR, f'face_{az}.png'), hc, az, 4, 0.40, 600, 600, bg=1.0) for az in (0, -30, -70)])],
           os.path.join(R_DIR, 'face_sheet.png'))
print('[polish] done')
