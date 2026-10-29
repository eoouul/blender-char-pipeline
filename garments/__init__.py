# Garment library. Each garment type is a module here exposing
#   build(ctx, params) -> list[bpy objects]        geometry (+ Cloth modifier for simulated garments)
# and optionally
#   LAYER   0 = cloth against the body, 1 = cloth over settled layer-0 cloth, 2 = rigid accessories (default)
#   FRAMES  cloth frames for its layer (the layer runs the max of its garments)
#   finish(ctx, params, objs) -> list[objects]     thickness / trims once every layer has settled
# Garments register how they follow the armature with ctx.skin() / ctx.bone(); build_game does the rest.
import importlib, re
import numpy as np
import bpy
from bkit import toon, flat, make_obj, add_outline, merge, world_verts, simulate_cloth, kd_weights, skin_to, parent_to_bone

PALETTE = {'coat': ['#f7f7fb', '#c6c8dc'], 'lining': ['#5b5fcf', '#3c3a98'], 'lining_dark': ['#3f3f8e', '#2a2866'],
           'trim': ['#d6b97f', '#8a6c46'], 'gem': ['#3f86ff', '#1336b4'], 'black': ['#26262e', '#141419']}
# the silver_coat outfit, used when a config has no outfit.garments list
DEFAULT_OUTFIT = [{'type': t} for t in ('open_coat', 'bell_sleeves', 'hood_down', 'stand_collar', 'brooch_bolo', 'belt_chain')]
NA = 120


def mesh_co(ob):
    c = np.empty(len(ob.data.vertices) * 3); ob.data.vertices.foreach_get('co', c)
    return c.reshape(-1, 3)


def set_co(ob, co):
    ob.data.vertices.foreach_set('co', co.ravel()); ob.data.update()


def thicken(ctx, ob, thick, mat_off, rim_off, subsurf=1):
    """Solidify inward (lining via material offset), subsurf, smooth, outline."""
    m_ = ob.modifiers.new('Thick', 'SOLIDIFY')
    m_.thickness, m_.offset, m_.material_offset, m_.material_offset_rim = thick, -1, mat_off, rim_off
    if subsurf:
        sd = ob.modifiers.new('Subsurf', 'SUBSURF'); sd.levels = sd.render_levels = subsurf
    ob.data.polygons.foreach_set('use_smooth', np.ones(len(ob.data.polygons), bool))
    add_outline(ob, ctx.outline, 0.0016)


def seams(mat, positions, width=0.005, col=(0.72, 0.74, 0.84)):
    """Multiply thin seam lines (along UV u) over a toon material."""
    if mat.get('seams'):
        return
    mat['seams'] = True
    nt = mat.node_tree
    emi = next(n for n in nt.nodes if n.type == 'EMISSION')
    src = emi.inputs['Color'].links[0].from_socket
    u = (np.arange(512) + 0.5) / 512
    line = np.zeros(512)
    for p in positions:
        line = np.maximum(line, np.clip(1 - np.abs(u - p) / width, 0, 1))
    rgb = 1 - line[:, None] * (1 - np.array(col))[None]
    img = bpy.data.images.new(mat.name + '_seams', 512, 4)
    img.pixels.foreach_set(np.concatenate([np.tile(rgb[None], (4, 1, 1)), np.ones((4, 512, 1))], 2).astype(np.float32).ravel())
    img.pack()
    tex = nt.nodes.new('ShaderNodeTexImage'); tex.image = img
    mul = nt.nodes.new('ShaderNodeMix'); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
    nt.links.new(src, mul.inputs[6]); nt.links.new(tex.outputs['Color'], mul.inputs[7]); nt.links.new(mul.outputs[2], emi.inputs['Color'])


