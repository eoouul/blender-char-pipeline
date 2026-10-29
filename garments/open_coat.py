# Open coat body: a sheet wrapped around torso + upper arms, open at the front, cloth-simulated against the
# body proxies. off_shoulder hangs it from the back of the shoulders; otherwise it is pinned along the neckline.
# params: length (hem drop below the knee, m), gap [top, hem] front opening half-angles (deg), off_shoulder,
#         ease (m off the body), flare (extra hem radius, m), button, colors {coat, lining, trim, button}
import numpy as np
from bkit import make_obj, add_cloth, add_outline, sweep, ellipsoid, grid_faces
from garments import mesh_co, thicken

LAYER, FRAMES = 0, 50
NZ, NARC = 34, 64


def build(ctx, p):
    c = ctx.colors(p, coat='coat', lining='lining', trim='trim')
    z_hem = ctx.z_knee - p.get('length', 0.07)
    off = p.get('off_shoulder', True)
    ease, flare = p.get('ease', 0.03), p.get('flare', 0.05)
    s_ = np.linspace(0, 1, NZ)
    gap = np.radians(np.interp(s_, [0, 1], p.get('gap', [46, 34])))
    CV = np.zeros((NZ, NARC, 3))
    pin = np.zeros((NZ, NARC))
    under = ctx.settled                       # cloth from lower layers (skirt, sleeves) to start outside of
    over = ctx.shell_radius(under)[0] if under else (lambda z, th: 0.0)
    worn = None if off else _worn_profile(ctx, ease, z_hem, over, under)
    r_prev = None
    for i in range(NZ):
        th = np.linspace(gap[i], 2 * np.pi - gap[i], NARC)
        if off:   # drops off the shoulders: low at the front, held at the back
            ztop = ctx.z_sh - 0.03 - 0.07 * (1 + np.cos(th)) / 2
            held = (np.abs(th - np.pi) < np.radians(110)).astype(float)
            z = ztop + (z_hem - ztop) * s_[i]
            r = ctx.env_at(ctx.ENV_C, z, th) + ease + flare * s_[i] ** 1.5
            if under:
                r = np.maximum(r, over(z, th) + 0.02)
            r = r if r_prev is None else np.maximum(r, r_prev - 0.002)
            r_prev = r
        else:     # worn: from the neckline over the shoulders, pinned all round
            held = np.ones(NARC)
            r, z = worn(th, s_[i])
            r = r + flare * s_[i] ** 1.5
        CV[i] = np.stack([ctx.CX + r * np.sin(th), ctx.CY - r * np.cos(th), z], 1)
        pin[i] = held if i == 0 else (held * 0.5 if i == 1 else 0)
    coat = make_obj('Coat', CV.reshape(-1, 3), grid_faces(NZ, NARC),
                    [ctx.mat('Coat', c['coat'], 0.06), ctx.mat('CoatLining', c['lining']), ctx.mat('Gold', c['trim'], 0.2)], subsurf=0)
    coat['grid'] = [NZ, NARC]               # rows x cols, row 0 = pinned top edge (pose_render.py re-drape)
    add_cloth(coat, pin.ravel(), mass=0.45, bend=4.0, stiff=30, quality=8).collision_settings.collection = ctx.cloth_coll('body')
    ctx.skin(coat)
    ctx.torso_cloth.append(coat)
    ctx.tuck_hair = off                     # front hair falls inside an off-shoulder coat, over a worn one
    return [coat]


def finish(ctx, p, objs):
    coat = objs[0]
    c = ctx.colors(p, trim='trim', button='black')
    gold = ctx.mat('Gold', c['trim'], 0.2)
    thicken(ctx, coat, 0.007, 1, 2)
    cv = mesh_co(coat).reshape(NZ, NARC, 3)
    for edge in (cv[:, 0], cv[:, -1]):
        ctx.trim(sweep(edge, 0.0075, 0.004, ctx.outward, M=8)[:3], gold)
    ctx.trim(sweep(cv[-1], 0.0075, 0.004, lambda q: np.array([0, 0, -1.0]), M=8)[:3], gold)
    if not p.get('button', True):
        return []
    bi = int(NZ * 0.35)
    bp = cv[bi, 0] + (cv[bi, 0] - np.array([ctx.CX, ctx.CY, cv[bi, 0][2]])) * 0.04
    button = make_obj('CoatButton', *ellipsoid(bp, (0.012, 0.012, 0.012)), [ctx.mat('Button', c['button'])])
    add_outline(button, ctx.outline, 0.001)
    ctx.skin(button)
    return [button]


def _worn_profile(ctx, ease, z_hem, over, under):
    """Per-angle profile from the neckline: a cone that clears the shoulders until it meets the (hanging,
    never narrowing) body envelope, then down that envelope. Returns f(th, s) -> (r, z) at arc fraction s."""
    nz = ctx.neck[2] - 0.03
    rn = (ctx.neck_radius(nz, 0.09) or 0.06) + 0.02
    zs = np.linspace(nz, z_hem, 400)[:, None]

    def at(th, s):
        env = np.maximum(ctx.env_at(ctx.ENV_C, zs, th[None]) + ease, over(zs, th[None]) + 0.02)
        env = np.maximum.accumulate(env, axis=0)
        r = np.minimum(rn + (nz - zs) / ctx.clear_slope(nz, rn, th, 0.015, under), env)
        arc = np.vstack([np.zeros((1, len(th))), np.cumsum(np.hypot(np.diff(r, axis=0), np.diff(zs, axis=0)), 0)])
        t = s * arc[-1]
        return (np.array([np.interp(t[k], arc[:, k], r[:, k]) for k in range(len(th))]),
                np.array([np.interp(t[k], arc[:, k], zs[:, 0]) for k in range(len(th))]))
    return at
