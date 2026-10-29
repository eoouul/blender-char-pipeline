# Measure face proportions (ratios only) from a head: eye size/spacing, face widths, side-profile projections.
# Used to set style targets for face_shape.py; no geometry is copied.
# Run: blender -b --factory-startup --python face_measure.py -- <blend> <mesh> <skin_mat_substr> <iris_mat_substr> <out.json>
import bpy, json, sys
import numpy as np

a = sys.argv[sys.argv.index("--") + 1:]
BLEND, MESH, SKIN, IRIS, OUT = a
bpy.ops.wm.open_mainfile(filepath=BLEND)
ob = bpy.data.objects[MESH]
for m in ob.modifiers:
    m.show_viewport = m.type == 'ARMATURE'
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = ev.to_mesh()
co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
mw = np.array(ob.matrix_world); co = co @ mw[:3, :3].T + mw[:3, 3]
vm = np.full(len(co), -1)
for p in me.polygons:
    vm[list(p.vertices)] = p.material_index
names = [m.name if m else '' for m in ob.data.materials]
skin = co[np.isin(vm, [i for i, n in enumerate(names) if SKIN in n])]
iris = co[np.isin(vm, [i for i, n in enumerate(names) if IRIS in n])]
ev.to_mesh_clear()

L, R = iris[iris[:, 0] > 0], iris[iris[:, 0] < 0]
eyeL, eyeR = L.mean(0), R.mean(0)
eye_z = (eyeL[2] + eyeR[2]) / 2
cx = (eyeL[0] + eyeR[0]) / 2
# chin: lowest skin point near the midline in front of the ears
front = skin[skin[:, 1] < np.percentile(skin[:, 1], 60)]
mid = front[np.abs(front[:, 0] - cx) < 0.012]
chin = mid[np.argmin(mid[:, 2])]
unit = eye_z - chin[2]


def width_at(z, band=0.004):
    # front half of the head only, so ears (incl. long elf ears) don't count as face width
    y_cut = front_y_at(z, half=0.03) + 0.45 * unit
    for b in (band, band * 2, band * 4):
        s = skin[(np.abs(skin[:, 2] - z) < b) & (skin[:, 1] < y_cut)]
        if len(s) > 4:
            return (s[:, 0].max() - s[:, 0].min()) / unit
    return float('nan')


def front_y_at(z, band=0.003, half=0.006):
    # widen the slab until the (possibly sparse) midline has points
    for k in (1, 2, 3, 5, 8):
        s = skin[(np.abs(skin[:, 2] - z) < band * k) & (np.abs(skin[:, 0] - cx) < half * k)]
        if len(s):
            return s[:, 1].min()
    return float('nan')


eye_front = front_y_at(eye_z, half=0.01)
profile = []
for t in np.linspace(0, 1.2, 13):                  # chin (0) .. eye level (1) .. forehead (1.2)
    z = chin[2] + t * unit
    profile.append(round(float((eye_front - front_y_at(z)) / unit), 4))   # + = sticks out in front of eye-level face
res = {
    'unit_m': round(float(unit), 4),
    'eye_width': round(float((L[:, 0].max() - L[:, 0].min()) / unit), 4),
    'eye_height': round(float((L[:, 2].max() - L[:, 2].min()) / unit), 4),
    'eye_spacing': round(float((eyeL[0] - eyeR[0]) / unit), 4),
    'face_width_eye': round(float(width_at(eye_z)), 4),
    'face_width_mouth': round(float(width_at(chin[2] + 0.35 * unit)), 4),
    'face_width_jaw': round(float(width_at(chin[2] + 0.15 * unit)), 4),
    'profile_chin_to_brow': profile,
}
json.dump(res, open(OUT, 'w'), indent=1)
print('[measure]', json.dumps(res))
