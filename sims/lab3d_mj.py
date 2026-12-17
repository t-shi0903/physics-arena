"""MuJoCo physics for the 3D lab Shorts (owner 2026-12-15: "物理的におかしい、めり込みが多い、ふわふわしすぎ").

Why this replaced sims/lab3d_phys.py (the hand-written solver is kept as the "legacy" engine):
- Scale: the old scene was 2 m cubes falling in 9.81 m/s^2. Viewers read the object as a toy (no size cue), so a
  toy that falls like a 2 m crate looks floaty / slow motion (the "miniature" effect in reverse). Here the physics
  runs at real toy size: 1 scene unit = SCALE metres (a 2-unit cube = a 20 cm jelly cube), so it falls ~3x faster
  on screen, as a real one would.
- Soft bodies: shape matching (a goal-pull, not elasticity) + particle-only collisions let spikes and pins pass
  between the particles. Now: a tetrahedral FEM solid (MuJoCo flex, linear elasticity with Young's modulus and
  Poisson ratio) whose tetrahedra (not just vertices) collide with the obstacles; the visible surface is embedded
  in the tetrahedra (barycentric), so it cannot cross an obstacle more than the solver's contact margin.
- Hard bodies: one aggregated impulse per substep (wobbly rests, odd spins) -> MuJoCo rigid body with multi-point
  convex contacts (multiccd); bounciness = contact damping ratio derived from the coefficient of restitution.
- No hacks: no air damping on every particle, no "bounce kick" with a random spin, no strain limiter.

penetration() measures what a viewer sees: how deep the rendered surface goes into an obstacle, and how deep an
obstacle's tip/edge goes into the rendered surface (in body sizes). sanity() in lab3d.py rejects a step above
PEN_MAX, so a clipping video never posts.
"""
import math

import numpy as np

import lab3d_phys as P

SCALE = 0.1            # metres per scene unit: a 2-unit body = 20 cm
DENSITY = 1000.0       # kg/m^3 (jelly / rubber ~ water)
RIGID_K = 1.0e6        # contact stiffness (1/s^2): a 20 cm ball at 5 m/s sinks ~5 mm into the floor, then rebounds
POISSON = float(__import__("os").environ.get("LAB3D_POISSON", "0.42"))
# Elasticity model (owner 2026-12-16): MuJoCo's default 3D flex model is Saint Venant-Kirchhoff, which softens under
# compression and has a stable INVERTED state past ~40 % squash: a squashed jelly stayed dented / crumpled (a ball at
# 0.14 MPa stayed 23 % flat on a plain floor; physical: 1.4 %). 1 = MuJoCo 4.1's Stable Neo-Hookean (mjsFlex.elastic3d,
# not in MJCF): it resists compression harder the more it is squashed, so every soft body springs back to its shape.
ELASTIC3D = int(__import__("os").environ.get("LAB3D_SNH", "1"))
PEN_MAX = 0.06         # body sizes (a 20 cm cube: 12 mm) of visible clipping allowed in any frame


# ------------------------------------------------------------------ material
def young_of(soft):
    """softness 0..1 -> Young's modulus (Pa). 100 % ~ 3 kPa (a wobbly jelly: squashes to ~40 % on impact and springs
    back, owner 2026-12-16 "凹んで戻るのか凹みっぱなしかわからん"), 10 % ~ 0.4 MPa (firm rubber). 0 % = rigid body.
    (Was 1.5 kPa: under its own weight that jelly stayed pancaked, which read as "stuck dented".)"""
    return 10 ** (5.8 - 2.0 * soft)


def damping_ratio(e):
    """Coefficient of restitution -> damping ratio of the contact spring (e = exp(-zeta*pi/sqrt(1-zeta^2)))."""
    e = min(max(e, 1e-3), 0.98)
    l = math.log(e)
    return -l / math.sqrt(math.pi ** 2 + l * l)


# ------------------------------------------------------------------ geometry -> MJCF
def _f(v):
    return " ".join(f"{x:.5f}" for x in v)


