# Procedural "hand-painted" anime hair strand textures (pure numpy, no bpy).
#
# A strip is painted in strip space: x across the clump (0..1), t along it (0 = root, 1 = tip).
# Layers, in the order a painter would lay them down:
#   strand partition (wobbly boundaries, per-strand hue/value), root/tip gradients, per-strand and
#   clump-edge falloff shading, thin dark lines on strand boundaries + fine dark hairs, thin light
#   lines, a broken "angel ring" of pointed highlight dashes at t_ring, and stretched grain.
# The atlas packs N strip variants (one per clump "slot") plus a periodic cap region for the scalp.
import numpy as np

DEFAULT_PALETTE = {
    'base': '#dfe3f0',       # mid-length lit colour
    'root': '#aeb5cf',       # darker crown / roots
    'tip': '#eef0f8',        # tips (lighter for silver; use a darker value for dark-tipped styles)
    'shade': '#9ea6c4',      # strand-edge / clump-edge falloff
    'alt': '#d3d3ec',        # hue variation target for some strands
    'line_dark': '#7d84a3',  # thin dark strand lines
    'line_light': '#fbfcff',  # thin light strand lines
    'highlight': '#ffffff',  # angel ring
}

DEFAULT_OPTS = {
    'strands': (7, 11),       # strands per strip (min, max)
    'value_jitter': 0.06,     # per-strand value variation (fraction)
    'hue_jitter': 0.45,       # max mix towards palette['alt']
    'root_len': (0.12, 0.2),  # root gradient length (strip t)
    'root_strength': 1.0,
    'tip_len': (0.18, 0.35),
    'tip_strength': 0.8,
    'edge_shade': 0.6,        # clump-edge darkening
    'strand_shade': 0.4,      # per-strand cylinder shading
    'dark_lines': 0.85,       # opacity of boundary lines
    'fine_lines': 6,          # extra fine dark hairs per strip
    'light_lines': 4,         # light lines per strip
    'line_w': (0.08, 0.14),   # line half-width as a fraction of the strand width
    'ring': True,
    't_ring': 0.20,           # where the angel ring sits along the strip (see hair_gen ring-locked UVs)
    'ring_len': (0.015, 0.045),
    'ring_alpha': 0.92,
    'grain': 0.035,
}


def hexrgb(h):
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], float)


def palette(cfg=None, toon_stops=None):
    """Hex palette dict -> rgb arrays. toon_stops (dark..light, as in the toon recolor config) seed the
    defaults so a character keeps its hair colour without spelling out every entry."""
    pal = dict(DEFAULT_PALETTE)
    if toon_stops and len(toon_stops) >= 3:
        s = [hexrgb(c) for c in toon_stops]
        mix = lambda a, b, t: a * (1 - t) + b * t
        hx = lambda c: '#' + ''.join(f'{int(round(np.clip(x, 0, 1) * 255)):02x}' for x in c)
        pal.update(root=hx(mix(s[0], s[1], 0.1) * 0.97), base=hx(mix(s[1], s[2], 0.45)), tip=hx(s[2]),
                   shade=hx(s[0] * 0.95), alt=hx(mix(s[1], s[0], 0.4) * np.array([0.98, 0.97, 1.03])),
                   line_dark=hx(s[0] * 0.8), line_light=hx(mix(s[-1], np.ones(3), 0.6)), highlight=hx(s[-1]))
    pal.update(cfg or {})
    return {k: hexrgb(v) if isinstance(v, str) else np.asarray(v, float) for k, v in pal.items()}


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0 + 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


def _mix(col, target, a):
    a = np.asarray(a)[..., None]
    return col * (1 - a) + target * a


def _noise1d(rng, n, octaves=((4, 1.0), (11, 0.5), (29, 0.25))):
    """Smooth 1D value noise in [-1, 1] sampled at n points."""
    x = np.linspace(0, 1, n)
    out = np.zeros(n)
    for f, a in octaves:
        knots = rng.uniform(-1, 1, f + 2)
        xp = np.linspace(0, 1, f + 2)
        out += a * np.interp(x, xp, knots)
    return out / sum(a for _, a in octaves)


