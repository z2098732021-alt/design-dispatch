"""Render a full-height meeting view from a just-generated, reopened studio scene.
Requires Blender background mode. Leaves the original cutaway scene untouched.
"""

from pathlib import Path
import math, json, sys, hashlib
import bpy
from mathutils import Vector

root = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
out = root / "release"


def read(path):
    return json.loads((root / path).read_text(encoding="utf8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


d = read("input.json")
g = read("authoring/geometry.json")
scene = bpy.context.scene
if (
    scene.get("revision") != d["revision"]
    or Path(bpy.data.filepath).resolve() != (out / "studio.blend").resolve()
):
    raise ValueError("Reopen this revision's generated studio model first")
if (out / "interior.blend").exists() or (out / "interior.png").exists():
    raise FileExistsError("New view outputs required")
height = d["height"]
fixtures = g["fixtures"]
table = next((f for f in fixtures if f["kind"] == "meeting_table"), None)
if not table or height < 2400:
    raise ValueError("Meeting table and height of at least 2400 mm required")
for sp in d["spaces"]:
    if len(sp["polygon"]) != 4 or any(
        len(set(axis)) != 2 for axis in zip(*sp["polygon"])
    ):
        raise ValueError("The illustrative interior view requires rectangular rooms")
room = next(r for r in d["spaces"] if r["id"] == table["space_id"])


def bounds(ring):
    X, Y = zip(*ring)
    return min(X), min(Y), max(X), max(Y)


def center(f):
    return (f["x_mm"] + f["width_mm"] / 2, f["y_mm"] + f["depth_mm"] / 2)


def look(ob, target):
    ob.rotation_euler = (
        (Vector(target) - ob.location).to_track_quat("-Z", "Y").to_euler()
    )


def mat(name, color, rough=0.55, metal=0, grain=0, glow=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    tree = m.node_tree
    bs = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    bs.inputs["Base Color"].default_value = (*color, 1)
    bs.inputs["Roughness"].default_value = rough
    bs.inputs["Metallic"].default_value = metal
    if grain:
        node = tree.nodes.new
        link = tree.links.new
        tc = node("ShaderNodeTexCoord")
        mapping = node("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (
            (1, 1, 0.12) if grain == 1 else (1, 1, 1)
        )
        noise = node("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 0.045 if grain == 1 else 0.24
        noise.inputs["Detail"].default_value = 3.0
        ramp = node("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*(v * 0.52 for v in color), 1)
        ramp.color_ramp.elements[1].color = (*(min(1, v * 1.35) for v in color), 1)
        bump = node("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.16
        bump.inputs["Distance"].default_value = 0.75 if grain == 1 else 0.34
        link(tc.outputs["Object"], mapping.inputs["Vector"])
        link(mapping.outputs[0], noise.inputs["Vector"])
        link(noise.outputs["Fac"], ramp.inputs["Fac"])
        link(ramp.outputs["Color"], bs.inputs["Base Color"])
        link(noise.outputs["Fac"], bump.inputs["Height"])
        link(bump.outputs["Normal"], bs.inputs["Normal"])
    if glow:
        bs.inputs["Emission Color"].default_value = (*color, 1)
        bs.inputs["Emission Strength"].default_value = glow
    return m


def solid(name, location, dims, m, bevel=0):
    x, y, z = [v / 2 for v in dims]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(
        [
            (i * x, j * y, k * z)
            for k in (-1, 1)
            for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ],
        [],
        [
            (3, 2, 1, 0),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 0, 4, 7),
        ],
    )
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = location
    mesh.materials.append(m)
    if bevel:
        b = obj.modifiers.new("Soft edge", "BEVEL")
        b.width = min(bevel, min(dims) * 0.4)
        b.segments = 3
    return obj


def area(name, loc, target, width, depth, energy, color):
    light = bpy.data.lights.new(name, "AREA")
    light.shape = "RECTANGLE"
    light.size = width
    light.size_y = depth
    light.energy = energy * 1000000
    light.color = color
    ob = bpy.data.objects.new(name, light)
    scene.collection.objects.link(ob)
    ob.location = loc
    look(ob, target)
    return ob


plaster = mat("Lime plaster", (0.77, 0.73, 0.65), 0.9, grain=2)
felt = mat("Felt warm grey", (0.39, 0.42, 0.36), 0.88, grain=2)
wood = mat("Vertical oak", (0.48, 0.26, 0.119), 0.52, grain=1)
tone = mat("Walnut", (0.21, 0.098, 0.041), 0.47, grain=1)
dark = mat("Powder coated frame", (0.026, 0.041, 0.036), 0.39, 0.25)
fabric = mat("Clay upholstery", (0.42, 0.101, 0.037), 0.85, grain=2)
brass = mat("Aged brass", (0.53, 0.31, 0.084), 0.32, 0.72)
lamp = mat("Opal diffuser", (1, 0.83, 0.61), 0.44, glow=5)
paper = mat("Canvas", (0.91, 0.854, 0.71), 0.86, grain=2)
leaf = mat("Evergreen", (0.022, 0.116, 0.092), 0.74, grain=2)


def material(ob, m):
    ob.data.materials.clear()
    ob.data.materials.append(m)


for ob in list(scene.objects):
    if (
        ob.type == "LIGHT"
        or ob.name.startswith("Section ")
        or ob.name in ("Ground", "Plinth")
    ):
        ob.hide_render = True
    if ob.get("cutaway_note"):
        ob.hide_render = False
        material(ob, plaster)
    if (
        ob.get("fixture")
        and ob.name.endswith((" seat", " back"))
        and "meeting" in ob.name
    ):
        material(ob, fabric)

for item in g["boxes"]:
    ob = bpy.data.objects[item["id"]]
    ob["component_id"] = item["id"]
    ob["source_wall"] = item.get("wall") or ""
    if item.get("kind") == "column":
        material(ob, felt)
x0, y0, x1, y1 = bounds(room["polygon"])
mx, my = center(table)
candidates = []


def valid(eye):
    x, y = eye
    for f in fixtures:
        if (
            f["x_mm"] - 180 < x < f["x_mm"] + f["width_mm"] + 180
            and f["y_mm"] - 180 < y < f["y_mm"] + f["depth_mm"] + 180
        ):
            return False
    return True


def line_free(eye):
    for frac in [i / 16 for i in range(17)]:
        x = mx * frac + eye[0] * (1 - frac)
        y = my * frac + eye[1] * (1 - frac)
        for c in d.get("columns", []):
            u, v, s, t = bounds(c["polygon"])
            if u - 200 < x < s + 200 and v - 200 < y < t + 200:
                return False
        # Camera and line of sight must remain inside the meeting room.
        ring = room["polygon"]
        if (
            sum(
                1
                for a, b in zip(ring, ring[1:] + ring[:1])
                if min(a[1], b[1]) <= y < max(a[1], b[1]) and x < a[0]
            )
            % 2
            != 1
        ):
            return False
    return True


for px, py in (
    (0.18, 0.09),
    (0.81, 0.09),
    (0.09, 0.18),
    (0.09, 0.81),
    (0.18, 0.91),
    (0.81, 0.91),
    (0.91, 0.18),
    (0.91, 0.81),
):
    eye = (x0 + (x1 - x0) * px, y0 + (y1 - y0) * py)
    if valid(eye) and line_free(eye):
        candidates.append((abs(math.dist(eye, (mx, my)) - 3300), eye))
if not candidates:
    raise ValueError(
        "No tested meeting viewpoint. Supply a clear room or omit the perspective."
    )
eye = min(candidates)[1]
# Prefer the side looking back towards the shared partition, to show the open doorway.
internal = [
    w
    for w in d["walls"]
    if not w.get("locked")
    and any(o["wall"] == w["id"] for o in d["openings"])
    and w["a"][0] == w["b"][0]
    and w["a"][0] in (x0, x1)
]
if internal:
    sx = 1 if internal[-1]["a"][0] == x1 else -1
    pick = (x0 + 380 if sx == 1 else x1 - 380, y0 + 370)
    if valid(pick) and line_free(pick):
        eye = pick
X, Y, U, V = bounds([pt for r in d["spaces"] for pt in r["polygon"]])
solid("Ceiling", ((X + U) / 2, (Y + V) / 2, height + 40), (U - X, V - Y, 80), plaster)
# Full-height plaster faces with slim baseboards, excluding the openings.
for b in g["boxes"]:
    if b["kind"] != "wall" or b["z0"] != 0:
        continue
    x, y, u, v = bounds(b["polygon"])
    solid(
        "Skirting " + b["id"],
        ((x + u) / 2, (y + v) / 2, 45),
        (u - x + 14, v - y + 14, 90),
        tone,
        2,
    )

# Use an uninterrupted interior face for an acoustic panel. No window assumptions.
faces = []
for wall in d["walls"]:
    if any(o["wall"] == wall["id"] for o in d["openings"]):
        continue
    (a, b), (c, e) = wall["a"], wall["b"]
    if a == c and a in (x0, x1):
        lo, hi = max(min(b, e), y0), min(max(b, e), y1)
        u, v = a, (lo + hi) / 2
        normal = (1 if a == x0 else -1, 0)
    elif b == e and b in (y0, y1):
        lo, hi = max(min(a, c), x0), min(max(a, c), x1)
        u, v = (lo + hi) / 2, b
        normal = (0, 1 if b == y0 else -1)
    else:
        continue
    if hi - lo < 1550:
        continue
    score = (u - mx) * (mx - eye[0]) + (v - my) * (my - eye[1])
    faces.append((score, u, v, hi - lo, wall["thickness"] / 2, normal))
if faces:
    _, u, v, length, inset, (nx, ny) = max(faces)

    def panel(name, s, z, offset, w, h, t, m, edge=0):
        return solid(
            name,
            (u + nx * (inset + offset) - ny * s, v + ny * (inset + offset) + nx * s, z),
            (t if nx else w, w if nx else t, h),
            m,
            edge,
        )

    count = int((length - 240) // 66)
    for i in range(count):
        panel(
            "Acoustic slat",
            66 * (i - (count - 1) / 2),
            height / 2 + 45,
            8,
            52,
            height - 120,
            16,
            wood,
            3,
        )
    ww = min(length * 0.62, 2380)
    panel("Frame", 0, height * 0.49, 32, ww, 1190, 32, dark, 5)
    panel("Woven artwork", 0, height * 0.49, 51, ww - 42, 1148, 8, paper, 2)

    def relief(name, pts, depth, finish):
        mesh = bpy.data.meshes.new(name)
        verts = [
            (
                u + nx * (inset + depth) - ny * x * ww,
                v + ny * (inset + depth) + nx * x * ww,
                height * 0.49 + y,
            )
            for x, y in pts
        ]
        mesh.from_pydata(verts, [], [tuple(range(len(verts)))])
        ob = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(ob)
        mesh.materials.append(finish)

    relief(
        "Dawn",
        [
            (
                0.14 + math.cos(i * math.tau / 96) * 231 / ww,
                160 + math.sin(i * math.tau / 96) * 231,
            )
            for i in range(96)
        ],
        56,
        fabric,
    )
    for i, finish in enumerate((felt, leaf, tone)):
        relief(
            "Ridge",
            [
                (s / 100, -20 - i * 125 + 122 * math.sin(s * 0.072 + i * 1.36))
                for s in range(-44, 45)
            ]
            + [(0.44, -444), (-0.44, -444)],
            57 + i,
            finish,
        )
    for j in range(7):
        relief(
            "Reed",
            [
                (-0.29 + j * 0.013, -225),
                (-0.288 + j * 0.013, -225),
                (-0.329 + j * 0.013, 115 + j * 35),
                (-0.33 + j * 0.013, 115 + j * 35),
            ],
            61 + j * 0.1,
            brass,
        )
    area(
        "Wall wash",
        (u + nx * 700, v + ny * 700, height - 140),
        (u, v, 1450),
        length * 0.48,
        380,
        135,
        (1, 0.84, 0.64),
    )

for room_data in d["spaces"]:
    x, y, u, v = bounds(room_data["polygon"])
    center_x, center_y = (x + u) / 2, (y + v) / 2
    area(
        "Room bounce",
        (center_x, center_y, height - 120),
        (center_x, center_y, 0),
        (u - x) * 0.80,
        (v - y) * 0.58,
        470,
        (1, 0.96, 0.87),
    )
    for sign in (-1, 1):
        xx, yy = center_x + sign * (u - x) * 0.33, center_y
        solid(
            "Recessed linear", (xx, yy, height - 9), (63, (v - y) * 0.73, 16), lamp, 3
        )
# A brass pendant over the meeting table, aligned with its longer edge.
z = min(2160, height - 330)
along = table["width_mm"] >= table["depth_mm"]
for k in (-1, 1):
    solid(
        "Drop cable",
        (
            mx + (346 * k if along else 0),
            my + (0 if along else 346 * k),
            (height + z) / 2,
        ),
        (5, 5, height - z),
        dark,
    )
solid(
    "Pendant housing",
    (mx, my, z),
    (1050 if along else 70, 70 if along else 1050, 60),
    brass,
    12,
)
solid(
    "Pendant diffuser",
    (mx, my, z - 33),
    (1000 if along else 54, 54 if along else 1000, 12),
    lamp,
    4,
)
area("Table task", (mx, my, z - 48), (mx, my, 700), 930, 300, 100, (1, 0.81, 0.64))
area(
    "Bounce card",
    (eye[0], eye[1], 2020),
    (mx, my, 620),
    1050,
    1350,
    85,
    (0.82, 0.92, 1),
)
# Small bound material books and a pencil have real support on the tabletop.
for i in range(3):
    loc = (mx + (-300 if along else 0), my + (0 if along else -300), 765 + 18 * i)
    ob = solid("Bound sample", loc, (205, 150, 18), [paper, tone, leaf][i], 3)
    ob.rotation_euler.z = 0.08 * i
solid(
    "Pencil",
    (mx + (300 if along else 0), my + (0 if along else 300), 760),
    (174, 8, 8),
    brass,
    2,
)
bpy.ops.object.camera_add(location=(*eye, 1480))
cam = bpy.context.object
cam.name = "Meeting eye level"
cam.data.lens = max(20, min(30, math.dist(eye, (mx, my)) * 0.0067))
cam.data.clip_start = 15
cam.data.clip_end = 120000
look(cam, (mx + (sx * 310 if internal else 0), my, 1030))
scene.camera = cam
scene.cycles.samples = 20
scene.cycles.max_bounces = 5
scene.render.resolution_x = 1440
scene.render.resolution_y = 900
scene.render.resolution_percentage = 100
scene.render.filepath = "//interior.png"
scene.render.image_settings.file_format = "PNG"
scene.world.node_tree.nodes.get("Background").inputs[1].default_value = 0.12
scene.view_settings.exposure = -2.4
scene["view"] = "meeting"
scene["drawing_revision"] = d["revision"]
bpy.ops.wm.save_as_mainfile(filepath=str(out / "interior.blend"))
bpy.ops.render.render(write_still=True)
bpy.ops.wm.open_mainfile(filepath=str(out / "interior.blend"))
scene = bpy.context.scene
boxes = {}
for b in g["boxes"]:
    ob = bpy.data.objects.get(b["id"])
    if not ob or ob.hide_render:
        raise ValueError("Missing full-height wall or column")
    verts = [list(ob.matrix_world @ v.co) for v in ob.data.vertices]
    xyz = [[round(v, 3) for v in pt] for pt in verts]
    if len(xyz) != 2 * len(b["polygon"]) or any(
        math.dist(p, q) > 0.05
        for p, q in zip(
            sorted(xyz),
            sorted([x, y, h] for x, y in b["polygon"] for h in (b["z0"], b["z1"])),
        )
    ):
        raise ValueError("Reopened model geometry differs")
    boxes[b["id"]] = xyz
ids = sorted(
    {o.get("fixture") for o in scene.objects if o.get("fixture") and not o.hide_render}
)
if (
    ids != sorted(f["id"] for f in fixtures)
    or scene.get("revision") != d["revision"]
    or scene.get("view") != "meeting"
):
    raise ValueError("Reopened interior revision or furniture differs")
report = dict(
    revision=scene["revision"],
    fixtures=ids,
    camera=list(scene.camera.location),
    lens=scene.camera.data.lens,
    geometry=boxes,
    image_sha256=sha(out / "interior.png"),
    model_sha256=sha(out / "interior.blend"),
    view="meeting",
    scope="Illustrative lighting, ceiling, feature wall and objects. No added window or photometric claim.",
)
(out / "interior-readback.json").write_text(
    json.dumps(report, allow_nan=False), encoding="utf8"
)