def _cone_mesh(r, h, n=28):
    pts = [(r * math.cos(a), r * math.sin(a), 0.0) for a in np.linspace(0, 2 * math.pi, n, endpoint=False)]
    return [c for p in pts + [(0, 0, h)] for c in p]


def colliders_xml(cols, s=SCALE):
    assets, geoms = [], []
    for i, c in enumerate(cols):
        x, y, z = (v * s for v in c["pos"])
        if c["type"] == "cone":
            assets.append(f'<mesh name="cone{i}" vertex="{_f(_cone_mesh(c["r"] * s, c["h"] * s))}"/>')
            geoms.append(f'<geom type="mesh" mesh="cone{i}" pos="{_f((x, y, z))}"/>')
        elif c["type"] == "box":
            eul = f' euler="0 {c["ry"]:.4f} 0"' if c.get("ry") else ""     # tilted ramp (SIDES)
            geoms.append(f'<geom type="box" size="{_f([v * s / 2 for v in c["size"]])}" pos="{_f((x, y, z))}"{eul}/>')
        elif c["type"] == "cyl":
            geoms.append(f'<geom type="cylinder" size="{c["r"] * s:.5f} {c["h"] * s / 2:.5f}" '
                         f'pos="{_f((x, y, z + c["h"] * s / 2))}"/>')
        elif c["type"] == "sphere":
            geoms.append(f'<geom type="sphere" size="{c["r"] * s:.5f}" pos="{_f((x, y, z))}"/>')
    return "\n".join(assets), "\n".join(geoms)


def lattice(shape, size, n):
    """Rest lattice nodes (centred) + tetrahedra (6 per cell, Kuhn split) of a box or a ball."""
    g = np.linspace(-size / 2, size / 2, n)
    X, Y, Z = np.meshgrid(g, g, g, indexing="ij")
    q = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    sp = g[1] - g[0]
    keep = np.ones(len(q), bool)
    if shape == "sphere":
        keep = np.linalg.norm(q, axis=1) <= size / 2 + 0.75 * sp
    idx = -np.ones(len(q), int)
    idx[keep] = np.arange(keep.sum())
    I = lambda i, j, k: (i * n + j) * n + k  # noqa: E731
    kuhn = [(0, 1, 3, 7), (0, 1, 5, 7), (0, 2, 3, 7), (0, 2, 6, 7), (0, 4, 5, 7), (0, 4, 6, 7)]
    tets = []
    for i in range(n - 1):
        for j in range(n - 1):
            for k in range(n - 1):
                cor = [I(i + (b >> 2 & 1), j + (b >> 1 & 1), k + (b & 1)) for b in range(8)]
                if all(keep[c] for c in cor):
                    for t in kuhn:
                        tets.append([idx[cor[a]] for a in t])
    nodes = q[keep].copy()
    if shape == "sphere":      # snap the outer nodes onto the ball surface: collisions match what is drawn
        r = np.linalg.norm(nodes, axis=1)
        out = r > size / 2
        nodes[out] *= (size / 2 / r[out])[:, None]
    tets = np.array(tets, int)
    vol = np.einsum("ij,ij->i", np.cross(nodes[tets[:, 1]] - nodes[tets[:, 0]], nodes[tets[:, 2]] - nodes[tets[:, 0]]),
                    nodes[tets[:, 3]] - nodes[tets[:, 0]])
    flip = vol < 0
    tets[flip] = tets[flip][:, [0, 2, 1, 3]]
    tets = tets[np.abs(vol) > 1e-9 * size ** 3]
    return nodes, tets


def embed(nodes, tets, V):
    """Barycentric weights of surface vertices V in the rest tetrahedra (nearest tet when a vertex is outside all)."""
    A = nodes[tets]
    T = np.transpose(A[:, 1:] - A[:, :1], (0, 2, 1))
    Tinv = np.linalg.inv(T)
    cen = A.mean(1)
    idx = np.zeros((len(V), 4), int)
    w = np.zeros((len(V), 4))
    for i, v in enumerate(V):
        near = np.argsort(np.linalg.norm(cen - v, axis=1))[:24]
        b = np.einsum("tij,tj->ti", Tinv[near], v - A[near, 0])
        bb = np.concatenate([1 - b.sum(1, keepdims=True), b], 1)
        best = near[int(np.argmax(bb.min(1)))]
        bb = bb[int(np.argmax(bb.min(1)))]
        idx[i], w[i] = tets[best], bb
    return idx, w


