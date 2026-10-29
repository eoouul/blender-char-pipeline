# Stand collar: a short tube around the neck with a trim ring on top and a front button, parented to the neck bone.
# params: below / above (m from the neck joint), button, trim, colors {cloth, trim}
import numpy as np
from bkit import make_obj, add_outline, spline, sweep, ellipsoid

LAYER = 2


def build(ctx, p):
    c = ctx.colors(p, cloth='black', trim='trim')
    neck = ctx.neck
    nr = ctx.neck_radius(neck[2] - 0.005, 0.075)
    nr = nr + 0.008 if nr is not None else 0.05
    cpath = spline([(neck[0], neck[1], neck[2] - p.get('below', 0.035)), (neck[0], neck[1], neck[2] + p.get('above', 0.02))], 4)
    c2v, c2f, _, crings = sweep(cpath, nr, nr * 0.95, lambda q: np.array([0, -1.0, 0]), M=36)
    collar = make_obj('StandCollar', c2v, c2f, [ctx.mat('BlackCloth', c['cloth'])]); add_outline(collar, ctx.outline, 0.0014)
    out = [collar]
    gold = ctx.mat('Gold', c['trim'], 0.2)
    if p.get('trim', True):
        tr = crings[-1]
        out.append(make_obj('CollarTrim', *sweep(tr, 0.003, 0.003, lambda q: q - tr.mean(0), M=6, closed_path=True)[:2], [gold]))
    front = crings[:, np.argmin(crings[0, :, 1])]
    ctx.anchors['collar_front'] = front[0]
    if p.get('button', True):
        out.append(make_obj('CollarButton', *ellipsoid(front[-1] + np.array([0, -0.004, -0.018]), (0.006, 0.004, 0.006)), [gold]))
    for o in out[1:]:
        add_outline(o, ctx.outline, 0.001)
    for o in out:
        ctx.bone(o, 'J_Bip_C_Neck')
    return out
