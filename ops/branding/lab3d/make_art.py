"""Channel art for Physics Lab 3D (icon 800x800, banner 2560x1440), rendered with Blender in the videos' look:
glossy jelly cubes, chrome, dark studio with blue/pink rim lights. Text is added afterwards with Pillow.

    python3.11 ops/branding/lab3d/make_art.py icon|banner [out.png]
(needs pip bpy 5.x + numpy + pillow on Python 3.11)
"""
import math
import os
import sys

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PINK = (0.85, 0.02, 0.22)
# the five step colours of the videos' HUD dots (0 % .. 100 %)
STEPS = [(0.02, 0.45, 0.85), (0.10, 0.62, 0.12), (0.90, 0.55, 0.01), (0.92, 0.20, 0.02), PINK]


def mat(name, rgb, rough=0.12, metal=0.0, coat=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    return m


def rounded_cube(cuts=28, p=8.0):
    """Superellipsoid |x|^p+|y|^p+|z|^p=1 (rounded cube, half-size 1) from a subdivided cube (no poles)."""
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    bm.verts.ensure_lookup_table()
    V = np.array([v.co[:] for v in bm.verts])
    F = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    # spread the grid evenly over the rounded surface: direction from the centre, scaled onto the surface
    n = V / np.linalg.norm(V, axis=1, keepdims=True)
    r = (np.abs(n) ** p).sum(axis=1) ** (-1 / p)
    return n * r[:, None], F


def jelly(V, k):
    """Squash a rounded cube by softness k (0 rigid .. 1 puddle): volume-ish preserving, bottom spreads."""
    V = V.copy()
    h = 1.0 - 0.78 * k
    zn = (V[:, 2] + 1) / 2                      # 0 bottom .. 1 top
    w = (1 / math.sqrt(h)) * (1 + 0.55 * k * (1 - zn) ** 2.2)
    V[:, 0] *= w
    V[:, 1] *= w
    V[:, 2] = (V[:, 2] + 1) * h                 # sits on z=0
    return V


def add_mesh(name, V, F, m, loc=(0, 0, 0), scale=1.0, rot_z=0.0):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in V], [], F)
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)     # close the poles of the UV grid
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    for poly in me.polygons:
        poly.use_smooth = True
    sm = o.modifiers.new("smooth", "SMOOTH")
    sm.factor, sm.iterations = 0.5, 6
    sd = o.modifiers.new("sub", "SUBSURF")
    sd.levels = sd.render_levels = 1
    o.data.materials.append(m)
    o.location = loc
    o.scale = (scale,) * 3
    o.rotation_euler = (0, 0, rot_z)
    return o


def look_at(obj, target):
    d = np.asarray(target, float) - np.asarray(obj.location, float)
    yaw = math.atan2(d[1], d[0]) - math.pi / 2
    pitch = math.atan2(d[2], math.hypot(d[0], d[1]))
    obj.rotation_euler = (math.pi / 2 + pitch, 0, yaw)


def studio(floor_rgb=(0.025, 0.028, 0.04)):
    sc = bpy.context.scene
    # floor curving up into a back wall (no horizon), as in the videos
    verts, faces, prof = [], [], []
    W, D, R, Hh, back = 240.0, 40.0, 8.0, 200.0, 6.0
    for i in range(20):
        prof.append((-D + i * (D / 19), 0.0))
    for i in range(1, 16):
        a = i / 15 * math.pi / 2
        prof.append((R * math.sin(a), R - R * math.cos(a)))
    for i in range(1, 6):
        prof.append((R, R + i * (Hh / 5)))
    for y, z in prof:
        for x in (-W / 2, W / 2):
            verts.append((x, y + back - R, z))
    for j in range(len(prof) - 1):
        a, b = 2 * j, 2 * j + 2
        faces.append((a, a + 1, b + 1, b))
    me = bpy.data.meshes.new("cyc")
    me.from_pydata(verts, [], faces)
    o = bpy.data.objects.new("cyc", me)
    sc.collection.objects.link(o)
    for p in me.polygons:
        p.use_smooth = True
    o.data.materials.append(mat("floor", floor_rgb, 0.5, 0.0, 0.0))
    w = bpy.data.worlds.new("w")
    sc.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.01, 0.012, 0.02, 1)


def light(pos, target, energy, rgb=(1, 1, 1), size=5):
    ld = bpy.data.lights.new("l", "AREA")
    ld.energy, ld.size, ld.color = energy, size, rgb
    lo = bpy.data.objects.new("l", ld)
    bpy.context.scene.collection.objects.link(lo)
    lo.location = pos
    look_at(lo, target)


