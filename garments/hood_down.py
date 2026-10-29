# Hood worn down: a sheet hanging from the neckline over the back and shoulders, started outside whatever
# cloth already settled (coat, sleeves) and simulated against it.
# params: depth (m the hood falls at the back), opening (front half-angle, deg), rim (m outside the neck),
#         bulge (m), colors {inner, outer, trim}
import numpy as np
from bkit import make_obj, add_cloth, sweep, grid_faces
from garments import mesh_co, thicken

LAYER, FRAMES = 1, 45
HR, HC = 16, 56


def build(ctx, p):
    c = ctx.colors(p, inner='lining', outer='coat', trim='trim')
    nz = ctx.neck[2] - 0.03
    neck_r = ctx.neck_radius(nz, 0.08) or 0.055
    under = [o for o in ctx.torso_cloth if o in ctx.settled]       # start outside a settled coat / cape
    coat_r = ctx.shell_radius(under)[0] if under else (lambda z, th: 0.0)
    hth = np.linspace(np.radians(p.get('opening', 38)), 2 * np.pi - np.radians(p.get('opening', 38)), HC)
    depth = 0.55 + 0.45 * np.sin(hth / 2) ** 2
    HV = np.zeros((HR, HC, 3))
    for i in range(HR):
        f = i / (HR - 1)
        z = nz + 0.02 - 0.05 * (1 + np.cos(hth)) / 2 - f * p.get('depth', 0.34) * depth
        r_rim = neck_r + p.get('rim', 0.075)
        r_back = np.maximum(ctx.env_at(ctx.ENV_T, z, hth) + 0.045, coat_r(z, hth) + 0.025)
        w = np.clip(f * 3, 0, 1)
        r = r_rim * (1 - w) + np.maximum(r_back, r_rim) * w + p.get('bulge', 0.08) * np.sin(np.pi * f) * depth
        HV[i] = np.stack([ctx.neck[0] + r * np.sin(hth), ctx.neck[1] - r * np.cos(hth), z], 1)
    hfm = [0 if (f[0] // HC) < 2 else 1 for f in grid_faces(HR, HC)]
    gold = ctx.mat('Gold', c['trim'], 0.2)
    inner = ctx.mat('CoatLining', c['inner'])
    hood = make_obj('Hood', HV.reshape(-1, 3), grid_faces(HR, HC),
                    [inner, ctx.mat('Coat', c['outer'], 0.06), inner, inner, gold, gold], hfm, subsurf=0)
    hood['grid'] = [HR, HC]                # rows x cols, row 0 = pinned rim (pose_render.py re-drape)
    hp = np.zeros((HR, HC)); hp[0] = 1; hp[1] = 0.6
    add_cloth(hood, hp.ravel(), mass=0.15, bend=5.0, stiff=30, quality=10).collision_settings.collection = ctx.cloth_coll('outer')
    ctx.skin(hood)
    ctx.torso_cloth.append(hood)            # back hair falls over the hood too
    return [hood]


def finish(ctx, p, objs):
    hood = objs[0]
    thicken(ctx, hood, 0.007, 2, 4)
    hv = mesh_co(hood).reshape(HR, HC, 3)
    ctx.trim(sweep(hv[0], 0.0075, 0.004, ctx.outward, M=8)[:3], ctx.mat('Gold', ctx.colors(p, trim='trim')['trim'], 0.2))
    return []