class Ctx:
    """The measured rest-pose body every garment builds against (call after the A-pose bake)."""

    def __init__(self, scene, arm, body, hair, outline, palette=None, log=print, rig=None):
        import rig_map
        from bkit import char_config
        self.scene, self.arm, self.body, self.hair, self.outline, self.log = scene, arm, body, hair, outline, log
        self.rig = rig or rig_map.get(arm, char_config())
        icfg = char_config().get('import') or {}
        self.hair_re = re.compile(icfg.get('hair_materials') or r'HAIR|(?i:hair)')
        # leg skin for shells (thigh_highs): VRoid '_SKIN' / 'Body' material names, or import.skin_materials
        self.skin_re = re.compile(icfg.get('skin_materials') or 'SKIN|Body')
        self.palette = dict(PALETTE, **(palette or {}))
        self._mats, self._W = {}, None
        self.parts, self.anchors = {}, {}          # garment type -> objects; named attach points (waist, collar_front)
        self.attachments, self.torso_cloth = [], []  # (ob, mode, arg); cloth over the torso (hair goes outside it)
        self.trims, self.settled, self.colliders = {}, [], []
        self.layer = 0                              # layer being built
        self.tuck_hair = False                      # pull front hair inside torso cloth (open coat)
        self.mname = [m.name for m in body.data.materials]
        self.vmat = np.full(len(body.data.vertices), -1)
        for p in body.data.polygons:
            self.vmat[list(p.vertices)] = p.material_index
        self.bco = bco = world_verts(body, bpy.context.evaluated_depsgraph_get())
        groups = {g.index: g.name for g in body.vertex_groups}
        # bones that move with each arm / leg (upper limb bone and below, no skirt/sleeve physics chains)
        self.arm_bones = {s: self.rig.limb(s, 'arm') for s in 'LR'}
        self.leg_bones = self.rig.limb('L', 'leg') | self.rig.limb('R', 'leg')
        side_of = {n: s for s in 'LR' for n in self.arm_bones[s]}
        self.W_arm = {'L': np.zeros(len(bco)), 'R': np.zeros(len(bco))}
        for v in body.data.vertices:
            for g in v.groups:
                s = side_of.get(groups[g.group])
                if s:
                    self.W_arm[s][v.index] += g.weight
        self.arm_w = self.W_arm['L'] + self.W_arm['R']
        self.is_hair = self.mat_mask(self.hair_re)
        self.torso_v = (self.arm_w < 0.3) & ~self.is_hair
        self.hips, self.neck = self.bh('hips'), self.bh('neck')
        self.z_sh = self.bh('upper_arm.L')[2]
        self.z_el = min(self.bh('lower_arm.L')[2], self.bh('lower_arm.R')[2])
        self.z_knee = self.bh('lower_leg.L')[2]
        self.CX, self.CY = 0.0, self.hips[1]
        self.upper_arm_v = (self.arm_w >= 0.3) & (bco[:, 2] > self.z_el + 0.03)
        # collision proxies: 'body' (torso + upper arms) and 'arm' on layer 0; 'outer' / 'outer_arm' add settled cloth
        self.colls = {k: self._coll(n) for k, n in (('body', 'ColBody'), ('arm', 'ColArm'), ('outer', 'ColOuter'),
                                                    ('outer_arm', 'ColOuterArm'))}
        self.proxies = [self._proxy('ProxyTorso', self.torso_v, ['body', 'outer']),
                        self._proxy('ProxyUpperArm', self.upper_arm_v, ['body', 'outer']),
                        self._proxy('ProxyArm', self.arm_w >= 0.3, ['arm', 'outer_arm'])]
        # radial envelopes (max radius per angle) of the torso and torso + upper arms on a z grid
        self.NA, self.TH = NA, np.linspace(0, 2 * np.pi, NA, endpoint=False)
        self.ZG = np.linspace(self.z_knee - 0.15, self.z_sh + 0.06, 64)
        self.ENV_T = np.array([self.ring_env(bco[self.torso_v], z) for z in self.ZG])
        self.ENV_C = np.array([self.ring_env(bco[self.torso_v | self.upper_arm_v], z) for z in self.ZG])

    # ---------------------------------------------------------------- body queries
    def bh(self, name):
        """World head of a bone given by role ('upper_arm.L', 'neck', ...) or by bone name."""
        return np.array(self.arm.matrix_world @ self.arm.pose.bones[self.rig.resolve(name)].head)

    def mat_mask(self, key):
        """Body vertices whose material name contains key (str) or matches it (compiled regex)."""
        hit = (lambda n: key.search(n)) if hasattr(key, 'search') else (lambda n: key in n)
        return np.isin(self.vmat, [i for i, n in enumerate(self.mname) if hit(n)])

    def weight_matrix(self):
        """Dense body weights [vertex, group]."""
        if self._W is None:
            self._W = np.zeros((len(self.bco), len(self.body.vertex_groups)))
            for v in self.body.data.vertices:
                for g in v.groups:
                    self._W[v.index, g.group] = g.weight
        return self._W

    def weights(self, regex):
        """Summed body weights of the vertex groups matching regex, per body vertex."""
        idx = [g.index for g in self.body.vertex_groups if re.search(regex, g.name)]
        return self.weight_matrix()[:, idx].sum(1)

    def weights_of(self, bones):
        """Summed body weights of the vertex groups of the given bone names, per body vertex."""
        idx = [g.index for g in self.body.vertex_groups if g.name in bones]
        return self.weight_matrix()[:, idx].sum(1)

    def polar(self, pts):
        dx, dy = pts[:, 0] - self.CX, pts[:, 1] - self.CY
        return np.hypot(dx, dy), np.mod(np.arctan2(dx, -dy), 2 * np.pi)

    def outward(self, p):
        return np.array([p[0] - self.CX, p[1] - self.CY, 0.0]) + 1e-6

    def ring_env(self, pts, z, band=0.015):
        sel = pts[np.abs(pts[:, 2] - z) < band]
        r = np.full(NA, np.nan)
        if len(sel):
            d, th = self.polar(sel)
            np.fmax.at(r, (th / (2 * np.pi) * NA).astype(int) % NA, d)
        good = ~np.isnan(r)
        if not good.any():
            return np.full(NA, 0.08)
        idx = np.arange(NA)
        r = np.interp(idx, np.concatenate([idx[good] - NA, idx[good], idx[good] + NA]), np.tile(r[good], 3))
        r = np.max([np.roll(r, k) for k in range(-4, 5)], axis=0)
        ker = np.exp(-np.linspace(-2, 2, 9) ** 2); ker /= ker.sum()
        return np.array([np.dot(ker, np.roll(r, 4 - k)[:9]) for k in range(NA)])

    def env_at(self, E, z, th):
        ZG = self.ZG
        z = np.asarray(z, float); th = np.asarray(th, float)
        zi = np.clip(np.interp(z, ZG, np.arange(len(ZG))), 0, len(ZG) - 1)
        ti = th / (2 * np.pi) * NA
        z0 = np.floor(zi).astype(int); z1 = np.minimum(z0 + 1, len(ZG) - 1); fz = zi - z0
        t0 = np.floor(ti).astype(int) % NA; t1 = (t0 + 1) % NA; ft = ti - np.floor(ti)
        return (E[z0, t0] * (1 - ft) + E[z0, t1] * ft) * (1 - fz) + (E[z1, t0] * (1 - ft) + E[z1, t1] * ft) * fz

    def neck_radius(self, z, rmax):
        """Max torso radius around the neck joint in a 1 cm band at z (None if nothing there)."""
        b, n = self.bco, self.neck
        sel = b[(np.abs(b[:, 2] - z) < 0.01) & self.torso_v & (np.hypot(b[:, 0] - n[0], b[:, 1] - n[1]) < rmax)]
        return np.hypot(sel[:, 0] - n[0], sel[:, 1] - n[1]).max() if len(sel) else None

    def waist_z(self):
        """Narrowest torso height between hips and chest."""
        zs = np.linspace(self.hips[2] + 0.05, self.neck[2] - 0.25, 30)
        return zs[int(np.argmin([self.ring_env(self.bco[self.torso_v], z, 0.01).mean() for z in zs]))]

    def front_y(self, x, z, rx=0.015, rz=0.012):
        """Front-most (min y) torso surface near (x, z)."""
        b = self.bco
        near = b[(np.abs(b[:, 0] - x) < rx) & (np.abs(b[:, 2] - z) < rz) & self.torso_v]
        return near[:, 1].min() if len(near) else self.neck[1] - 0.08

    def shell_radius(self, objs, dilate=3):
        """Radial extent of garment meshes: returns (r(z, th), z_lo, z_hi); r = 0 outside [z_lo, z_hi]."""
        pts = np.vstack([mesh_co(o) @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3] for o in objs])
        ze = np.linspace(pts[:, 2].min(), pts[:, 2].max(), 41)
        rm = np.zeros((40, NA))
        r, t = self.polar(pts)
        np.maximum.at(rm, (np.clip(np.digitize(pts[:, 2], ze) - 1, 0, 39), (t / (2 * np.pi) * NA).astype(int) % NA), r)
        for _ in range(dilate):
            rm = np.maximum(rm, np.maximum(np.roll(rm, 1, 1), np.roll(rm, -1, 1)))

        def at(z, th):
            zi = np.clip(np.digitize(z, ze) - 1, 0, 39)
            return np.where((z >= ze[0]) & (z <= ze[-1]), rm[zi, (np.asarray(th) / (2 * np.pi) * NA).astype(int) % NA], 0.0)
        return at, ze[0], ze[-1]

    def clear_slope(self, z0, r0, th, clearance=0.02, objs=()):
        """Steepest slope (dz/dr) per angle th of a cone hanging from the ring (r0, z0) that stays `clearance`
        above the torso + upper arms and the given settled meshes: how a garment worn from the neckline
        can start without intersecting the shoulders."""
        pts = np.vstack([self.bco[self.torso_v | self.upper_arm_v]] + [mesh_co(o) for o in objs])
        r_v, t_v = self.polar(pts)
        dz = z0 - pts[:, 2]
        ok = (dz > 0) & (r_v > r0 + 0.005)
        tan_max = np.full(NA, 4.0)
        np.minimum.at(tan_max, (t_v[ok] / (2 * np.pi) * NA).astype(int) % NA, (dz[ok] - clearance) / (r_v[ok] - r0))
        tan_max = np.min([np.roll(tan_max, k) for k in range(-3, 4)], axis=0)
        return np.clip(np.interp(th, self.TH, tan_max, period=2 * np.pi), 0.1, 4.0)

    # ---------------------------------------------------------------- materials
    def colors(self, params, **roles):
        """Colour roles for a garment; params['colors'] may set any role to a palette key or a [base, shade] hex pair."""
        c = dict(roles); c.update(params.get('colors', {}))
        return c

    def mat(self, name, col, thr=0.12):
        """Cached toon material; col = palette key or [base, shade] hex pair."""
        pair = tuple(self.palette[col] if isinstance(col, str) else col)
        key = (name, pair, thr)
        if key not in self._mats:
            self._mats[key] = toon(name, *pair, thr=thr)
        return self._mats[key]

    def flat(self, name, col):
        key = (name, col)
        if key not in self._mats:
            self._mats[key] = flat(name, col)
        return self._mats[key]

    # ---------------------------------------------------------------- collisions, trims, attachment
    def _coll(self, name):
        c = bpy.data.collections.new(name); self.scene.collection.children.link(c); return c

    def _proxy(self, name, vmask, colls, thick=0.006):
        faces = [tuple(p.vertices) for p in self.body.data.polygons if vmask[list(p.vertices)].all()]
        ob = make_obj(name, self.bco, faces, [], subsurf=0, coll=self.colls[colls[0]])
        for c in colls[1:]:
            self.colls[c].objects.link(ob)
        ob.hide_render = True
        ob.modifiers.new('Collision', 'COLLISION')
        ob.collision.thickness_outer = thick
        ob.collision.cloth_friction = 10
        return ob

    def cloth_coll(self, default='body'):
        """Collision collection for cloth built now: the given proxies on layer 0, body + settled cloth above it."""
        return self.colls[default if self.layer == 0 else ('outer_arm' if default == 'arm' else 'outer')]

    def collide_with(self, objs):
        """Copy settled cloth into the 'outer' collision collection for the next layer."""
        for src in objs:
            c = src.copy(); c.data = src.data.copy(); c.name = src.name + '_Col'
            self.colls['outer'].objects.link(c); self.colls['outer_arm'].objects.link(c); c.hide_render = True
            c.modifiers.new('Collision', 'COLLISION'); c.collision.thickness_outer = 0.004
            self.colliders.append(c)

    def trim(self, part, mat):
        """Queue a trim sweep (V, F, FM); trims sharing a material merge into one object after finishing."""
        self.trims.setdefault(mat, []).append(part)

    def trim_recipe(self, ob, edges, w, t, mat):
        """Record which grid edges carry trims so pose_render.py can rebuild them on re-draped cloth:
        col0 / col-1 (side edges), row0 (pinned edge), hem (last row, open), ring-1 (last row, closed)."""
        ob['trim_edges'], ob['trim_size'], ob['trim_mat'] = edges, [w, t], mat.name

    def skin(self, ob, mask='torso', weights=None):
        """k-nearest body weights; mask: 'torso' (no arm / hair influence), 'arm' (arm vertices only) or None
        (whole body). weights: explicit {group: w}."""
        self.attachments.append((ob, 'weights' if weights is not None else 'skin', weights if weights is not None else mask))

    def bone(self, ob, bone):
        """Rigid attachment to a bone given by role ('neck', 'upper_chest', 'spine', ...) or by name."""
        self.attachments.append((ob, 'bone', self.rig.resolve(bone)))


