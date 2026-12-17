"""Numpy physics for the 3D lab Shorts (sims/lab3d.py). Blender only renders; the motion is computed here, so it is
deterministic, fast (well under a minute per experiment) and fully under our control.

Soft bodies: a lattice of particles held together by shape matching (Mueller et al. 2005, "Meshless deformations
based on shape matching"): every substep the particles are pulled toward the best rigid (+ a little linear) fit of
their rest shape. stiffness 1 = a rigid block, small stiffness = jelly that splats and slowly pulls itself back.
The rendered surface (a rounded box or a sphere) follows the lattice by trilinear interpolation.

Colliders are signed-distance shapes: floor, cones (spikes), boxes (steps, walls), cylinders (posts), spheres.
Contacts are logged as events (time, position, impact speed) for the sound and the "something happens" pacing.
"""
import math

import numpy as np

G = np.array([0.0, 0.0, -9.81])


# ------------------------------------------------------------------ colliders (signed distance + normal)
def _cone(p, c):
    """Upright cone: base centre c["pos"] (z = base), radius c["r"], height c["h"]."""
    x = p - np.asarray(c["pos"], float)
    q = np.stack([np.hypot(x[:, 0], x[:, 1]), x[:, 2]], 1)          # 2D (radial, height)
    r, h = c["r"], c["h"]
    # cone side line from (r,0) to (0,h); distance in 2D
    a = np.array([r, 0.0]); b = np.array([0.0, h])
    ab = b - a
    t = np.clip(((q - a) @ ab) / (ab @ ab), 0, 1)
    proj = a + t[:, None] * ab
    d_side = np.linalg.norm(q - proj, axis=1)
    inside = (q[:, 1] > 0) & (q[:, 1] < h) & (q[:, 0] < r * (1 - q[:, 1] / h))
    d_base = np.where(q[:, 0] < r, -q[:, 1], np.hypot(q[:, 0] - r, q[:, 1]))
    d = np.where(inside, -np.minimum(d_side, q[:, 1]), np.minimum(d_side, np.where(q[:, 1] < 0, np.abs(d_base), 1e9)))
    # normal: outward side normal (2D) mapped back to 3D
    n2 = np.array([h, r]) / np.hypot(h, r)
    rad = x[:, :2] / np.maximum(np.linalg.norm(x[:, :2], axis=1, keepdims=True), 1e-9)
    n = np.concatenate([rad * n2[0], np.full((len(p), 1), n2[1])], 1)
    tip = q[:, 1] >= h - 1e-6
    if tip.any():
        v = x[tip] - np.array([0, 0, h]); n[tip] = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    return d, n


def _roty(deg):
    """Rotation about +y by deg degrees (MuJoCo euler="0 deg 0" / Blender rotation_euler[1]): +x tips down to -z."""
    a = math.radians(deg)
    return np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])


def _box(p, c):
    if c.get("ry"):        # a tilted box (the SIDES ramp, 2026-12-17): distance in the box's own frame
        R = _roty(c["ry"])
        q = (p - np.asarray(c["pos"], float)) @ R
        d, n = _box(q, {"pos": (0, 0, 0), "size": c["size"]})
        return d, n @ R.T
    x = p - np.asarray(c["pos"], float)
    hs = np.asarray(c["size"], float) / 2
    q = np.abs(x) - hs
    out = np.linalg.norm(np.maximum(q, 0), axis=1)
    ins = np.minimum(q.max(1), 0)
    d = out + ins
    # normal: gradient of the box distance
    n = np.where(q > 0, np.maximum(q, 0) * np.sign(x), 0.0)
    ln = np.linalg.norm(n, axis=1)
    k = np.argmax(q, 1)
    inner = ln < 1e-9
    n2 = np.zeros_like(x)
    n2[np.arange(len(x)), k] = np.sign(x[np.arange(len(x)), k])
    n = np.where(inner[:, None], n2, n / np.maximum(ln, 1e-9)[:, None])
    return d, n


def _cyl(p, c):
    """Upright cylinder: base centre pos, radius r, height h."""
    x = p - np.asarray(c["pos"], float)
    rad = np.hypot(x[:, 0], x[:, 1])
    dr = rad - c["r"]
    dz = np.maximum(-x[:, 2], x[:, 2] - c["h"])
    d = np.where((dr > 0) | (dz > 0), np.hypot(np.maximum(dr, 0), np.maximum(dz, 0)), np.maximum(dr, dz))
    radial = np.concatenate([x[:, :2] / np.maximum(rad, 1e-9)[:, None], np.zeros((len(p), 1))], 1)
    up = np.zeros_like(x); up[:, 2] = np.where(x[:, 2] > c["h"] / 2, 1, -1)
    n = np.where((dz > dr)[:, None], up, radial)
    return d, n


