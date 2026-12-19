"""The punchline step of every 3D lab Short (owner 2026-12-16: "最後のやつははじけたり、破れたりしてもいい ... 1000に拘らん
でいい。最後はオチとして振り切って結果も面白くなるように").

The sweep 0 % -> 100 % shows the physics; the LAST step goes far past the scale (softness 1000 %, gravity 5000 %,
drop height 1 km, bounciness 150 %) and the outcome changes in kind, not in degree:
- soft bodies BURST: the jelly is squashed past its tear limit and splits into lumpy chunks + spray that fly out
  sideways (the pressure is released where the body is squeezed), land with a wobble and spread into puddles;
- the bouncy ball gains energy on every bounce (restitution > 1) and leaves through the top of the frame.

How the burst stays believable (owner: no unexplained oddities): the FEM body (lab3d_mj) runs until it is squashed
past ~35 % of its peak squash; at that frame its lattice nodes are clustered (k-means) into chunks, each chunk keeps
its nodes' volume (radius from volume share) and momentum, plus a radial burst speed of ~1 m/s (real jelly splats);
chunks fly ballistically at the step's gravity, slide along obstacles, stop under the press plate, and flatten into a
puddle on the floor (volume kept, damped wobble). The drawn body is parked under the floor from that frame and the
chunks (parked before it) take its place; the lattice nodes follow their chunk, so contrast/key-frame logic still work.
"""
import math

import numpy as np

import lab3d_phys as P

# punchline per experiment: value shown on screen (beyond the normal scale) and the outcome word (outcome words are
# allowed on screen, mechanics are not: owner 2026-12-14)
FINALE = {
    # kind = HOW it breaks, chosen to fit what the variable does when pushed too far (owner 2026-12-19: "毎回爆破落ちじゃ
    # なくて ... 柔らかすぎて液体みたいになっちゃう、大きすぎて垂れちゃう ... その時の形式とか変数とか状況に合わせて"):
    #   burst   = torn into chunks that fly (a violent cause: a 1 km fall, a centrifuge)
    #   melt    = turns liquid on contact and flows: through the grate, between the spikes, off the table edge
    #   sag     = too big/heavy to hold its own shape: slumps slowly into a thick blob that droops over everything
    #   flatten = slammed into a thin sheet that hugs the stage (crushing weight)
    #   exit    = leaves the shot (a ball that gains energy, a wheel nothing can stop)
    # A NEW experiment must add its own entry here with the kind that fits it (tests/lab3d_finale_check.py), and may
    # override it per stage with "by_stage" when that stage makes another outcome the natural one.
    "softness": {"value": 1000, "word": "MELT!", "kind": "melt", "by_stage": {"press": {"word": "SQUIRT!"}}},
    "gravity": {"value": 5000, "word": "FLAT!", "kind": "flatten"},
    "height": {"value": 1000, "word": "SPLAT!", "kind": "burst"},
    "bounce": {"value": 150, "word": "BYE!", "kind": "exit"},
    "spin": {"value": 5000, "word": "BOOM!", "kind": "burst"},
    "size": {"value": 100, "word": "FLOP!", "kind": "sag"},   # a 1 m jelly cannot carry its own weight (square-cube law)
    "sides": {"value": 360, "word": "BYE!", "kind": "exit"},    # a real wheel: no corner hits, clears the curb and rolls out of shot
}
KINDS = ("burst", "melt", "sag", "flatten", "exit")
GOO = {   # liquid-like punchlines (particles, drawn as one merged blob by lab3d_blend metaballs)
    # visc: neighbour velocity blending per substep; coh: pull between near particles; fric: tangential speed kept
    # on surfaces per substep; drag: bulk damping (1/s); start: frames after first contact when it loses its shape
    # *0 = the values at the moment of contact, easing to the final ones over tau seconds: the jelly visibly TURNS
    # liquid (holds together for a beat, then lets go), instead of falling apart in one frame
    "melt": {"visc": 0.05, "coh": 0.03, "fric": 0.98, "drag": 1.0, "start": 5, "vmax": 9.0, "visc0": 0.4, "coh0": 0.6, "tau": 0.3},
    "sag": {"visc": 0.25, "coh": 0.04, "fric": 0.97, "drag": 0.8, "start": 5, "vmax": 14.0, "visc0": 0.7, "coh0": 0.3, "tau": 0.6},
    "flatten": {"visc": 0.10, "coh": 0.15, "fric": 0.95, "drag": 1.0, "start": 1, "vmax": 6.0, "visc0": 0.3, "coh0": 0.5, "tau": 0.1},
}