RAD_K = 1.0            # vertex ball radius / lattice spacing (>= 0.71 closes the skin; 1.0: dips <= 0.3 spacing)


def vertex_normals(V, F):
    tris = np.array([t for q in F for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))], int)
    fn = np.cross(V[tris[:, 1]] - V[tris[:, 0]], V[tris[:, 2]] - V[tris[:, 0]])
    N = np.zeros_like(V)
    for j in range(3):
        np.add.at(N, tris[:, j], fn)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    if (np.einsum("ij,ij->i", N, V - V.mean(0)) < 0).mean() > 0.5:
        N = -N
    return N


def skin_offset(nodes, tets, V, F, r, fr):
    """Drawn surface = core point embedded in the tets + r along the locally rotated rest normal."""
    N0 = vertex_normals(V, F)
    core = V - r * N0
    idx, w = embed(nodes, tets, core)
    # the tet each vertex is embedded in (its 4 nodes) -> deformation gradient per frame
    Dm = np.transpose(nodes[idx[:, 1:]] - nodes[idx[:, :1]], (0, 2, 1))
    Dminv = np.linalg.inv(Dm)
    out = np.empty((len(fr), len(V), 3))
    for f, X in enumerate(fr):
        c = np.einsum("vkc,vk->vc", X[idx], w)
        Ds = np.transpose(X[idx[:, 1:]] - X[idx[:, :1]], (0, 2, 1))
        Fg = Ds @ Dminv
        # rotate the rest normal by the local ROTATION only (polar decomposition of F): the vertex balls' skin is
        # what touches a spike tip, and a sheared normal (F^-T n) folded the drawn surface into creases there
        U, _, Vt = np.linalg.svd(Fg)
        Rl = U @ Vt
        bad = np.linalg.det(Rl) < 0
        if bad.any():
            U[bad, :, -1] *= -1
            Rl[bad] = U[bad] @ Vt[bad]
        n = np.einsum("vij,vj->vi", Rl, N0)
        out[f] = c + r * n
    return taubin(out, F)


def project_out(X, cols, floor=0.0):
    """Last centimetre: drawn vertices that ended inside an obstacle (between two vertex balls, under 2-10 g) are
    moved onto its surface, so the picture never shows a ball or blade inside the jelly (0.10 -> 0 body sizes)."""
    for f in range(len(X)):
        d, n = P._all_sdf(X[f], cols, floor)
        m = d < 0
        if m.any():
            X[f, m] -= (d[m] - 1e-3)[:, None] * n[m]
    return X


def tent(X, F, cols, margin=0.03, slope=1.0, reach=0.45):
    """Owner 2026-12-16 ("貫通したりとか違和感"): a spike or nail tip must never show INSIDE the jelly. The FEM skin
    is a union of vertex balls one lattice spacing wide, so a needle tip can still slip up between two of them (up to
    0.19 body sizes at 3-10 g). Where a tip is under the body, the downward-facing skin around it is lifted into a
    small tent over the tip (a cone of the given slope), which is what a real rubber sheet pressed by a needle does."""
    tips = []
    for c in cols:
        x, y, z = c["pos"]
        if c["type"] == "cone":
            tips.append((x, y, z + c["h"], 0.0))
        elif c["type"] == "cyl" and c["r"] < 0.2 and not c.get("leg"):   # thin pins; the wide pole is a flat top, handled by SDF
            tips.append((x, y, z + c["h"], c["r"]))
    if not tips:
        return X
    T = np.array(tips, float)
    for f in range(len(X)):
        V = X[f]
        N = vertex_normals(V, F)
        down = N[:, 2] < -0.2
        lo, hi = V[:, :2].min(0) - reach, V[:, :2].max(0) + reach
        near = T[((T[:, :2] >= lo) & (T[:, :2] <= hi)).all(1)]
        if not len(near):
            continue
        need = np.full(len(V), -np.inf)
        for tx, ty, tz, tr in near:
            rho = np.hypot(V[:, 0] - tx, V[:, 1] - ty)
            m = down & (rho < reach + tr) & (V[:, 2] < tz + margin + 0.6)
            if m.any():
                need[m] = np.maximum(need[m], tz + margin - slope * np.maximum(rho[m] - tr, 0.0))
        lift = need - V[:, 2]
        V[:, 2] += np.where(lift > 0, lift, 0.0)
    return X