# -------------------------------------------------------------------- stages driven by build_game
def load(specs):
    items = []
    for s in specs:
        mod = importlib.import_module(f'garments.{s["type"]}')
        items.append(dict(type=s['type'], mod=mod, p=s.get('params', {}), layer=s.get('layer', getattr(mod, 'LAYER', 2)), objs=[]))
    return items


def build_all(ctx, items):
    """Build garments layer by layer; each layer's cloth settles before the next layer is built over it."""
    for layer in sorted({it['layer'] for it in items}):
        if layer > 0 and ctx.settled:
            ctx.collide_with([o for o in ctx.settled if o.name + '_Col' not in bpy.data.objects])
        cur = [it for it in items if it['layer'] == layer]
        ctx.layer = layer
        for it in cur:
            it['objs'] = list(it['mod'].build(ctx, it['p']) or [])
            ctx.parts.setdefault(it['type'], []).extend(it['objs'])
        cloth = [(it, o) for it in cur for o in it['objs'] if o.modifiers.get('Cloth')]
        if cloth:
            frames = max(it['p'].get('frames', getattr(it['mod'], 'FRAMES', 40)) for it, _ in cloth)
            ctx.log(f'layer {layer}: simulating {", ".join(o.name for _, o in cloth)} ({frames} frames)')
            simulate_cloth([o for _, o in cloth], frames=frames)
            ctx.settled += [o for _, o in cloth]
    for c in ctx.colliders + ctx.proxies:
        bpy.data.objects.remove(c)
    ctx.colliders, ctx.proxies = [], []