def paint_strip(w, h, rng, pal, opts=None, periodic=False):
    """Paint one strip, returns (h, w, 3) sRGB floats; row 0 = root (t=0), column 0 = x=0."""
    o = dict(DEFAULT_OPTS); o.update(opts or {})
    T = (np.arange(h) + 0.5) / h
    X = (np.arange(w) + 0.5) / w
    TT = T[:, None]
    XX = np.broadcast_to(X[None, :], (h, w))
    k = int(rng.integers(o['strands'][0], o['strands'][1] + 1))

    # ---- strand partition: wobbly boundaries, sorted per row
    base = np.sort(rng.uniform(0, 1, k - 1)) if not periodic else np.sort(rng.uniform(0, 1, k))
    base = 0.6 * base + 0.4 * ((np.arange(len(base)) + 1) / (len(base) + 1))   # keep them roughly even
    wob = np.array([0.35 / k * _noise1d(rng, h) + 0.25 / k * np.sin(2 * np.pi * (rng.uniform(0.5, 2) * T + rng.uniform())) for _ in base])
    B = base[:, None] + wob                                          # (k-1, h)
    if periodic:
        B = np.sort(np.mod(B, 1.0), 0)
        B = np.vstack([B[-1:] - 1.0, B, B[:1] + 1.0])
    else:
        B = np.sort(np.clip(B, 0.02, 0.98), 0)
        B = np.vstack([np.full((1, h), -1e-3), B, np.full((1, h), 1 + 1e-3)])
    nb = B.shape[0]
    sid = (XX[None] > B[:, :, None]).sum(0) - 1                      # (h, w) strand index into B rows
    sid = np.clip(sid, 0, nb - 2)
    L = B[sid, np.arange(h)[:, None]]
    R = B[sid + 1, np.arange(h)[:, None]]
    local = np.clip((XX - L) / np.maximum(R - L, 1e-4), 0, 1)
    ns = nb - 1
    if periodic:  # first and last strand wrap into one
        sid = np.where(sid == ns - 1, 0, sid)

    # ---- per-strand base colour along t
    root_len = rng.uniform(*o['root_len'], ns)
    tip_len = rng.uniform(*o['tip_len'], ns)
    dv = rng.normal(0, o['value_jitter'], ns)
    hue = np.clip(rng.uniform(-0.15, 1, ns), 0, 1) * o['hue_jitter']
    rootf = (1 - _smooth(0, 1, TT / root_len[sid])) * o['root_strength']
    tipf = _smooth(1 - tip_len[sid], 1.0, TT) * o['tip_strength']
    col = np.broadcast_to(pal['base'], (h, w, 3)).copy()
    col = _mix(col, pal['alt'], hue[sid])
    col = _mix(col, pal['root'], rootf)
    col = _mix(col, pal['tip'], tipf)
    col = col * (1 + dv[sid])[..., None]

    # ---- volume shading: per-strand cylinder falloff + clump edges
    cyl = (1 - np.sin(np.pi * local)) ** 2
    col = _mix(col, pal['shade'], o['strand_shade'] * cyl * rng.uniform(0.5, 1.0, ns)[sid])
    if not periodic:
        edge = _smooth(0.30, 0.5, np.abs(XX - 0.5))
        col = _mix(col, pal['shade'], o['edge_shade'] * edge)

    sw = w / ns                    # strand width in px: line widths scale with it so they survive mip-mapping

    def line(xc, half_frac, alpha, colr):
        nonlocal col
        half_px = max(half_frac * sw, 0.8)
        dx = XX - xc[:, None]
        if periodic:
            dx = (dx + 0.5) % 1.0 - 0.5
        a = np.clip(1 - np.abs(dx) * w / half_px, 0, 1) * alpha[:, None]
        col = _mix(col, colr, a)

    # ---- dark lines on boundaries, fading in and out along t
    for j in range(1, nb - 1):
        pres = _smooth(-0.2, 0.5, _noise1d(rng, h, ((3, 1), (7, 0.6)))) * o['dark_lines']
        pres *= _smooth(0.0, 0.05, T) * (1 - _smooth(0.92, 1.0, T) * 0.7)
        line(B[j], rng.uniform(*o['line_w']), pres, pal['line_dark'])
    # ---- fine dark hairs inside strands (start/end at random t, drift slightly)
    for _ in range(o['fine_lines']):
        t0, t1 = sorted(rng.uniform(0, 1, 2))
        t1 = max(t1, t0 + 0.25)
        x0 = rng.uniform(0.05, 0.95)
        xc = x0 + 0.3 / k * _noise1d(rng, h) + rng.uniform(-0.02, 0.02) * T
        a = _smooth(t0, t0 + 0.06, T) * (1 - _smooth(t1 - 0.06, t1, T)) * rng.uniform(0.3, 0.6)
        line(xc, rng.uniform(*o['line_w']) * 0.6, a, pal['line_dark'])
    # ---- light lines (mostly mid-length, where light catches the strand)
    for _ in range(o['light_lines']):
        t0 = rng.uniform(0.05, 0.4); t1 = min(1, t0 + rng.uniform(0.3, 0.6))
        xc = rng.uniform(0.1, 0.9) + 0.3 / k * _noise1d(rng, h)
        a = _smooth(t0, t0 + 0.08, T) * (1 - _smooth(t1 - 0.1, t1, T)) * rng.uniform(0.45, 0.8)
        line(xc, rng.uniform(*o['line_w']) * 0.8, a, pal['line_light'])

    # ---- angel ring: pointed highlight dashes per strand, jagged band
    if o['ring']:
        tr = o['t_ring']
        r0, r1 = max(0, int((tr - 0.09) * h)), min(h, int((tr + 0.09) * h) + 1)
        Tb, loc, sb = TT[r0:r1], local[r0:r1], sid[r0:r1]
        ring = np.zeros((r1 - r0, w))
        for j in range(ns):
            if rng.uniform() < 0.15:   # some strands catch no light: the band reads as broken
                continue
            for _ in range(int(rng.integers(1, 4))):
                # one pointed spike: diamond in (strand-local x, t), sharp edged, long along the strand
                yc = tr + rng.normal(0, 0.007)
                hl = rng.uniform(*o['ring_len'])
                xc, hw = rng.uniform(0.25, 0.75), rng.uniform(0.18, 0.42)
                dx = np.abs(loc - xc) / hw
                reach = hl * np.clip(1 - dx, 0, 1) ** 1.3
                d = np.abs(Tb - yc) / np.maximum(reach, 1e-5)
                a = np.clip((1 - d) * 4, 0, 1) * (sb == j) * (dx < 1)
                ring = np.maximum(ring, a * rng.uniform(0.8, 1.0))
        # shadow band right under the ring (painters darken there so the highlight pops)
        under = np.exp(-((TT - (tr + 0.045)) / 0.03) ** 2) * o.get('ring_shadow', 0.35)
        col = _mix(col, pal['shade'], under)
        glow = np.exp(-((Tb - tr) / 0.025) ** 2) * 0.25
        col[r0:r1] = _mix(col[r0:r1], pal['highlight'], np.clip(glow + ring * o['ring_alpha'], 0, 1))

    # ---- grain stretched along the strand
    g = rng.normal(0, 1, (max(h // 48, 4), w))
    g = np.array([np.interp(np.linspace(0, 1, h), np.linspace(0, 1, len(c)), c) for c in g.T]).T
    col = col * (1 + o['grain'] * g[..., None] * 0.5)
    return np.clip(col, 0, 1)


class Atlas:
    """Atlas layout in UV space. Strip slots fill the top `strip_frac` of the texture as columns;
    the cap (periodic in u) fills the bottom band. Strip t runs downwards in the image (root at top)."""

    def __init__(self, size=2048, slots=8, strip_frac=0.78, pad_px=4):
        self.size, self.slots, self.strip_frac, self.pad = size, slots, strip_frac, pad_px / size

    def slot_uv(self, slot, x, t):
        """slot index, x across (0..1), t along (0..1) -> (u, v)."""
        u0 = slot / self.slots + self.pad
        u1 = (slot + 1) / self.slots - self.pad
        v_top, v_bot = 1 - self.pad, 1 - self.strip_frac + self.pad
        return u0 + np.asarray(x) * (u1 - u0), v_top - np.asarray(t) * (v_top - v_bot)

    def cap_uv(self, x, t):
        v_top, v_bot = 1 - self.strip_frac - self.pad, self.pad
        return np.asarray(x), v_top - np.asarray(t) * (v_top - v_bot)

    def paint(self, pal, seed=0, opts=None, cap_opts=None):
        """Returns (S, S, 4) float RGBA, row 0 = image bottom (Blender pixel order), sRGB values."""
        S = self.size
        rng = np.random.default_rng(seed)
        img = np.zeros((S, S, 3))
        H = int(round(S * self.strip_frac))
        W = S // self.slots
        for i in range(self.slots):
            strip = paint_strip(W, H, rng, pal, opts)
            img[S - H:, i * W:(i + 1) * W] = strip[::-1]      # flip: image rows go bottom -> top
        co = dict(opts or {}); co.update({'strands': (48, 64), 'fine_lines': 30, 'light_lines': 18, 'ring': False}); co.update(cap_opts or {})
        cap = paint_strip(S, S - H, rng, pal, co, periodic=True)
        img[:S - H] = cap[::-1]
        return np.concatenate([img, np.ones((S, S, 1))], 2)


def sample(img_strip, x, t):
    """Bilinear sample of an (h, w, C) strip (row 0 = t 0) at arrays x, t in 0..1."""
    h, w = img_strip.shape[:2]
    fx = np.clip(np.asarray(x) * w - 0.5, 0, w - 1.001)
    fy = np.clip(np.asarray(t) * h - 0.5, 0, h - 1.001)
    x0, y0 = fx.astype(int), fy.astype(int)
    ax, ay = (fx - x0)[..., None], (fy - y0)[..., None]
    a = img_strip[y0, x0] * (1 - ax) + img_strip[y0, x0 + 1] * ax
    b = img_strip[y0 + 1, x0] * (1 - ax) + img_strip[y0 + 1, x0 + 1] * ax
    return a * (1 - ay) + b * ay