def taubin(X, F, iters=8, lam=0.6, mu=-0.63):
    """Volume-keeping smoothing of the drawn surface (all frames): the coarse lattice dents a surface around each
    spike tip with folds (285 of 11.6k triangles flipped, seen as dark creases); 8 passes leave ~30, clipping +0.004."""
    tris = np.array([t for q in F for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))], int)
    E = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), 1), axis=0)
    I = np.concatenate([E[:, 0], E[:, 1]])
    J = np.concatenate([E[:, 1], E[:, 0]])
    deg = np.bincount(I, minlength=X.shape[1]).astype(float)[None, :, None]

    def lap(Y):
        o = np.zeros_like(Y)
        np.add.at(o, (slice(None), I), Y[:, J])
        return o / deg - Y
    for _ in range(iters):
        X = X + lam * lap(X)
        X = X + mu * lap(X)
    return X


def rounded_box_geoms(size, r, mass):
    a = size / 2 - r
    g = [f'<inertial pos="0 0 0" mass="{mass:.4f}" diaginertia="{_f([mass * size ** 2 / 6] * 3)}"/>']
    for ax in range(3):
        hs = [a, a, a]
        hs[ax] = a + r
        g.append(f'<geom type="box" size="{_f(hs)}"/>')
        o = [i for i in range(3) if i != ax]
        for s1 in (-a, a):
            for s2 in (-a, a):
                p1, p2 = [0.0] * 3, [0.0] * 3
                p1[ax], p2[ax] = -a, a
                p1[o[0]] = p2[o[0]] = s1
                p1[o[1]] = p2[o[1]] = s2
                g.append(f'<geom type="capsule" size="{r:.5f}" fromto="{_f(p1 + p2)}"/>')
    return "".join(g)


# ------------------------------------------------------------------ hydraulic press (owner 2026-12-16 "面白みがない")
# A moving machine instead of a static bed: a steel plate slams down with a FIXED force, holds, then lifts. A firm
# body barely gives, a jelly goes flat, and when the plate lifts every soft body visibly springs back to its shape
# (answers "凹んで戻るのか凹みっぱなしかわからん"). Force-limited (not position-driven), so the squash depends on the
# material, as with a real press. Plate = a box on a vertical slide joint driven by a speed controller with a force cap.
PRESS = {"size": (3.0, 3.0, 0.5), "z0": 3.5, "force": 1200.0, "mass": 20.0, "t_down": 0.55, "t_up": 1.35,
         "v_down": 2.2, "v_up": 1.4}


def press_xml(pr, s=SCALE):
    sx, sy, sz = (v * s / 2 for v in pr["size"])
    zc = pr["z0"] * s + sz
    return (f'<body name="press" pos="0 0 {zc:.5f}"><joint name="pz" type="slide" axis="0 0 1"/>'
            f'<geom type="box" size="{sx:.5f} {sy:.5f} {sz:.5f}" mass="{pr["mass"]}"/></body>')


def press_force(pr, t, z, v, g, s=SCALE):
    """Generalised force on the plate's slide joint (N): hold, slam down (capped at pr.force), lift back."""
    m = pr["mass"]
    if t < pr["t_down"]:
        f = 4000.0 * (0.0 - z) - 400.0 * v
    elif t < pr["t_up"]:
        f = max(-pr["force"], min(pr["force"], 3000.0 * (-pr["v_down"] - v)))
    else:
        f = 2000.0 * ((pr["v_up"] if z < 0 else 0.0) - v) if z < 0 else 4000.0 * (0.0 - z) - 400.0 * v
    return f + m * g


