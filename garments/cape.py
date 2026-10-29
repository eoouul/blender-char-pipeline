# Short shoulder cape (capelet): starts as a cone hanging from the neckline, as steep as possible per angle while
# still clearing the body (and any settled coat), then cloth-simulates down over the shoulders and arms.
# params: length (front/back hem, m below the shoulder joint), side_length (same over the arms), max_slant (m),
#         gap (front opening half-angle, deg), clearance (m), trim (bool), colors {outer, lining, trim}
import numpy as np
from bkit import make_obj, add_cloth, sweep, grid_faces
from garments import mesh_co, thicken

LAYER, FRAMES = 1, 60
CR, CC = 18, 72


def build(ctx, p):
    c = ctx.colors(p, outer='coat', lining='lining', trim='trim')
    nz = ctx.neck[2] - 0.035
    rn = (ctx.neck_radius(nz, 0.08) or 0.055) + 0.02
    gap = np.radians(p.get('gap', 14))
    th = np.linspace(gap, 2 * np.pi - gap, CC)
    under = [o for o in ctx.torso_cloth if o in ctx.settled]
    ang = np.arctan(ctx.clear_slope(nz, rn, th, p.get('clearance', 0.02), under))
    drop = (nz - ctx.z_sh) + p.get('length', 0.17) * np.cos(th) ** 2 + p.get('side_length', 0.11) * np.sin(th) ** 2
    L = np.minimum(drop / np.sin(ang), p.get('max_slant', 0.24))
    V = np.zeros((CR, CC, 3))
    for i in range(CR):
        d = L * i / (CR - 1)
        r = rn + d * np.cos(ang)
        V[i] = np.stack([ctx.CX + r * np.sin(th), ctx.CY - r * np.cos(th), nz - d * np.sin(ang)], 1)
    pin = np.zeros((CR, CC)); pin[0] = 1; pin[1] = 0.6
    gold = ctx.mat('Gold', c['trim'], 0.2)
    cape = make_obj('Cape', V.reshape(-1, 3), grid_faces(CR, CC),
                    [ctx.mat('Cape', c['outer'], 0.06), ctx.mat('CoatLining', c['lining']), gold], subsurf=0)
    cape['grid'] = [CR, CC]
    add_cloth(cape, pin.ravel(), mass=0.25, bend=5.0, stiff=30, quality=10).collision_settings.collection = ctx.cloth_coll('outer')
    ctx.skin(cape)
    ctx.torso_cloth.append(cape)
    ctx.tuck_hair = False                   # it covers the shoulders: front hair stays where it is
    return [cape]


def finish(ctx, p, objs):
    cape = objs[0]
    thicken(ctx, cape, 0.006, 1, 2)
    if p.get('trim', True):
        cv = mesh_co(cape).reshape(CR, CC, 3)
        gold = ctx.mat('Gold', ctx.colors(p, trim='trim')['trim'], 0.2)
        for edge in (cv[:, 0], cv[:, -1], cv[0]):
            ctx.trim(sweep(edge, 0.0065, 0.0035, ctx.outward, M=8)[:3], gold)
        ctx.trim(sweep(cv[-1], 0.0065, 0.0035, lambda q: np.array([0, 0, -1.0]), M=8)[:3], gold)
        ctx.trim_recipe(cape, ['col0', 'col-1', 'row0', 'hem'], 0.0065, 0.0035, gold)
    return []
