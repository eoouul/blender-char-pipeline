# Long pleated skirt: a closed tube from the waist with knife pleats (sawtooth radius), widening A-line,
# pinned at the waistband and cloth-simulated over the base model's own skirt and legs.
# Registers the waistband as ctx.anchors['waist'] so a belt sits on it.
# params: length (fraction of waist -> floor), pleats (count), pleat_depth (m), ease (m), flare (extra hem radius, m),
#         rise (m above the narrowest waist), hem_trim (bool), colors {skirt, inner, trim}
import numpy as np
from bkit import make_obj, add_cloth, sweep, grid_faces
from garments import mesh_co, thicken

LAYER, FRAMES = 0, 60
NR, NC = 30, 120


def build(ctx, p):
    c = ctx.colors(p, skirt='black', inner='black')
    z_top = ctx.waist_z() + p.get('rise', 0.0)
    floor = ctx.bco[:, 2].min()
    z_hem = z_top - (z_top - floor) * p.get('length', 0.80)
    n_pl, depth = p.get('pleats', 28), p.get('pleat_depth', 0.014)
    ease, flare = p.get('ease', 0.010), p.get('flare', 0.08)
    th = np.linspace(0, 2 * np.pi, NC, endpoint=False)
    saw = (th * n_pl / (2 * np.pi)) % 1                  # knife pleats: radius ramps across a pleat, steps at its fold
    V = np.zeros((NR, NC, 3))
    r_prev = None
    for i in range(NR):
        f = i / (NR - 1)
        z = z_top + (z_hem - z_top) * f
        r = ctx.env_at(ctx.ENV_T, z, th) + ease
        r = r if r_prev is None else np.maximum(r, r_prev)   # hangs: never narrower than the row above
        r_prev = r
        rr = r + flare * f ** 1.3 + depth * saw * min(1.0, i / 2)
        V[i] = np.stack([ctx.CX + rr * np.sin(th), ctx.CY - rr * np.cos(th), np.full(NC, z)], 1)
    pin = np.zeros((NR, NC)); pin[0] = 1; pin[1] = 0.4
    sk = make_obj('Skirt', V.reshape(-1, 3), grid_faces(NR, NC, closed=True),
                  [ctx.mat('Skirt', c['skirt'], 0.1), ctx.mat('SkirtInner', c['inner'], 0.5)], subsurf=0)
    sk['grid'] = [NR, NC]                  # closed ring; row 0 = pinned waistband
    add_cloth(sk, pin.ravel(), mass=0.3, bend=12.0, stiff=40, quality=10).collision_settings.collection = ctx.cloth_coll('body')
    ctx.anchors['waist'] = {'z': z_top, 'r': ctx.env_at(ctx.ENV_T, z_top, ctx.TH) + ease}
    ctx.skin(sk)
    return [sk]


def finish(ctx, p, objs):
    sk = objs[0]
    thicken(ctx, sk, 0.004, 1, 1)
    if p.get('hem_trim', False):
        hem = mesh_co(sk).reshape(NR, NC, 3)[-1]
        gold = ctx.mat('Gold', ctx.colors(p, trim='trim')['trim'], 0.2)
        ctx.trim(sweep(hem, 0.004, 0.003, ctx.outward, M=8, closed_path=True)[:3], gold)
        ctx.trim_recipe(sk, ['ring-1'], 0.004, 0.003, gold)
    return []
