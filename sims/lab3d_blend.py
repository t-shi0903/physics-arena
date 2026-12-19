"""Blender side of the 3D lab Shorts: builds the scene from a JSON description and renders PNG frames.

Run with the Blender Python module (pip "bpy", Python 3.11):
    python3.11 sims/lab3d_blend.py <scene.json> <frame_start> <frame_end>
scene.json is written by sims/lab3d.py: colliders, the body's surface mesh + its animation (.npz), colours,
camera, lights, output folder. The physics is NOT done here (sims/lab3d_phys.py), Blender only draws it, so the
same segment rendered in two jobs is identical (segments can be rendered in parallel).
"""
import json
import math
import sys

import bpy
import numpy as np


def mat(name, rgb, rough=0.35, metal=0.0, coat=0.0, emit=0.0, trans=0.0, sss=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    if trans:
        b.inputs["Transmission Weight"].default_value = trans
    if sss:
        b.inputs["Subsurface Weight"].default_value = sss
        b.inputs["Subsurface Radius"].default_value = (0.6, 0.3, 0.2)
    if emit:
        b.inputs["Emission Color"].default_value = (*rgb, 1)
        b.inputs["Emission Strength"].default_value = emit
    return m


def look_at(obj, target):
    d = np.asarray(target, float) - np.asarray(obj.location, float)
    yaw = math.atan2(d[1], d[0]) - math.pi / 2
    pitch = math.atan2(d[2], math.hypot(d[0], d[1]))
    obj.rotation_euler = (math.pi / 2 + pitch, 0, yaw)


def add_collider(c, m):
    t = c["type"]
    if t == "cone":
        bpy.ops.mesh.primitive_cone_add(radius1=c["r"], depth=c["h"], vertices=32,
                                        location=(c["pos"][0], c["pos"][1], c["pos"][2] + c["h"] / 2))
    elif t == "box":
        bpy.ops.mesh.primitive_cube_add(size=1, location=c["pos"])
        bpy.context.object.scale = c["size"]
        if c.get("ry") is not None:   # tilted ramp (SIDES): same convention as MuJoCo euler="0 ry 0"; scale applied
            # first, so the bevel is even (on a 4 x 3 x 7 scaled cube the top edge looked wavy)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            bpy.context.object.rotation_euler[1] = math.radians(c["ry"])
        bev = bpy.context.object.modifiers.new("b", "BEVEL")
        bev.width = 0.03
        bev.segments = 2
    elif t == "cyl":
        bpy.ops.mesh.primitive_cylinder_add(radius=c["r"], depth=c["h"], vertices=32,
                                            location=(c["pos"][0], c["pos"][1], c["pos"][2] + c["h"] / 2))
    elif t == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=c["r"], location=c["pos"], segments=32, ring_count=16)
    o = bpy.context.object
    o.data.materials.append(m)
    bpy.ops.object.shade_smooth() if t in ("cone", "cyl", "sphere") else None
    return o