def finish_all(ctx, items):
    for it in items:
        if hasattr(it['mod'], 'finish'):
            extra = it['mod'].finish(ctx, it['p'], it['objs']) or []
            it['objs'] += extra
            ctx.parts[it['type']] += extra
    for mat, parts in ctx.trims.items():
        tv, tf, _ = merge(parts)
        ob = make_obj('GoldTrim' if mat.name == 'Gold' else f'Trim_{mat.name}', tv, tf, [mat])
        add_outline(ob, ctx.outline, 0.0012)
        ctx.skin(ob)
    ctx.trims = {}


def attach_all(ctx):
    # torso garments never get dragged by the arms; sleeves follow the arms only
    masks = {None: None, 'torso': (ctx.arm_w < 0.05) & ~ctx.is_hair, 'arm': ctx.arm_w >= 0.2}
    for ob, mode, arg in ctx.attachments:
        if mode == 'bone':
            parent_to_bone(ob, ctx.arm, arg)
            continue
        if mode == 'skin':
            me_w = np.array(ob.matrix_world)
            pts = mesh_co(ob) @ me_w[:3, :3].T + me_w[:3, 3]
            arg = kd_weights(ctx.body, ctx.bco, pts, k=12, groups_filter=masks[arg])
        skin_to(ob, ctx.arm, arg)
