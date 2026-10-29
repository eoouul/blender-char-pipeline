# Bell sleeves: tubes swept along each arm from mid upper arm to past the fingertips, widening to the cuff,
# fitted around the arm mesh and cloth-simulated against the arm proxy.
# params: radii [r0, r.35, r.7, r1] minimum radii along the sleeve, start (fraction down the upper arm),
#         overhang (m past the fingertips), cuff (cuff length as a fraction of the sleeve), gems, seams [u...],
#         colors {sleeve, cuff, inner, trim, gem}
import numpy as np
from bkit import make_obj, add_cloth, add_outline, spline, sweep, ellipsoid, merge
from garments import mesh_co, thicken, seams

LAYER, FRAMES = 0, 50
SL_N, SL_M = 22, 22


def build(ctx, p):
    c = ctx.colors(p, sleeve='coat', cuff='lining', inner='lining_dark', trim='trim')
    mats = [ctx.mat('Sleeve', c['sleeve'], 0.06), ctx.mat('Cuff', c['cuff']), ctx.mat('CoatLiningDark', c['inner']),
            ctx.mat('CoatLiningDark', c['inner']), ctx.mat('Gold', c['trim'], 0.2), ctx.mat('Gold', c['trim'], 0.2)]
    seams(mats[0], p.get('seams', [0.17, 0.205, 0.295, 0.33]))
    cuff_i = int(SL_N * (1 - p.get('cuff', 0.20)))
    out = []
    for side, sx in (('L', 1), ('R', -1)):
        ua, la, ha = ctx.bh(f'upper_arm.{side}'), ctx.bh(f'lower_arm.{side}'), ctx.bh(f'hand.{side}')
        # middle fingertip joint; rigs without fingers: half a forearm past the wrist
        tip = ctx.bh(f'middle_tip.{side}') if ctx.rig.opt(f'middle_tip.{side}') else ha + (ha - la) * 0.5
        start = ua + (la - ua) * p.get('start', 0.35)
        end = tip + (tip - ha) / np.linalg.norm(tip - ha) * p.get('overhang', 0.06)
        path = spline([start, (start + la) / 2, la, (la + ha) / 2, ha, end], SL_N)
        t = np.linspace(0, 1, SL_N)
        rad = np.interp(t, [0, 0.35, 0.7, 1], p.get('radii', [0.070, 0.076, 0.092, 0.112]))
        av = ctx.bco[ctx.W_arm[side] >= 0.3]
        for i in range(SL_N):
            tan = path[min(i + 1, SL_N - 1)] - path[max(i - 1, 0)]; tan /= np.linalg.norm(tan)
            rel = av - path[i]
            slab = np.abs(rel @ tan) < 0.012
            if slab.any():
                radial = rel[slab] - np.outer(rel[slab] @ tan, tan)
                dist = np.linalg.norm(radial, axis=1)
                dist = dist[dist < 0.12]                      # ignore the other end of a bent limb
                if len(dist):
                    rad[i] = np.clip(max(rad[i], dist.max() + 0.022), 0.06, 0.13)
        V, F, _, rings = sweep(path, rad, rad * 0.92, lambda q, s=sx: np.array([s, 0.0, 0.5]), M=SL_M)
        FM = [1 if (f[0] // SL_M) >= cuff_i else 0 for f in F]
        sl = make_obj(f'Sleeve.{side}', V, F, mats, FM, subsurf=0)
        uvl = sl.data.uv_layers.new(name='UVMap')
        lv = np.zeros(len(sl.data.loops), np.int32); sl.data.loops.foreach_get('vertex_index', lv)
        uvl.data.foreach_set('uv', np.stack([(lv % SL_M) / SL_M, (lv // SL_M) / (SL_N - 1)], 1).astype(np.float32).ravel())
        sl['grid'] = [SL_N, SL_M]
        pw = np.zeros((SL_N, SL_M)); pw[0] = 1; pw[1] = 0.5
        add_cloth(sl, pw.ravel(), mass=0.2, bend=6.0, stiff=35, quality=10).collision_settings.collection = ctx.cloth_coll('arm')
        ctx.skin(sl, 'arm')
        out.append(sl)
    return out


def finish(ctx, p, objs):
    c = ctx.colors(p, trim='trim', gem='gem')
    gold = ctx.mat('Gold', c['trim'], 0.2)
    cuff = p.get('cuff', 0.20)
    gems = []
    for sl, sx in zip(objs, (1, -1)):
        thicken(ctx, sl, 0.006, 2, 4)
        sv = mesh_co(sl).reshape(SL_N, SL_M, 3)
        for ri in (int(SL_N * (1 - cuff)), SL_N - 1):
            ring = sv[ri]; cen = ring.mean(0)
            ctx.trim(sweep(ring, 0.006, 0.004, lambda q, cen=cen: q - cen, M=8, closed_path=True)[:3], gold)
        if not p.get('gems', True):
            continue
        ring = sv[int(SL_N * (1 - cuff * 0.6))]; cen = ring.mean(0)
        k_out = int(np.argmax(ring[:, 0] * sx))
        for dk in (-1, 1):
            q = ring[(k_out + dk) % SL_M]
            n = (q - cen) / np.linalg.norm(q - cen)
            gv, gf = ellipsoid((0, 0, 0), (0.006, 0.006, 0.012), nu=4, nv=2)
            gems.append((gv + q + n * 0.006, gf))
    if not gems:
        return []
    gem_ob = make_obj('CuffGems', *merge(gems)[:2], [ctx.mat('Gem', c['gem'], 0.3)], smooth=False, subsurf=0)
    add_outline(gem_ob, ctx.outline, 0.001)
    ctx.skin(gem_ob, 'arm')
    return [gem_ob]