def main(scene_path, f0, f1):
    S = json.load(open(scene_path))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = S.get("fps", 30)
    # studio: a floor that curves up into a back wall (no horizon line), dark gradient world
    st = S["stage"]
    verts, faces = [], []
    W, D, R, Hh = (v * st.get("scale", 1.0) for v in (40.0, 14.0, 6.0, 30.0))   # scale: SIZE camera pull-back
    prof = []
    for i in range(20):
        prof.append((-D + i * (D / 19), 0.0))
    for i in range(1, 16):
        a = i / 15 * math.pi / 2
        prof.append((R * math.sin(a), R - R * math.cos(a)))
    for i in range(1, 6):
        prof.append((R, R + i * (Hh / 5)))
    for j, (y, z) in enumerate(prof):
        for xi in (-W / 2, W / 2):
            verts.append((xi, y + st.get("back", 6.0) * st.get("scale", 1.0) - R, z))
    for j in range(len(prof) - 1):
        a, b = 2 * j, 2 * j + 2
        faces.append((a, a + 1, b + 1, b))
    me = bpy.data.meshes.new("cyc")
    me.from_pydata(verts, [], faces)
    cyc = bpy.data.objects.new("cyc", me)
    sc.collection.objects.link(cyc)
    for p in me.polygons:
        p.use_smooth = True
    cyc.data.materials.append(mat("floor", st["floor"], st.get("floor_rough", 0.55)))
    # colliders
    cm = mat("coll", S["collider_rgb"], S.get("collider_rough", 0.25), S.get("collider_metal", 1.0))
    acc = mat("accent", S.get("accent_rgb", (1.0, 0.62, 0.05)), 0.35, 0.6)    # the press plate: safety yellow, reads as a machine
    # big furniture (the SIDES ramp): light satin grey; a wall-sized steel face mirrored the dark studio = a black slab
    matte = mat("matte", S.get("matte_rgb", (0.62, 0.64, 0.7)), 0.45, 0.0)
    moving = []
    for c in S["colliders"]:
        o = add_collider(c, acc if c.get("accent") else matte if c.get("matte") else cm)
        if c.get("anim_z"):     # moving machine part: its bottom height per frame (lab3d.press_parts)
            moving.append((o, c["anim_z"], o.location.z - c["anim_z"][0]))
    # the body: surface mesh animated by a shape key per frame would be heavy; use a frame-change handler
    data = np.load(S["mesh_npz"])
    V = data["verts"]            # (F, Nv, 3)
    Fc = data["faces"]
    me = bpy.data.meshes.new("body")
    b = S["body"]
    sharp = bool(b.get("sharp"))     # SIDES polygon wheel: hard corners, flat faces (no smoothing / subdivision)
    # quads written with a repeated corner are triangles (lab3d_phys.prism_mesh caps)
    me.from_pydata([tuple(v) for v in V[0]], [], [tuple(dict.fromkeys(int(i) for i in f)) for f in Fc])
    body = bpy.data.objects.new("body", me)
    sc.collection.objects.link(body)
    if sharp:
        nside = sum(1 for p in me.polygons if len(p.vertices) == 4)
        for p in me.polygons:
            p.use_smooth = len(p.vertices) == 4 and nside >= 32    # a many-sided wheel's rim reads round
        bev = body.modifiers.new("bev", "BEVEL")       # a small rounded edge catches the light on every corner
        bev.width, bev.segments = 0.035, 3
        bev.limit_method = "ANGLE"
    else:
        for p in me.polygons:
            p.use_smooth = True
        sm = body.modifiers.new("smooth", "SMOOTH")      # irons out lattice creases in strongly squashed frames
        sm.factor, sm.iterations = 0.6, 4
        sd = body.modifiers.new("sub", "SUBSURF")
        sd.levels = sd.render_levels = 1
    body.data.materials.append(mat("body", b["rgb"], b.get("rough", 0.18), 0.0, b.get("coat", 1.0),
                                   b.get("emit", 0.0), b.get("trans", 0.0), b.get("sss", 0.0)))

    drops = None
    if S.get("drops_npz"):    # finale burst chunks (sims/lab3d_burst.py): same jelly material, no smoothing modifier
        dd = np.load(S["drops_npz"])
        DV = dd["verts"]
        dme = bpy.data.meshes.new("drops")
        dme.from_pydata([tuple(v) for v in DV[0]], [], [tuple(int(i) for i in f) for f in dd["faces"]])
        dob = bpy.data.objects.new("drops", dme)
        sc.collection.objects.link(dob)
        for p in dme.polygons:
            p.use_smooth = True
        dsd = dob.modifiers.new("sub", "SUBSURF")
        dsd.levels = dsd.render_levels = 1
        dob.data.materials.append(body.data.materials[0])
        drops = (dme, DV)

    goo = None
    if S.get("goo_npz"):      # finale melt / sag / flatten (sims/lab3d_burst.simulate_goo): metaballs merge the
        gd = np.load(S["goo_npz"])     # particles into one smooth liquid surface, same jelly material
        GC, d0 = gd["centre"], float(gd["d0"])
        mb = bpy.data.metaballs.new("goo")
        mb.resolution = mb.render_resolution = d0 * 0.32
        mb.threshold = S.get("goo_threshold", 1.4)
        for c in GC[0]:
            e = mb.elements.new()
            e.co = tuple(float(a) for a in c)
            e.radius = d0 * S.get("goo_radius", 2.1)
        gob = bpy.data.objects.new("goo", mb)
        sc.collection.objects.link(gob)
        gob.data.materials.append(body.data.materials[0])
        goo = (mb, GC)

    def set_frame(scene, *_):
        f = min(max(scene.frame_current - 1, 0), len(V) - 1)
        me.vertices.foreach_set("co", V[f].astype(np.float32).ravel())
        me.update()
        if drops:
            drops[0].vertices.foreach_set("co", drops[1][min(f, len(drops[1]) - 1)].astype(np.float32).ravel())
            drops[0].update()
        if goo:
            P = goo[1][min(f, len(goo[1]) - 1)]
            for e, c in zip(goo[0].elements, P):
                e.co = (float(c[0]), float(c[1]), float(c[2]))
        for o, zs, off in moving:
            o.location.z = zs[min(f, len(zs) - 1)] + off

    bpy.app.handlers.frame_change_pre.append(set_frame)
    # camera
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    cam.location = S["camera"]["pos"]
    look_at(cam, S["camera"]["target"])
    cam.data.lens = S["camera"].get("lens", 35)
    sc.camera = cam
    # lights: key, rim (coloured), fill
    for i, L in enumerate(S["lights"]):
        ld = bpy.data.lights.new(f"l{i}", "AREA")
        ld.energy = L["energy"]
        ld.size = L.get("size", 5)
        ld.color = L.get("rgb", (1, 1, 1))
        lo = bpy.data.objects.new(f"l{i}", ld)
        sc.collection.objects.link(lo)
        lo.location = L["pos"]
        look_at(lo, L.get("target", (0, 0, 1)))
    w = bpy.data.worlds.new("w")
    sc.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (*S.get("world_rgb", (0.02, 0.02, 0.03)), 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = S.get("world_strength", 1.0)
    # render settings: Cycles CPU, low samples + denoiser (fast and clean on 4 cores)
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = S.get("samples", 8)
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 4
    sc.cycles.transmission_bounces = 4
    sc.render.resolution_x, sc.render.resolution_y = S.get("res", (720, 1280))
    sc.view_settings.view_transform = S.get("view", "AgX")
    sc.view_settings.look = S.get("look", "AgX - Punchy")
    sc.render.image_settings.file_format = "PNG"
    sc.render.use_motion_blur = S.get("motion_blur", False)
    sc.render.motion_blur_shutter = 0.4
    for f in range(f0, f1 + 1):
        sc.frame_set(f)
        sc.render.filepath = f"{S['out_dir']}/f_{f:04d}.png"
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