# ------------------------------------------------------------------ simulation
def simulate(shape, size, pos, rot, vel, spin, cols, seconds, fps=30, soft=0.5, rigid=False, restitution=0.0,
             friction=0.6, gravity=1.0, mesh=None, n=8, planar=False, press=None, boost=None):
    """Returns dict(frames (F,N,3) scene units, verts (F,V,3), events [(t, pos, speed)], contacts per frame)."""
    import mujoco
    s = SCALE
    assets, geoms = colliders_xml(cols, s)
    R0 = P.rot_matrix(rot)
    p0 = np.asarray(pos, float) * s
    g = 9.81 * gravity
    V, F = mesh
    pxml = press_xml(press) if press else ""
    if rigid:
        dt = 0.0002
        m = DENSITY * (size * s) ** 3 * (0.5236 if shape == "sphere" else 1.0)
        # contact = stiff spring-damper (per unit mass): restitution e sets the damping ratio exactly
        # (MuJoCo's default timeconst/dampratio form goes unstable below dampratio ~0.3, i.e. e > ~0.6)
        zeta = damping_ratio(restitution) if restitution > 0 else 1.0
        kc = RIGID_K
        bc = 2 * zeta * math.sqrt(kc)
        # dead hits (e = 0): MuJoCo's own critically damped contact. The stiff spring form is only for bouncy
        # bodies (a ball): with it a hard block landing across two block edges was flung 35 cm sideways.
        sref = "0.004 1" if restitution <= 0 else f"{-kc:.0f} {-bc:.2f}"
        if shape == "prism":     # SIDES (2026-12-17): the regular polygon prism itself as a convex mesh; mass from
            # its real volume (area x depth), inertia computed by MuJoCo from the shape
            Vp = np.unique(np.round(np.asarray(V, float), 7), axis=0)
            Vp = Vp[np.hypot(Vp[:, 0], Vp[:, 2]) > 1e-6]       # the cap centres are not hull corners
            ar = Vp[Vp[:, 1] > 0]
            ang = np.argsort(np.arctan2(ar[:, 2], ar[:, 0]))
            ar = ar[ang]
            area = 0.5 * abs(np.dot(ar[:, 0], np.roll(ar[:, 2], 1)) - np.dot(ar[:, 2], np.roll(ar[:, 0], 1)))
            m = DENSITY * area * (Vp[:, 1].max() - Vp[:, 1].min()) * s ** 3
            assets += f'<mesh name="prism" vertex="{_f((Vp * s).ravel())}"/>'
            body_geom = f'<geom type="mesh" mesh="prism" mass="{m:.4f}"/>'
        elif shape == "sphere":
            body_geom = f'<geom type="sphere" size="{size * s / 2:.5f}" mass="{m:.4f}"/>'
        else:   # the drawn rounded box, built from native shapes (3 boxes + 12 edge capsules): exact and stable.
            # (as a convex mesh hull, landings on an edge chattered and a block slid 20-40 cm across the floor)
            body_geom = rounded_box_geoms(size * s, 0.16 * size * s, m)
        quat = np.zeros(4)
        import mujoco as _mj
        _mj.mju_mat2Quat(quat, R0.ravel())
        joint = '<freejoint/>'
        xml = f"""<mujoco><option timestep="{dt}" gravity="0 0 {-g}" integrator="implicitfast" cone="elliptic">
 <flag multiccd="enable"/></option>
 <default><geom friction="{friction} 0.005 0.0001" solref="{sref}" solimp="0.9 0.95 0.001"/></default>
 <asset>{assets}</asset><worldbody><geom type="plane" size="5 5 .1"/>{geoms}
 <body name="b" pos="{_f(p0)}" quat="{_f(quat)}">{joint}{body_geom}</body>{pxml}</worldbody></mujoco>"""
    else:
        dt = 0.0005 if soft < 0.35 else 0.001
        # contacts stiffen with gravity (10 g pressed the jelly 12-15 % of its size into the spikes with 2 ms contacts)
        tc = 0.002 / math.sqrt(max(1.0, gravity))
        dt = min(dt, tc / 2)
        # vertices are balls of radius r ~ lattice spacing: their union is a closed skin (a spike tip cannot slip
        # between vertices, as it did with point particles); the lattice is shrunk by r so lattice + r = drawn size
        a = size / (n - 1 + 2 * RAD_K)
        r = RAD_K * a
        nodes, tets = lattice(shape, size - 2 * r, n)
        P0 = nodes * s @ R0.T + p0
        mass = DENSITY * (size * s) ** 3 * (0.5236 if shape == "sphere" else 1.0)
        E = young_of(soft)
        # material damping: firm rubber rings a little, jelly wobbles a few times and settles (no endless jiggle)
        damp = 0.001 + 0.0025 * soft
        # the floor and the obstacles get the SAME contact as the jelly (2026-12-17): MuJoCo averages the solref /
        # solimp of the two sides, so the default geom contact (0.02 s) made every jelly contact ~5x softer than
        # intended: at 12 g the jelly sank 2.4 cm into the floor and squeezed through the grate; a 200 m drop
        # went 14 cm into the floor
        xml = f"""<mujoco><option timestep="{dt}" gravity="0 0 {-g}" integrator="discrete" solver="Newton"/>
 <default><geom solref="{tc:.5f} 1" solimp="0.95 0.99 0.0005"/></default>
 <asset>{assets}</asset><worldbody><geom type="plane" size="5 5 .1"/>{geoms}
 <flexcomp name="b" type="direct" dim="3" radius="{r * s:.5f}" mass="{mass:.4f}" dof="full"
   point="{_f(P0.ravel())}" element="{' '.join(map(str, tets.ravel()))}">
  <edge equality="false"/>
  <elasticity young="{E:.1f}" poisson="{POISSON}" damping="{damp:.5f}"/>
  <contact condim="3" friction="{friction}" solref="{tc:.5f} 1" solimp="0.95 0.99 0.0005" selfcollide="none"/>
 </flexcomp>{pxml}</worldbody></mujoco>"""
    if rigid:
        model = mujoco.MjModel.from_xml_string(xml)
    else:
        sp = mujoco.MjSpec.from_string(xml)
        sp.flexes[0].elastic3d = ELASTIC3D
        model = sp.compile()
    data = mujoco.MjData(model)
    v0 = np.asarray(vel, float) * s
    w0 = np.asarray(spin, float)
    if rigid:
        data.qvel[:3] = v0
        data.qvel[3:6] = R0.T @ w0          # free joint angular velocity is in the body frame
    else:
        rel = P0 - p0
        data.qvel[:3 * len(P0)] = (v0 + np.cross(w0, rel)).ravel()
    if press:
        pj = model.joint("pz")
        pq, pv = pj.qposadr[0], pj.dofadr[0]
        nb = 6 if rigid else 3 * len(P0)     # the body's own dofs come first (the press body is last in the XML)
        press_z, p_moving = [], False
    else:
        nb = 6 if rigid else len(data.qvel)
    mujoco.mj_forward(model, data)
    frames, contacts, events = [], [], []
    last_touch, last_ev, prev_v = -1.0, -1.0, v0.copy()
    cur_b = None
    in_touch = False
    if rigid:
        pts = V[:: max(1, len(V) // 400)]   # NB biased sample: only for shapes/contrast, not the centre
    base_dt, cur_tc = dt, None
    for f in range(int(round(seconds * fps))):
        t_end = (f + 1) / fps
        while data.time < t_end - 1e-9:
            h = base_dt
            if not rigid:
                # fast impacts (2026-12-17: a 200 m drop hits at 62 m/s): with a fixed 1 ms step the jelly moved 6 cm
                # per step (3x a vertex ball) and with a fixed 2 ms contact it went 5-14 cm into the floor. While the
                # body is fast, the step keeps any vertex to <= 0.3 ball radii per step and the contact time shrinks
                # with the speed (same squash depth as a 5 m/s landing); both go back once it has slowed down.
                vmax = float(np.sqrt((data.qvel[:nb].reshape(-1, 3) ** 2).sum(1).max()))
                tcv = min(tc, tc * 5.0 / max(vmax, 1e-6))
                tcv = max(tcv, 4e-5)
                if cur_tc is None or abs(tcv - cur_tc) > 0.15 * cur_tc:
                    model.geom_solref[:, 0] = tcv
                    model.flex_solref[:, 0] = tcv
                    cur_tc = tcv
                h = max(2e-5, min(base_dt, cur_tc / 2, 0.3 * r * s / max(vmax, 1e-6)))
            rem = t_end - data.time
            model.opt.timestep = rem if rem < 1.5 * h else h     # land exactly on the frame time
            if planar and rigid:
                data.qvel[1] = 0.0
                data.qvel[3] = data.qvel[5] = 0.0
            if rigid and restitution > 0:
                # real restitution falls to ~0 at low impact speed: a fast hit bounces, the slow corner taps of a
                # settling block are dead (with one constant e a tilted block chattered on its corners and "walked"
                # 20-30 cm across the floor)
                vsp = np.linalg.norm(data.qvel[:3]) + np.linalg.norm(data.qvel[3:6]) * size * s / 2
                b = bc if vsp > 0.5 else 2 * math.sqrt(kc)
                if b != cur_b:
                    model.geom_solref[:, 1] = -b
                    cur_b = b
            if press:
                data.qfrc_applied[pv] = press_force(press, data.time, data.qpos[pq], data.qvel[pv], g)
            mujoco.mj_step(model, data)
            if boost and rigid:     # finale "150 % bounciness" (lab3d_burst): each bounce leaves faster than it hit
                if data.ncon:
                    in_touch = True
                elif in_touch:
                    in_touch = False
                    if data.qvel[2] > 0:
                        data.qvel[2] *= boost
            if press:           # the slam: the plate was coming down fast and is stopped by the body
                pvel = data.qvel[pv]
                if pvel < -0.8:
                    p_moving = True
                elif p_moving and pvel > -0.3:
                    p_moving = False
                    zb = (data.qpos[pq] / s + press["z0"])
                    events.append((round(data.time, 3), [0.0, 0.0, float(zb)], 9.0))
                    last_ev = data.time
            # impacts are found per substep: a stiff bounce starts and ends inside one video frame
            nc = data.ncon
            if nc:
                t = data.time
                vc = data.qvel[:3].copy() if rigid else data.qvel[:nb].reshape(-1, 3).mean(0)
                speed = float(np.linalg.norm(prev_v) / s)
                dv = np.linalg.norm(vc - prev_v) / s
                if (t - last_touch > 0.1 or dv > 4.0) and speed > 1.2 and t - last_ev > 0.12:
                    cp = np.mean([data.contact[i].pos for i in range(nc)], 0)
                    events.append((round(t, 3), [float(u) for u in cp / s], round(speed, 2)))
                    last_ev = t
                last_touch = t
            prev_v = data.qvel[:3].copy() if rigid else data.qvel[:nb].reshape(-1, 3).mean(0)
        contacts.append(int(data.ncon))
        if press:
            press_z.append(float(data.qpos[pq] / s + press["z0"]))   # plate bottom, scene units
        if rigid:
            frames.append((data.xmat[1].reshape(3, 3).copy(), data.qpos[:3].copy()))
        else:
            frames.append(data.flexvert_xpos.copy())
    if rigid:
        verts = np.array([(V @ Rm.T) + x / s for Rm, x in frames])
        fr = np.array([(pts @ Rm.T) + x / s for Rm, x in frames])
    else:
        fr = np.array(frames) / s
        verts = skin_offset(nodes, tets, V, F, r, fr)
        if press:
            for f in range(len(verts)):
                verts[f:f + 1] = project_out(verts[f:f + 1], cols + [press_box(press, press_z[f])])
        else:
            verts = project_out(verts, cols)
        verts = tent(verts, F, cols)
    out = {"frames": fr, "verts": verts, "events": events, "contacts": contacts}
    if press:
        out["press_z"] = press_z
    return out


def press_box(pr, zb):
    """The plate as a static collider at bottom height zb (scene units), for clipping checks and drawing."""
    return {"type": "box", "pos": (0.0, 0.0, zb + pr["size"][2] / 2), "size": pr["size"]}


# ------------------------------------------------------------------ measurement: visible clipping
def _feature_points(cols):
    """Sharp/thin parts a viewer notices poking through: cone tips + points along cone axes, pin tops, edges."""
    out = list(P.features(cols))
    for c in cols:
        x, y, z = c["pos"]
        if c["type"] == "cone":
            out += [(x, y, z + c["h"] * f) for f in (0.6, 0.8, 0.92)]
        if c["type"] == "cyl":
            out += [(x, y, z + c["h"] * f) for f in (0.5, 0.8)]
    return np.array(out, float).reshape(-1, 3)


def _winding(Pts, Vt, tris):
    """Generalised winding number of points w.r.t. a closed triangle mesh (inside ~ 1)."""
    a = Vt[tris[:, 0]][None] - Pts[:, None]
    b = Vt[tris[:, 1]][None] - Pts[:, None]
    c = Vt[tris[:, 2]][None] - Pts[:, None]
    la, lb, lc = (np.linalg.norm(u, axis=2) for u in (a, b, c))
    det = np.einsum("pti,pti->pt", a, np.cross(b, c))
    den = la * lb * lc + np.einsum("pti,pti->pt", a, b) * lc + np.einsum("pti,pti->pt", b, c) * la \
        + np.einsum("pti,pti->pt", c, a) * lb
    return np.arctan2(det, den).sum(1) / (2 * np.pi)


def _seg_dist(P, a, b):
    ab = b - a
    t = np.clip(np.einsum("ptc,tc->pt", P[:, None] - a[None], ab) / np.maximum((ab * ab).sum(1), 1e-12)[None], 0, 1)
    return np.linalg.norm(P[:, None] - (a[None] + t[..., None] * ab[None]), axis=2)


def _tri_dist(P, Vt, tris):
    """Exact distance of points P to a triangle mesh (how deep a tip sits inside the drawn surface)."""
    a, b, c = Vt[tris[:, 0]], Vt[tris[:, 1]], Vt[tris[:, 2]]
    n = np.cross(b - a, c - a)
    nn = np.maximum((n * n).sum(1), 1e-18)
    d = np.einsum("ptc,tc->pt", P[:, None] - a[None], n) / np.sqrt(nn)[None]
    q = P[:, None] - d[..., None] * (n / np.sqrt(nn)[:, None])[None]
    def side(u, v):
        return np.einsum("ptc,tc->pt", np.cross(v[None] - u[None], q - u[None]), n) >= 0
    inside = side(a, b) & side(b, c) & side(c, a)
    edge = np.minimum(np.minimum(_seg_dist(P, a, b), _seg_dist(P, b, c)), _seg_dist(P, c, a))
    return np.where(inside, np.abs(d), edge).min(1)


def penetration(verts, faces, cols, size, every=2, floor=0.0):
    """Worst visible clipping over the segment, in body sizes: (surface into obstacle, obstacle into surface)."""
    tris = np.array([t for q in faces for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))], int)
    feat = _feature_points(cols[0] if cols and isinstance(cols[0], list) else cols)
    worst_in, worst_out = 0.0, 0.0
    per_frame = bool(cols) and isinstance(cols[0], list)     # moving machine: one collider list per frame
    for fi in range(0, len(verts), every):
        Vt = verts[fi]
        cf = cols[fi] if per_frame else cols
        d, _ = P._all_sdf(Vt, cf, floor)
        worst_in = max(worst_in, float(-d.min()))
        if len(feat):
            lo, hi = Vt.min(0) - 1e-6, Vt.max(0) + 1e-6
            cand = feat[((feat >= lo) & (feat <= hi)).all(1)]
            if len(cand):
                wn = _winding(cand, Vt, tris)
                inside = cand[np.abs(wn) > 0.5]
                if len(inside):
                    worst_out = max(worst_out, float(_tri_dist(inside, Vt, tris).max()))
    return round(worst_in / size, 4), round(worst_out / size, 4)
