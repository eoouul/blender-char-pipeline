# Ribbon bow at the throat: knot, two puffed loops and two tails, kept in front of the chest surface.
# Sits under a stand collar when one registered ctx.anchors['collar_front'], else on the neck front.
# params: size (scale), tail_length (m), tilt (loop angle up, deg), colors {ribbon}
import math
import numpy as np
from bkit import make_obj, add_outline, spline, sweep, ellipsoid, merge

LAYER = 2


def build(ctx, p):
    col = ctx.colors(p, ribbon=['#c8344a', '#86192e'])['ribbon']
    m = ctx.mat('Ribbon', col, 0.15)
    s = p.get('size', 1.0)
    neck = ctx.neck
    if 'collar_front' in ctx.anchors:
        a = np.array(ctx.anchors['collar_front'], float) + np.array([0, -0.006, -0.004])
        bone = 'J_Bip_C_Neck'
    else:
        z = neck[2] - 0.045
        a = np.array([neck[0], ctx.front_y(neck[0], z) - 0.008, z])
        bone = 'J_Bip_C_UpperChest'

    def clear(q, gap=0.005):
        """Push a point in front of the chest."""
        q = np.array(q, float)
        q[1] = min(q[1], ctx.front_y(q[0], q[2], 0.01, 0.01) - gap)
        return q

    parts = []
    tilt = math.radians(p.get('tilt', 14))
    for sx in (1, -1):
        gv, gf = ellipsoid((0, 0, 0), (0.024 * s, 0.006 * s, 0.014 * s), nu=16, nv=8)
        gv[:, 2] *= 1 + 0.35 * gv[:, 0] / (0.024 * s)          # loops flare out to their tips
        ca, sa = math.cos(tilt), math.sin(tilt)
        gv = np.stack([gv[:, 0] * ca - gv[:, 2] * sa, gv[:, 1], gv[:, 0] * sa + gv[:, 2] * ca], 1)
        gv[:, 0] *= sx
        gf = gf if sx > 0 else [f[::-1] for f in gf]          # mirroring flips the winding
        parts.append((gv + clear(a + np.array([sx * 0.021 * s, 0.002, 0])), gf))
    for sx in (1, -1):
        L = p.get('tail_length', 0.07)
        path = spline([clear(q) for q in (a + np.array([sx * 0.003, -0.001, -0.006]), a + np.array([sx * 0.012 * s, 0, -L * 0.5]),
                                           a + np.array([sx * 0.02 * s, 0, -L]))], 10)
        w = np.linspace(0.006, 0.009, 10) * s
        parts.append(sweep(path, w, 0.0015, lambda q: np.array([0, -1.0, 0]), M=8)[:2])
    parts.append(ellipsoid(clear(a + np.array([0, -0.003, 0])), (0.009 * s, 0.007 * s, 0.010 * s), nu=12, nv=8))
    bow = make_obj('RibbonTie', *merge(parts)[:2], [m], subsurf=0)
    add_outline(bow, ctx.outline, 0.001)
    ctx.bone(bow, bone)
    return [bow]
