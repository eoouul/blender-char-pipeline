# Gem brooch on the upper chest (gold frame, faceted gem, shine fleck) with two bolo cords hanging below,
# parented to the upper chest bone.
# params: drop (m below the neck joint), cords (bool), cord_length (m), colors {frame, gem}
import math
import numpy as np
from bkit import make_obj, add_outline, spline, sweep, ellipsoid, merge

LAYER = 2


def build(ctx, p):
    c = ctx.colors(p, frame='trim', gem='gem')
    gold = ctx.mat('Gold', c['frame'], 0.2)
    neck = ctx.neck
    zb = neck[2] - p.get('drop', 0.085)
    yb = ctx.front_y(neck[0], zb)
    bx = neck[0]
    frame = [(bx + 0.019 * math.sin(a), yb - 0.006, zb + 0.027 * math.cos(a)) for a in np.linspace(0, 2 * np.pi, 36, endpoint=False)]
    bframe = make_obj('BroochFrame', *sweep(frame, 0.003, 0.003, lambda q: np.array([q[0] - bx, 0, q[2] - zb]), M=8, closed_path=True)[:2], [gold])
    gv, gf = ellipsoid((0, 0, 0), (1, 1, 1), nu=6, nv=2)
    gv = gv * np.array([0.016, 0.008, 0.024]) + np.array([bx, yb - 0.007, zb]); gv[gv[:, 1] > yb - 0.007, 1] = yb - 0.004
    bgem = make_obj('BroochGem', gv, gf, [ctx.mat('Gem', c['gem'], 0.3)], smooth=False, subsurf=0)
    bshine = make_obj('BroochShine', *ellipsoid((bx - 0.005, yb - 0.0155, zb + 0.008), (0.003, 0.001, 0.005), nu=8, nv=4),
                      [ctx.flat('GemShine', '#ffffff')], subsurf=0)
    out = [bframe, bgem, bshine]
    if p.get('cords', True):
        L = p.get('cord_length', 0.15)
        cords = [sweep(spline([(bx + dx, yb - 0.004, zb - 0.026), (bx + dx * 1.5, yb - 0.003, zb - 0.08 * (L / 0.15)),
                               (bx + dx * 2, yb + 0.002, zb - L)], 12), 0.0013, 0.0013, lambda q: np.array([1.0, 0, 0]), M=6)[:3]
                 for dx in (-0.004, 0.004)]
        out.append(make_obj('BoloCords', *merge(cords)[:2], [gold], subsurf=0))
    for o in (bframe, bgem):
        add_outline(o, ctx.outline, 0.001)
    for o in out:
        ctx.bone(o, 'J_Bip_C_UpperChest')
    return out