def finale_of(spec):
    """The punchline entry for this spec (stage override applied), or None."""
    f = FINALE.get(spec.get("exp"))
    if not f:
        return None
    f = dict(f)
    f.update(f.pop("by_stage", {}).get(spec.get("obstacle"), {}))
    return f


FILM = 0.22            # scene units: the squashed jelly film the press plate stops on after the burst
PARK = -60.0            # scene units: under the floor, out of every camera view
ICO = None


def is_finale(spec, k):
    f = FINALE.get(spec.get("exp"))
    return bool(f and spec.get("finale", True) and k == len(spec["values"]) - 1 and spec["values"][k] == f["value"])


def with_finale(values, exp):
    """5 sweep values -> 4 sweep values (first, two middles, max) + the punchline value."""
    f = FINALE.get(exp)
    if not f or not values or values[-1] == f["value"]:
        return list(values)
    v = list(values)
    if len(v) >= 5:
        v = [v[0], v[1], v[3], v[4]]
    return v + [f["value"]]


def _ico(sub=2):
    """Unit icosphere (vertices, faces)."""
    global ICO
    if ICO is not None and ICO[2] == sub:
        return ICO[0], ICO[1]
    t = (1 + 5 ** 0.5) / 2
    V = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
         (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    F = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
         (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
         (8, 6, 7), (9, 8, 1)]
    V = [np.array(v, float) / np.linalg.norm(v) for v in V]
    for _ in range(sub):
        mid, F2 = {}, []

        def m(a, b):
            key = (min(a, b), max(a, b))
            if key not in mid:
                p = V[a] + V[b]
                V.append(p / np.linalg.norm(p))
                mid[key] = len(V) - 1
            return mid[key]
        for a, b, c in F:
            ab, bc, ca = m(a, b), m(b, c), m(c, a)
            F2 += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        F = F2
    ICO = (np.array(V), np.array(F, int), sub)
    return ICO[0], ICO[1]


def burst_frame(frames, after=0):
    """First frame where the body is squashed past 35 % of its peak squash (height / start height)."""
    ext = frames.max(1)[:, 2] - frames.min(1)[:, 2]
    h = ext / ext[0]
    peak = float(h[after:].min())
    thr = 1.0 - 0.35 * (1.0 - peak)
    idx = np.nonzero(h[after:] <= thr)[0]
    return int(after + (idx[0] if len(idx) else int(np.argmin(h[after:]))))


def _kmeans(X, k, rng, iters=12):
    C = X[rng.choice(len(X), k, replace=False)]
    for _ in range(iters):
        lab = np.argmin(((X[:, None] - C[None]) ** 2).sum(2), 1)
        for j in range(k):
            if (lab == j).any():
                C[j] = X[lab == j].mean(0)
    return np.argmin(((X[:, None] - C[None]) ** 2).sum(2), 1), C


def simulate_burst(frames, fb, volume, cols, fps, gravity, seed=1, press_z=None, press_half=None, n_chunks=26,
                   n_spray=46, speed=1.0):
    """Chunks + spray from frame fb on. Returns dict(centre (F,M,3), radius (M,), axes (F,M,3,3), node_of (N,),
    first (M,) frame each droplet appears). Scene units (0.1 m); gravity in g."""
    rng = np.random.default_rng(seed)
    nf, N = frames.shape[0], frames.shape[1]
    X = frames[fb]
    Vn = (frames[fb] - frames[max(0, fb - 1)]) * fps
    lab, C = _kmeans(X, n_chunks, rng)
    share = np.bincount(lab, minlength=n_chunks) / N
    keep = share > 0
    # chunks: 88 % of the volume; spray droplets: the rest (small, fast)
    r_chunk = (3 * 0.88 * volume * share / (4 * math.pi)) ** (1 / 3)
    r_spray = (3 * 0.12 * volume / n_spray / (4 * math.pi)) ** (1 / 3) * rng.uniform(0.55, 1.3, n_spray)
    cen = X.mean(0)
    pos = [C[j] for j in range(n_chunks)]
    vel = [Vn[lab == j].mean(0) if keep[j] else np.zeros(3) for j in range(n_chunks)]
    rad = list(np.where(keep, r_chunk, 0.0))
    # spray starts on the rim of the squashed body (largest horizontal distance from the centre)
    dh = np.linalg.norm((X - cen)[:, :2], axis=1)
    rim = np.argsort(-dh)[: max(n_spray * 2, 1)]
    for i in range(n_spray):
        j = rim[rng.integers(len(rim))]
        pos.append(X[j].copy())
        vel.append(Vn[j].copy())
        rad.append(float(r_spray[i]))
    pos, vel, rad = np.array(pos), np.array(vel), np.array(rad)
    M = len(rad)
    spray = np.arange(M) >= n_chunks
    # the burst: radial (horizontal, where the squeezed jelly escapes) + a little lift; spray is faster
    d = pos - cen
    d[:, 2] = 0.0
    nd = np.linalg.norm(d, axis=1, keepdims=True)
    rnd = rng.normal(size=(M, 3))
    rnd[:, 2] = 0
    d = np.where(nd > 1e-6, d / np.maximum(nd, 1e-6), rnd / np.maximum(np.linalg.norm(rnd, axis=1, keepdims=True), 1e-6))
    ang = rng.uniform(-0.35, 0.35, M)
    ca, sa = np.cos(ang), np.sin(ang)
    d = np.stack([d[:, 0] * ca - d[:, 1] * sa, d[:, 0] * sa + d[:, 1] * ca, np.zeros(M)], 1)
    U = speed * np.where(spray, rng.uniform(11, 19, M), rng.uniform(5, 11, M)) * (0.6 + 0.6 * np.clip(nd[:, 0] / 1.5, 0, 1))
    if press_z is not None:   # squeezed out from under a plate: jets, much faster sideways and hardly up
        U = U * 1.8
    W = speed * np.where(spray, rng.uniform(9, 20, M), rng.uniform(3, 9, M))
    vel = vel * 0.3 + d * U[:, None]
    vel[:, 2] += W
    g = 98.1 * gravity                       # scene units / s^2
    sub = 8
    dt = 1.0 / fps / sub
    out_c = np.full((nf, M, 3), PARK)
    out_a = np.tile(np.eye(3), (nf, M, 1, 1)) * 0.0
    landed = np.full(M, -1.0)                # time since landing (s), -1 = flying
    squash = np.ones(M)                      # vertical scale while on the floor
    t_land_speed = np.zeros(M)
    cap = np.ones(M)                         # thinnest it was pressed (plate): it stays that flat
    for f in range(fb, nf):
        for _ in range(sub):
            fly = landed < 0
            vel[fly, 2] -= g * dt
            pos += vel * dt
            # obstacles: slide along them (normal velocity removed, tangential damped)
            if cols:
                dd, nn = P._all_sdf(pos, cols, floor=-1e9)
                hit = (dd < rad * 0.8) & fly
                if hit.any():
                    pos[hit] += ((rad[hit] * 0.8 - dd[hit])[:, None]) * nn[hit]
                    vn = (vel[hit] * nn[hit]).sum(1, keepdims=True)
                    vel[hit] = (vel[hit] - np.minimum(vn, 0) * nn[hit]) * 0.85
            # the press plate is a ceiling while it is down (chunks under it shoot out sideways)
            if press_z is not None:
                zb = press_z[min(f, len(press_z) - 1)]
                under = (np.abs(pos[:, 0]) < press_half[0] + rad * 0.5) & (np.abs(pos[:, 1]) < press_half[1] + rad * 0.5)
                top = pos[:, 2] + rad * np.minimum(squash, cap)
                m = under & (top > zb)
                if m.any():
                    # squeezed between plate and floor: the chunk is pressed into a thin sheet (volume kept, so it
                    # spreads out from under the plate) and stays flat: a burst jelly does not spring back
                    cap[m] = np.minimum(cap[m], np.maximum(0.3, zb / (2 * rad[m])))
                    pos[m, 2] = np.minimum(pos[m, 2], zb - rad[m] * cap[m])
                    vel[m, 2] = np.minimum(vel[m, 2], 0)
            # floor: land, splat into a puddle (volume kept), slide a little, wobble
            low = (pos[:, 2] - rad * 0.55 <= 0) & fly
            if low.any():
                landed[low] = 0.0
                t_land_speed[low] = np.abs(vel[low, 2])
                vel[low, 2] = 0
            on = landed >= 0
            if on.any():
                landed[on] += dt
                vel[on, :2] *= math.exp(-7.0 * dt)
                vel[on, 2] = 0
                if cols:   # a puddle that slides into an obstacle stops there
                    dd, nn = P._all_sdf(pos[on], cols, floor=-1e9)
                    bump = dd < rad[on]
                    if bump.any():
                        ii = np.nonzero(on)[0][bump]
                        vel[ii, :2] = 0
        on = landed >= 0
        tl = np.maximum(landed, 0)
        amp = np.clip(t_land_speed / 25.0, 0.15, 0.5)
        target = 0.38
        squash = np.where(on, target + (1 - target) * np.exp(-9 * tl) - amp * np.exp(-5 * tl) * np.sin(28 * tl), 1.0)
        squash = np.minimum(np.clip(squash, 0.22, 1.25), cap)
        pos[on, 2] = rad[on] * squash[on] * 0.92
        out_c[f] = pos
        for i in range(M):
            if on[i]:
                s = squash[i]
                out_a[f, i] = np.diag([1 / math.sqrt(s), 1 / math.sqrt(s), s])
            else:                            # stretched a little along its flight (liquid-like), volume kept
                v = vel[i]
                sp = np.linalg.norm(v)
                st = 1.0 + min(0.45, sp * 0.025)
                u = v / sp if sp > 1e-6 else np.array([0, 0, 1.0])
                A = np.eye(3) / math.sqrt(st) + (st - 1 / math.sqrt(st)) * np.outer(u, u)
                out_a[f, i] = A
    return {"centre": out_c, "radius": rad, "axes": out_a, "node_of": lab, "chunk_c0": C, "n_chunks": n_chunks}


def drop_mesh(b, seed=1, sub=2):
    """Lumpy ellipsoid per droplet, per frame: (F, M*nv, 3) vertices + faces."""
    V0, F0 = _ico(sub)
    rng = np.random.default_rng(seed + 7)
    M = len(b["radius"])
    nv = len(V0)
    # lumps: a smooth random bump field per droplet (torn jelly is not a perfect ball)
    k = rng.normal(size=(M, 3, 3)) * 0.9
    ph = rng.uniform(0, 2 * np.pi, (M, 3))
    lump = np.ones((M, nv))
    for j in range(3):
        lump += 0.09 * np.sin(V0 @ k[:, j].T * 2.2 + ph[:, j]).T
    shape = V0[None] * lump[:, :, None] * b["radius"][:, None, None]        # (M, nv, 3)
    nf = b["centre"].shape[0]
    verts = np.einsum("fmij,mvj->fmvi", b["axes"], shape) + b["centre"][:, :, None, :]
    verts = verts.reshape(nf, M * nv, 3)
    faces = (F0[None] + (np.arange(M) * nv)[:, None, None]).reshape(-1, 3)
    return verts.astype(np.float32), faces


def apply(phys, spec, fps, gravity=1.0, volume=None, press=None, seed=1, speed=1.0):
    """Turn a finale step's FEM result into the burst: chunks mesh, body parked after the burst, nodes follow."""
    fr = phys["frames"]
    ev = phys["events"]
    after = int(ev[0][0] * fps) if ev else 0
    pz = phys.get("press_z")
    if pz:     # the press: only the plate's squeeze bursts it (not the little set-down under the waiting plate)
        after = next((f for f in range(len(pz)) if pz[f] < pz[0] - 0.3), after)
    fb = max(2, burst_frame(fr, after))
    cols = phys.get("colliders") or []
    pz = phys.get("press_z")
    half = (press["size"][0] / 2, press["size"][1] / 2) if press else None
    if pz:    # nothing holds the plate up any more: it slams on down to the jelly film, then lifts on schedule
        pz = list(pz)
        f_hold = int(press["t_up"] * fps)
        v = 0.5 * max(5.0, (pz[fb - 2] - pz[fb]) / 2 * fps) if fb >= 2 else 10.0   # the jelly still brakes it
        h_hold = pz[min(f_hold, len(pz) - 1)]
        z = pz[fb]
        for f in range(fb, len(pz)):
            if f < f_hold:
                z = max(FILM, z - v / fps)
                pz[f] = z
            else:
                pz[f] = max(FILM, pz[f] - h_hold + FILM)
        phys = dict(phys, press_z=pz)
    b = simulate_burst(fr, fb, volume, cols, fps, gravity, seed=seed, press_z=pz, press_half=half, speed=speed)
    dv, df = drop_mesh(b, seed)
    verts = phys["verts"].copy()
    verts[fb:] = PARK + 0 * verts[fb:]
    verts[fb:, :, 2] = PARK
    # nodes follow their chunk (contrast, key frame, sanity use node frames)
    nodes = fr.copy()
    lab = b["node_of"]
    for f in range(fb, len(fr)):
        nodes[f] = b["centre"][f][lab]
    out = dict(phys)
    out.update({"verts": verts, "frames": nodes, "drops": dv, "drop_faces": df, "burst_frame": fb,
                "burst_t": round(fb / fps, 3), "pre_frames": fr[:fb]})
    return out


def exit_info(phys, spec, fps, top=6.0, gone=14.0, axis=2):
    """Bounciness finale: every bounce goes higher (restitution > 1); the bounce that climbs past `gone` (scene units,
    well above the frame) never comes back: from there the ball is parked out of view. Returns the moment it passes
    the top of the frame on that last climb (for the outcome word) and the patched frames / verts."""
    fr, verts = phys["frames"].copy(), phys["verts"].copy()
    c = fr.mean(1)
    hi = np.nonzero(c[:, axis] > gone)[0]
    if not len(hi):
        return {"burst_t": None, "burst_frame": None}
    g = int(hi[0])
    j = g
    while j > 0 and c[j - 1, axis] > top:
        j -= 1
    if axis != 2:     # sideways exit (SIDES wheel): it stays where it left the shot, parked high above it
        fr[g:] = fr[g]
        verts[g:] = verts[g]
    fr[g:, :, 2] += 400.0
    verts[g:, :, 2] += 400.0
    return {"burst_t": round(j / fps, 3), "burst_frame": j, "frames": fr, "verts": verts}


# ------------------------------------------------------------------ liquid-like punchlines (melt / sag / flatten)
def simulate_goo(frames, fb, volume, cols, fps, gravity, mode, press_z=None, press_half=None, limit=None):
    """Position-based particles from the FEM nodes at frame fb on: gravity, a rest spacing (incompressible-ish),
    cohesion, viscosity, sliding contact with every obstacle and the floor (so it drips through a grate, runs between
    spikes, flows off a table edge, is squeezed out from under the press plate). Returns centre (F,N,3), radius,
    node_of (each FEM node -> its particle). Scene units (0.1 m); gravity in g."""
    par = GOO[mode]
    nf, N = frames.shape[0], frames.shape[1]
    x = frames[fb].astype(float).copy()
    v = (frames[fb] - frames[max(0, fb - 1)]) * fps
    d0 = (volume / N) ** (1 / 3)                   # rest spacing: the particles together keep the body's volume
    rad = np.full(N, 0.62 * d0)                    # contact radius against surfaces
    g = 98.1 * gravity
    sub = 8 if gravity < 5 else 16
    dt = 1.0 / fps / sub
    out = np.full((nf, N, 3), PARK)
    out[fb] = x
    # at contact the jelly is squashed (node spacing < d0); restored at once it would pop like a spring and throw
    # droplets everywhere: the rest spacing starts at the squashed spacing and eases back to d0 (it oozes back)
    D = x[:, None, :] - x[None, :, :]
    dist = np.sqrt((D ** 2).sum(2)) + np.eye(N) * 1e9
    d_start = max(0.85 * d0, min(d0, float(np.median(dist.min(1)))))
    for f in range(fb + 1, nf):
        a = math.exp(-(f - fb) / fps / par["tau"])
        dr = d0 + (d_start - d0) * math.exp(-(f - fb) / fps / 0.25)
        hcell = dr * 1.5
        coh = par["coh"] + (par["coh0"] - par["coh"]) * a
        visc = par["visc"] + (par["visc0"] - par["visc"]) * a
        for _ in range(sub):
            v[:, 2] -= g * dt
            v *= math.exp(-par["drag"] * dt)
            p = x + v * dt
            for _it in range(3):
                D = p[:, None, :] - p[None, :, :]
                dist = np.sqrt((D ** 2).sum(2)) + np.eye(N) * 1e9
                near = dist < hcell
                # rest spacing (push apart) + cohesion (pull together just past it)
                push = np.where(dist < dr, (dr - dist) * 0.5, 0.0)
                # cohesion is shared out over the neighbours (else 100 neighbours out-pull the spacing: the blob
                # shrank to a quarter of its volume, render 2026-12-19)
                nn_cnt = np.maximum(near.sum(1, keepdims=True), 1)
                pull = np.where(near & (dist >= dr), -(dist - dr) * 0.5 * coh * 6.0 / nn_cnt, 0.0)
                w = (push + pull) / np.maximum(dist, 1e-6)
                dp = (w[:, :, None] * D).sum(1) * 0.5
                # (a safety cap on one correction; the squashed start is handled by the eased rest spacing below)
                m = np.linalg.norm(dp, axis=1, keepdims=True)
                p += dp * np.minimum(1.0, 0.3 * d0 / np.maximum(m, 1e-9))
                # surfaces: obstacles + floor (slide along them)
                dd, nn = P._all_sdf(p, cols, floor=0.0)
                hit = dd < rad
                if hit.any():
                    p[hit] += ((rad[hit] - dd[hit])[:, None]) * nn[hit]
                if press_z is not None:
                    zb = press_z[min(f, len(press_z) - 1)]
                    under = (np.abs(p[:, 0]) < press_half[0]) & (np.abs(p[:, 1]) < press_half[1])
                    m = under & (p[:, 2] + rad > zb)
                    p[m, 2] = np.maximum(rad[m] * 0.5, zb - rad[m])
            nv = (p - x) / dt
            # viscosity: blend toward the neighbours' mean velocity
            cnt = near.sum(1, keepdims=True)
            mean = (near[:, :, None] * nv[None, :, :]).sum(1) / np.maximum(cnt, 1)
            nv = np.where(cnt > 0, nv + visc * (mean - nv), nv)
            # friction on whatever it touches
            dd, nn = P._all_sdf(p, cols, floor=0.0)
            touch = dd < rad * 1.15
            if touch.any():
                vn = (nv[touch] * nn[touch]).sum(1, keepdims=True)
                vt = nv[touch] - vn * nn[touch]
                nv[touch] = vt * par["fric"] + np.maximum(vn, 0) * nn[touch]
            # spreading speed of a heavy liquid ~ sqrt(g h) (~1 m/s here): the position corrections above must not
            # turn into faster jets (that read as an explosion, render 2026-12-19)
            hs = np.linalg.norm(nv[:, :2], axis=1, keepdims=True)
            vmax = par.get("vmax", 12.0) * math.sqrt(max(1.0, gravity))
            nv[:, :2] *= np.minimum(1.0, vmax / np.maximum(hs, 1e-9))
            nv[:, 2] = np.minimum(nv[:, 2], vmax)          # nothing is thrown upwards either
            x, v = p, nv
            if limit is not None:     # the puddle stops at the edge of the set (a real table has a rim of friction)
                r = np.linalg.norm(x[:, :2], axis=1)
                o = r > limit
                if o.any():
                    x[o, :2] *= (limit / r[o])[:, None]
                    v[o, :2] = 0
        out[f] = x
    return {"centre": out, "radius": rad, "node_of": np.arange(N), "d0": d0}


def apply_goo(phys, spec, fps, mode, gravity=1.0, volume=None, press=None, limit=None):
    """Turn the finale step's FEM result into a liquid / slumping / flattened body from the moment of contact."""
    fr = phys["frames"]
    ev = phys["events"]
    after = int(round(ev[0][0] * fps)) if ev else 10
    pz = phys.get("press_z")
    if pz:    # the press: it melts as the plate starts to squeeze, and the plate then runs down to the floor
        after = next((f for f in range(len(pz)) if pz[f] < pz[0] - 0.3), after)
    # it lands as a jelly and lets go at its flattest moment (the impact absorbed, nothing springs back): at the
    # rebound instead, the softest jelly was a tall thin column and the liquid looked like a different object
    ext = fr.max(1)[:, 2] - fr.min(1)[:, 2]
    w = GOO[mode]["start"]
    lo, hi = after, min(len(fr) - 30, after + 4 * w + 1)
    fb = int(lo + np.argmin(ext[lo:hi])) if hi > lo else after
    fb = int(min(len(fr) - 30, max(fb, after + 1)))
    if pz:
        pz = list(pz)
        f_hold = int(press["t_up"] * fps)
        h_hold = pz[min(f_hold, len(pz) - 1)]
        v = max(8.0, (pz[max(0, fb - 2)] - pz[fb]) / 2 * fps)
        z = pz[fb]
        for f in range(fb, len(pz)):
            if f < f_hold:
                z = max(FILM, z - v / fps)
                pz[f] = z
            else:
                pz[f] = max(FILM, pz[f] - h_hold + FILM)
        phys = dict(phys, press_z=pz)
    half = (press["size"][0] / 2, press["size"][1] / 2) if press else None
    g = simulate_goo(fr, fb, volume, phys.get("colliders") or [], fps, gravity, mode, press_z=pz, press_half=half,
                     limit=limit)
    verts = phys["verts"].copy()
    verts[fb:, :, 2] = PARK
    nodes = fr.copy()
    nodes[fb:] = g["centre"][fb:]
    out = dict(phys)
    out.update({"verts": verts, "frames": nodes, "goo": g["centre"].astype(np.float32), "goo_r": float(g["d0"]),
                "burst_frame": fb, "burst_t": round(fb / fps, 3), "pre_frames": fr[:fb], "goo_mode": mode})
    return out
