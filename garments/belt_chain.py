# Belt at the waist with a square buckle and a hanging bead chain with charms, parented to the spine.
# Sits on a skirt waistband when long_skirt_overlay registered one, else at the narrowest torso height.
# params: width (half height, m), chain (bool), charms [bead indices], sag (m), colors {belt, metal}
import math
import numpy as np
from bkit import make_obj, add_outline, sweep, ellipsoid, merge

LAYER = 2


def build(ctx, p):
    c = ctx.colors(p, belt='black', metal='trim')
    gold = ctx.mat('Gold', c['metal'], 0.2)
    waist = ctx.anchors.get('waist')
    if waist:
        zbelt, benv = waist['z'], waist['r'] + 0.004
    else:
        zbelt = ctx.waist_z()
        benv = ctx.ring_env(ctx.bco[ctx.torso_v], zbelt, 0.01) + 0.004
    bring = np.array([(ctx.CX + r * math.sin(t), ctx.CY - r * math.cos(t), zbelt) for t, r in zip(ctx.TH, benv)])
    belt = make_obj('Belt', *sweep(bring, 0.003, p.get('width', 0.016), lambda q: np.array([0, 0, 1.0]), M=8, closed_path=True)[:2],
                    [ctx.mat('BlackCloth', c['belt'])])
    fr = bring[6] + np.array([0, -0.004, 0])
    sq = []
    for a_, b_ in zip([(-1, -1), (1, -1), (1, 1), (-1, 1)], [(1, -1), (1, 1), (-1, 1), (-1, -1)]):
        for tt in np.linspace(0, 1, 6, endpoint=False):
            x, z = np.array(a_) + (np.array(b_) - a_) * tt
            sq.append(fr + np.array([0.024 * x, 0, 0.022 * z]))
    buckle = make_obj('Buckle', *sweep(sq, 0.004, 0.0025, lambda q: np.array([0, -1.0, 0]), M=6, closed_path=True)[:2], [gold], subsurf=0)
    out = [belt, buckle]
    if p.get('chain', True):
        p1 = bring[18] + np.array([0, 0, -0.02])
        charms, sag = p.get('charms', [9, 17]), p.get('sag', 0.11)
        under = ctx.parts.get('long_skirt_overlay', [])
        skirt_r = ctx.shell_radius(under, 1)[0] if under else None    # keep beads outside a cloth skirt
        beads = []
        for i in range(26):
            tt = i / 25
            q = fr + np.array([0.024, 0, -0.01]) + (p1 - fr) * tt + np.array([0, 0, -sag * math.sin(math.pi * tt)])
            r_, th_ = ctx.polar(q[None])
            need = ctx.env_at(ctx.ENV_T, q[2], th_[0]) + 0.012
            if skirt_r:
                need = max(need, float(skirt_r(q[2], th_[0])) + 0.008)
            if r_[0] < need:
                q[:2] = [ctx.CX + need * math.sin(th_[0]), ctx.CY - need * math.cos(th_[0])]
            beads.append(ellipsoid(q, (0.003,) * 3, nu=8, nv=6))
            if i in charms:
                beads.append(ellipsoid(q + np.array([0, -0.004, -0.022]), (0.008, 0.003, 0.012), nu=10, nv=8))
        out.append(make_obj('Chain', *merge(beads)[:2], [gold], subsurf=0))
    for o in (belt, buckle):
        add_outline(o, ctx.outline, 0.0012)
    for o in out:
        ctx.bone(o, 'J_Bip_C_Spine')
    return out