def camera(pos, target, lens):
    sc = bpy.context.scene
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    cam.location = pos
    look_at(cam, target)
    cam.data.lens = lens
    sc.camera = cam


def spike(x, y, r=0.32, h=1.3, m=None):
    bpy.ops.mesh.primitive_cone_add(radius1=r, depth=h, vertices=48, location=(x, y, h / 2))
    o = bpy.context.object
    o.data.materials.append(m)
    bpy.ops.object.shade_smooth()


def render(out, res, samples):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Punchy"
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)


def icon(out):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    studio()
    chrome = mat("chrome", (0.9, 0.9, 0.95), 0.08, 1.0, 0.0)
    V, F = rounded_cube()
    # a jelly cube squashed by a chrome ball pressing into its top
    J = jelly(V, 0.30)
    br, bx, by = 0.82, 0.0, 0.0
    top = J[:, 2].max()
    bz = top + br - 0.55                                  # ball sinks 0.55 into the jelly
    d = np.hypot(J[:, 0] - bx, J[:, 1] - by)
    inside = d < br
    surf = bz - np.sqrt(np.clip(br ** 2 - d ** 2, 0, None))
    # dent + a soft rim that bulges up around it
    J[:, 2] = np.where(inside & (J[:, 2] > surf), surf, J[:, 2])
    rim = (d >= br) & (J[:, 2] > top * 0.6)
    J[:, 2] += np.where(rim, 0.10 * np.exp(-((d - br) / 0.35) ** 2), 0)
    add_mesh("jelly", J, F, mat("jelly", PINK, 0.08), rot_z=math.radians(28))
    bpy.ops.mesh.primitive_uv_sphere_add(radius=br, location=(bx, by, bz), segments=64, ring_count=32)
    bpy.context.object.data.materials.append(chrome)
    bpy.ops.object.shade_smooth()
    camera((0, -7.2, 3.6), (0, 0, 1.05), 62)
    light((-5, -1, 4), (0, 0, 1), 900, (0.3, 0.55, 1.0), 3)      # blue rim left
    light((5, 0, 4), (0, 0, 1), 900, (1.0, 0.3, 0.75), 3)        # pink rim right
    light((1.5, -5, 6), (0, 0, 1), 260, (1, 1, 1), 2.5)          # small key: crisp highlight
    light((0, 2, 9), (0, 0, 1), 400, (1, 1, 1), 4)               # top light for the chrome ball
    render(out, (800, 800), 128)


def banner(out):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    studio()
    chrome = mat("chrome", (0.9, 0.9, 0.95), 0.08, 1.0, 0.0)
    V, F = rounded_cube()
    ks = [k * 0.92 for k in (0, .25, .5, .75, 1.0)]
    shapes = [jelly(V, k) for k in ks]
    sc_ = 0.78
    half = [sc_ * np.abs(J[:, :2]).max() * 1.05 for J in shapes]     # rotated footprint, roughly
    gap = 0.75
    xs = np.cumsum([0] + [half[i] + half[i + 1] + gap for i in range(4)])
    xs -= (xs[0] - half[0] + xs[-1] + half[-1]) / 2                    # centre the row
    for i, (x, J, c) in enumerate(zip(xs, shapes, STEPS)):
        add_mesh(f"j{i}", J, F, mat(f"m{i}", c, 0.08), loc=(x, 0, 0), scale=sc_, rot_z=math.radians(18))
    # cubes in the lower part of the 1546x423 safe band (all devices); the title goes above them (finish.py)
    camera((0, -47.0, 8.4), (0, 0, 1.75), 50)
    light((-10, -5, 6), (0, 0, 1), 2600, (0.3, 0.55, 1.0), 10)
    light((10, -5, 6), (0, 0, 1), 2600, (1.0, 0.3, 0.75), 10)
    light((1, -8, 8), (0, 0, 1), 500, (1, 1, 1), 4)
    light((0, 4, 9), (0, 0, 1), 500, (1, 1, 1), 8)
    # where each cube's base centre lands in the picture, for the % labels (finish.py)
    import json
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = 2560, 1440
    bpy.context.view_layer.update()
    pts = [world_to_camera_view(sc, sc.camera, Vector((x, -1.4, 0))) for x in xs]
    json.dump([[p.x * 2560, (1 - p.y) * 1440] for p in pts], open(out + ".json", "w"))
    if not os.environ.get("NO_RENDER"):
        render(out, (2560, 1440), 48)


if __name__ == "__main__":
    what = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, f"{what}_raw.png")
    {"icon": icon, "banner": banner}[what](out)
