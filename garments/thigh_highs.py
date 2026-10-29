# Thigh-high socks as a thin shell: the body's leg-skin faces from the shoe tops up to the band, pushed out
# along their normals, with a contrasting top band. Shell vertices copy the body's bone weights exactly.
# params: top (band height between knee 0 and hip 1), offset (m off the skin), band (m), colors {sock, band}
import numpy as np
from bkit import make_obj, add_outline
from garments import LEG_RE

LAYER = 2


def build(ctx, p):
    c = ctx.colors(p, sock='black', band=['#3a3a48', '#1d1d26'])
    b = ctx.bco
    z_top = ctx.z_knee + (ctx.hips[2] - ctx.z_knee) * p.get('top', 0.35)
    shoes = ctx.mat_mask('Shoes')
    z_low = (b[shoes, 2].max() if shoes.any() else ctx.bh('J_Bip_L_Foot')[2] + 0.04) - 0.02
    skin = ctx.mat_mask('SKIN') | ctx.mat_mask('Body')
    leg = ctx.weights(LEG_RE) > 0.5 * np.maximum(ctx.weight_matrix().sum(1), 1e-6)   # VRoid weights are not normalized
    sel = skin & leg & (b[:, 2] < z_top) & (b[:, 2] > z_low)
    faces = [tuple(q.vertices) for q in ctx.body.data.polygons if sel[list(q.vertices)].all()]
    if not faces:
        ctx.log('thigh_highs: no leg skin found, skipped')
        return []
    # area-weighted vertex normals of the selected faces
    n = np.zeros_like(b)
    for f in faces:
        P = b[list(f)]
        fn = np.cross(P[1] - P[0], P[2] - P[0]) if len(f) == 3 else np.cross(P[2] - P[0], P[3] - P[1])
        n[list(f)] += fn
    idx = np.unique(np.concatenate([list(f) for f in faces]))
    _, grp = np.unique(np.round(b[idx] * 1e5).astype(np.int64), axis=0, return_inverse=True)
    acc = np.zeros((grp.max() + 1, 3)); np.add.at(acc, grp.ravel(), n[idx])   # glTF splits verts at UV seams: share normals
    nn = acc[grp.ravel()] / np.maximum(np.linalg.norm(acc[grp.ravel()], axis=1, keepdims=True), 1e-9)
    remap = np.full(len(b), -1); remap[idx] = np.arange(len(idx))
    V = b[idx] + nn * p.get('offset', 0.0022)
    F = [tuple(remap[list(f)]) for f in faces]
    band = p.get('band', 0.03)
    FM = [1 if V[list(f), 2].mean() > z_top - band else 0 for f in F]
    sock = make_obj('ThighHighs', V, F, [ctx.mat('Socks', c['sock'], 0.15), ctx.mat('SockBand', c['band'], 0.15)], FM, subsurf=0)
    add_outline(sock, ctx.outline, 0.0012)
    W = ctx.weight_matrix()[idx]
    ctx.skin(sock, weights={g.name: W[:, g.index] for g in ctx.body.vertex_groups if W[:, g.index].max() > 1e-3})
    return [sock]