def _sphere(p, c):
    x = p - np.asarray(c["pos"], float)
    l = np.linalg.norm(x, axis=1)
    return l - c["r"], x / np.maximum(l, 1e-9)[:, None]


SDF = {"cone": _cone, "box": _box, "cyl": _cyl, "sphere": _sphere}


def collide(p, v, colliders, rad, friction, floor=0.0):
    """Push particles out of every collider; returns indices + normals of contacts (for events)."""
    hit = np.zeros(len(p), bool)
    N = np.zeros_like(p)                  # contact normal per particle (last collider that touched it)
    under = p[:, 2] < floor + rad
    if under.any():
        p[under, 2] = floor + rad
        hit |= under
        N[under] = (0, 0, 1)
    for c in colliders:
        d, n = SDF[c["type"]](p, c)
        m = d < rad
        if m.any():
            p[m] += (rad - d[m])[:, None] * n[m]
            hit |= m
            N[m] = n[m]
    collide.normals = N
    return hit


# ------------------------------------------------------------------ soft body (shape matching)
class Body:
    def __init__(self, shape="box", size=2.0, n=8, pos=(0, 0, 4), rot=(0, 0, 0), vel=(0, 0, 0), spin=(0, 0, 0),
                 stiffness=1.0, beta=0.0, damping=0.0, friction=0.5, restitution=0.0, plastic=0.0, strain=0.8):
        g = np.linspace(-size / 2, size / 2, n)
        X, Y, Z = np.meshgrid(g, g, g, indexing="ij")
        q = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
        self.n, self.size, self.shape = n, size, shape
        self.keep = np.ones(len(q), bool)
        if shape == "sphere":
            self.keep = np.linalg.norm(q, axis=1) <= size / 2 * 1.0001 + (g[1] - g[0]) * 0.75
        R = rot_matrix(rot)
        self.q = q - q[self.keep].mean(0)
        self.x = self.q @ R.T + np.asarray(pos, float)
        w = np.asarray(spin, float)
        self.v = np.asarray(vel, float) + np.cross(w, self.x - np.asarray(pos, float))
        self.rad = (g[1] - g[0]) * 0.5
        self.stiffness, self.beta, self.damping = stiffness, beta, damping
        self.friction, self.restitution, self.plastic = friction, restitution, plastic
        self.strain = strain
        qq = self.q[self.keep]
        self.reach = float(np.linalg.norm(qq, axis=1).max())
        self.Aqq = np.linalg.inv(qq.T @ qq)

    def goal(self, p):
        k = self.keep
        c = p[k].mean(0)
        P = p[k] - c
        qq = self.q[k]
        A = P.T @ qq
        U, S, Vt = np.linalg.svd(A)
        Rm = U @ Vt
        if np.linalg.det(Rm) < 0:
            U[:, -1] *= -1
            Rm = U @ Vt
        T = Rm
        if self.beta > 0:
            L = A @ self.Aqq
            det = np.linalg.det(L)
            if det > 1e-6:
                L = L / det ** (1 / 3)
                T = self.beta * L + (1 - self.beta) * Rm
        return self.q @ T.T + c, Rm, c


def rot_matrix(rot):
    a, b, c = rot
    Rx = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    Ry = np.array([[np.cos(b), 0, np.sin(b)], [0, 1, 0], [-np.sin(b), 0, np.cos(b)]])
    Rz = np.array([[np.cos(c), -np.sin(c), 0], [np.sin(c), np.cos(c), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def simulate(body, colliders, seconds, fps=30, sub=12, gravity=1.0, floor=0.0, kick=None):
    """Returns frames (F, N, 3) of particle positions + contact events [(t, (x,y,z), speed)]."""
    dt = 1.0 / fps / sub
    a = 1 - (1 - min(body.stiffness, 0.999999)) ** (1.0 / sub) if body.stiffness < 1 else 1.0
    frames, events = [], []
    x, v = body.x.copy(), body.v.copy()
    k = body.keep
    last_hit_t = -1.0
    was = np.zeros(len(x), bool)
    impact, e_left = 0.0, 1.0
    spin_kick = np.random.default_rng(int(abs(x.sum()) * 1000) % 2**31).uniform(-1.6, 1.6, 3) * np.array([1, 1, 0.3])
    for f in range(int(seconds * fps)):
        for s in range(sub):
            t = (f * sub + s) * dt
            if kick:
                for kt, dv in kick:
                    if abs(t - kt) < dt / 2:
                        v[k] += np.asarray(dv, float)
            v[k] += G * gravity * dt
            v[k] *= (1 - body.damping * dt)
            p = x + v * dt
            vin = v.copy()
            hit = collide(p, v, colliders, body.rad, body.friction, floor)
            N1 = collide.normals
            g, Rm, c = body.goal(p)
            p[k] += a * (g[k] - p[k])
            # strain limit: even 100 % jelly holds together (a puddle, never an endless smear)
            d = p[k] - g[k]
            dl = np.linalg.norm(d, axis=1, keepdims=True)
            lim = body.strain * body.reach
            p[k] -= d * np.clip(1 - lim / np.maximum(dl, 1e-9), 0, None)
            hit2 = collide(p, v, colliders, body.rad, body.friction, floor)
            N2 = collide.normals
            hit |= hit2
            nv = (p - x) / dt
            if hit.any():   # friction: damp the tangential motion of touching particles
                # Coulomb-like friction along the touched surface (also along a spike's side): a soft body
                # pierced by spikes grips them and gets stuck part-way instead of sliding down through them
                Nc = np.where(hit2[:, None], N2, N1)[hit]
                vh = nv[hit]
                vn = (vh * Nc).sum(1, keepdims=True)
                vt = vh - vn * Nc
                nv[hit] = vh - vt * body.friction
            new = hit & ~was
            if new[k].sum() >= 1:
                speed = float(np.linalg.norm(vin[new].mean(0)))
                if speed > 1.2 and t - last_hit_t > 0.12:
                    events.append((round(t, 3), [float(u) for u in p[new].mean(0)], round(speed, 2)))
                    last_hit_t = t
            # energy guard: position projections must never add energy (no spurious bounce off a spike tip)
            e0 = 0.5 * (v[k] ** 2).sum() - (G[2] * gravity) * x[k, 2].sum()
            e1 = 0.5 * (nv[k] ** 2).sum() - (G[2] * gravity) * p[k, 2].sum()
            if e1 > e0 and (nv[k] ** 2).sum() > 1e-9:
                ke = 0.5 * (nv[k] ** 2).sum()
                nv *= np.sqrt(max(ke - (e1 - e0), 0.0) / ke)
            if body.restitution > 0:   # bounce of the whole body: remember the impact speed, give part back
                vc_in = vin[k, 2].mean()
                if hit[k].any() and vc_in < -2.0:
                    impact = min(impact, vc_in)
                if impact < 0 and nv[k, 2].mean() > -0.3:
                    c0 = p[k].mean(0)
                    nv[k, 2] += -body.restitution * e_left * impact
                    nv[k] += np.cross(spin_kick * e_left, p[k] - c0)
                    e_left *= getattr(body, "bounce_decay", 0.45)
                    impact = 0.0
            was = hit
            v = nv
            x = p
        frames.append(x[k].copy())
    return np.array(frames), events


# ------------------------------------------------------------------ surface mesh following the lattice
def rounded_box_mesh(size, res=20, round_r=0.18):
    """Vertices/faces of a rounded box with side `size`, centred at 0 (welded)."""
    h = size / 2
    verts, faces, index = [], [], {}
    g = np.linspace(-h, h, res + 1)

    def vid(p):
        key = tuple(np.round(p, 6))
        if key not in index:
            index[key] = len(verts)
            verts.append(p)
        return index[key]

    for axis in range(3):
        for sign in (-1, 1):
            for i in range(res):
                for j in range(res):
                    quad = []
                    for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
                        p = np.zeros(3)
                        a1, a2 = [ax for ax in range(3) if ax != axis]
                        p[axis] = sign * h
                        p[a1] = g[i + di]
                        p[a2] = g[j + dj]
                        quad.append(vid(p))
                    if (sign > 0) == (axis == 1):
                        quad = quad[::-1]
                    faces.append(quad)
    V = np.array(verts)
    inner = h - round_r * size
    cl = np.clip(V, -inner, inner)
    dv = V - cl
    V = cl + dv / np.maximum(np.linalg.norm(dv, axis=1, keepdims=True), 1e-9) * round_r * size
    return V, faces


def prism_mesh(sides, radius, depth):
    """A regular polygon prism (SIDES experiment, 2026-12-17): the polygon in the x-z plane with one flat face down,
    axis along y (the wheel's axle). Quads only (caps are fans of triangles written as quads with a repeated corner;
    lab3d_blend drops the repeat), so penetration()/vertex_normals() work unchanged."""
    a0 = -math.pi / 2 + math.pi / sides
    ring = [(radius * math.cos(a0 + 2 * math.pi * i / sides), radius * math.sin(a0 + 2 * math.pi * i / sides))
            for i in range(sides)]
    V = [(x, y, z) for y in (-depth / 2, depth / 2) for x, z in ring] + [(0, -depth / 2, 0), (0, depth / 2, 0)]
    F = []
    c0, c1 = 2 * sides, 2 * sides + 1
    for i in range(sides):
        j = (i + 1) % sides
        F.append((i, j, sides + j, sides + i))          # side face (outward)
        F.append((c0, j, i, i))                         # front cap (-y)
        F.append((c1, sides + i, sides + j, sides + j))  # back cap (+y)
    return np.array(V, float), np.array(F, int)


def sphere_mesh(size, res=20):
    V, F = rounded_box_mesh(size, res, 0.0)
    V = V / np.linalg.norm(V, axis=1, keepdims=True) * size / 2
    return V, F


def lattice_weights(body, V):
    """Trilinear weights of rest-shape vertices V in the body's particle lattice (indices into body.x[keep])."""
    n, size = body.n, body.size
    full_index = -np.ones(n ** 3, int)
    full_index[np.where(body.keep)[0]] = np.arange(body.keep.sum())
    centre = body.q[body.keep].mean(0) if False else np.zeros(3)
    off = (body.q.reshape(n, n, n, 3)[0, 0, 0])  # lattice min corner in rest coords
    u = (V - off) / (size / (n - 1))
    u = np.clip(u, 0, n - 1 - 1e-6)
    i0 = np.floor(u).astype(int)
    fr = u - i0
    idx, wts = [], []
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                ii = (i0[:, 0] + dx) * n * n + (i0[:, 1] + dy) * n + (i0[:, 2] + dz)
                w = (fr[:, 0] if dx else 1 - fr[:, 0]) * (fr[:, 1] if dy else 1 - fr[:, 1]) * (fr[:, 2] if dz else 1 - fr[:, 2])
                idx.append(full_index[ii]); wts.append(w)
    idx, wts = np.stack(idx, 1), np.stack(wts, 1)
    bad = idx < 0                     # corner outside a sphere lattice: renormalise over the kept corners
    wts[bad] = 0
    wts /= np.maximum(wts.sum(1, keepdims=True), 1e-9)
    idx[bad] = 0
    return idx, wts


def skin(frames, idx, wts):
    return np.einsum("fvkc,vk->fvc", frames[:, idx], wts)


# ------------------------------------------------------------------ rigid body (impulses), for bouncy/hard objects
def _all_sdf(P, colliders, floor=0.0):
    d = P[:, 2] - floor
    n = np.zeros_like(P)
    n[:, 2] = 1.0
    for c in colliders:
        dc, nc = SDF[c["type"]](P, c)
        m = dc < d
        d = np.where(m, dc, d)
        n[m] = nc[m]
    return d, n


def _rodrigues(w, dt):
    th = np.linalg.norm(w) * dt
    if th < 1e-12:
        return np.eye(3)
    k = w / np.linalg.norm(w)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * K @ K


def features(colliders):
    """Sharp points of the static colliders (spike tips, post rims): tested against the rigid body's own shape, so
    a spike tip can never slip between the body's sample points (a hard cube rests ON the spikes)."""
    out = []
    for c in colliders:
        x, y, z = c["pos"]
        if c["type"] == "cone":
            out.append((x, y, z + c["h"]))
        elif c["type"] == "cyl":
            out += [(x + c["r"] * np.cos(a), y + c["r"] * np.sin(a), z + c["h"]) for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
            out.append((x, y, z + c["h"]))
        elif c["type"] == "box" and c.get("ry"):   # tilted ramp: its top edges, rotated
            hx, hy, hz = (v / 2 for v in c["size"])
            R = _roty(c["ry"])
            for sx in (-hx, hx):
                for ey in np.linspace(-hy, hy, max(2, int(2 * hy / 0.2) + 1)):
                    out.append(tuple(np.asarray(c["pos"], float) + R @ np.array([sx, ey, hz])))
        elif c["type"] == "box":   # top edges (knife edge, gap rims): a hard body must not slip through them
            hx, hy, hz = (v / 2 for v in c["size"])
            for ex in np.linspace(-hx, hx, max(2, int(2 * hx / 0.2) + 1)):
                out += [(x + ex, y - hy, z + hz), (x + ex, y + hy, z + hz)]
            for ey in np.linspace(-hy, hy, max(2, int(2 * hy / 0.2) + 1)):
                out += [(x - hx, y + ey, z + hz), (x + hx, y + ey, z + hz)]
    return np.array(out, float).reshape(-1, 3)


def body_sdf(shape, size, round_frac=0.16):
    h = size / 2
    if shape == "sphere":
        return lambda q: np.linalg.norm(q, axis=1) - h
    r = round_frac * size

    def f(q):
        a = np.abs(q) - (h - r)
        return np.linalg.norm(np.maximum(a, 0), axis=1) + np.minimum(a.max(1), 0) - r
    return f


def rigid_simulate(points, inertia, pos, rot, vel, spin, colliders, seconds, fps=30, sub=20, restitution=0.5,
                   friction=0.5, gravity=1.0, floor=0.0, iters=4, planar=False, sdf=None):
    """Rigid body (mass 1) with surface sample `points` (rest frame, centred). Returns per-frame (R, x) and events."""
    dt = 1.0 / fps / sub
    x = np.asarray(pos, float).copy()
    R = rot_matrix(rot)
    v = np.asarray(vel, float).copy()
    w = np.asarray(spin, float).copy()
    I0inv = np.linalg.inv(inertia)
    poses, events = [], []
    last_hit_t = -1.0
    feat = features(colliders) if sdf is not None else np.zeros((0, 3))
    eps = 1e-4
    for f in range(int(seconds * fps)):
        for s in range(sub):
            t = (f * sub + s) * dt
            v = v + G * gravity * dt
            if planar:   # motion stays in the x-z plane (rolls/bounces down the stairs, not out of the shot)
                v[1] = 0.0
                w[0] = w[2] = 0.0
            x = x + v * dt
            R = _rodrigues(w, dt) @ R
            U, _, Vt = np.linalg.svd(R)
            R = U @ Vt
            P = points @ R.T + x
            d, n = _all_sdf(P, colliders, floor)
            if len(feat):   # spike tips inside the body: contact at the tip, pushing the body out along its surface normal
                q = (feat - x) @ R
                df = sdf(q)
                inside = df < 0
                if inside.any():
                    qi = q[inside]
                    g = np.stack([(sdf(qi + e) - sdf(qi - e)) / (2 * eps) for e in np.eye(3) * eps], 1)
                    g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-9)
                    P = np.vstack([P, feat[inside]])
                    d = np.concatenate([d, df[inside]])
                    n = np.vstack([n, -(g @ R.T)])
            pen = d < 0
            if not pen.any():
                continue
            Iinv = R @ I0inv @ R.T
            idx = np.where(pen)[0]
            wt = -d[idx] + 1e-4                      # one aggregated contact: depth-weighted point and normal
            cp = (P[idx] * wt[:, None]).sum(0) / wt.sum()
            cn = (n[idx] * wt[:, None]).sum(0)
            cn /= max(np.linalg.norm(cn), 1e-9)
            worst = 0.0
            r = cp - x
            vr = v + np.cross(w, r)
            vn = vr @ cn
            if vn < 0:
                e = restitution if vn < -0.6 else 0.0
                rn = np.cross(r, cn)
                k = 1.0 + cn @ np.cross(Iinv @ rn, r)
                j = -(1 + e) * vn / k
                worst = vn
                v = v + j * cn
                w = w + Iinv @ (rn * j)
                vr = v + np.cross(w, r)
                vt = vr - (vr @ cn) * cn             # Coulomb friction (clamped)
                tl = np.linalg.norm(vt)
                if tl > 1e-6:
                    tdir = vt / tl
                    rt = np.cross(r, tdir)
                    kt = 1.0 + tdir @ np.cross(Iinv @ rt, r)
                    jt = -min(tl / kt, friction * j)
                    v = v + jt * tdir
                    w = w + Iinv @ (rt * jt)
            x = x + n[idx[np.argmin(d[idx])]] * (-d[idx].min()) * 0.8   # push out of the deepest overlap
            if worst < -1.5 and t - last_hit_t > 0.12:
                events.append((round(t, 3), [float(u) for u in P[idx].mean(0)], round(-worst, 2)))
                last_hit_t = t
        poses.append((R.copy(), x.copy()))
    return poses, events
