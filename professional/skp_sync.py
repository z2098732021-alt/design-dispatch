"""SketchUp C API object exchange for axis-aligned interior walls, doors and columns.

All writes are to new paths. Stable DesignDispatch attributes are authoritative;
group names are a recovery marker. Geometry is read from the saved SKP, not JSON.
"""

from __future__ import annotations

import ctypes as c
import hashlib
import json
import math
import os
from pathlib import Path

DLL = Path(
    os.environ.get("DD_SKETCHUP_API")
    or r"C:\Program Files\SketchUp\SketchUp 2027\SketchUp\SketchUpAPI.dll"
)
NS = b"DesignDispatch45"
PREFIX = "DD45|"
MM_PER_INCH = 25.4


class Api:
    def __init__(self, dll=DLL):
        self.path = Path(dll).resolve(strict=True)
        self.dir_handle = None
        self.su = None
        self.ref = c.c_void_p
        self.ptr = c.byref
        self.sz = c.c_size_t

    def __enter__(self):
        self.dir_handle = os.add_dll_directory(str(self.path.parent))
        self.su = c.CDLL(str(self.path))
        for n in ("GroupToDrawingElement", "GroupToEntity"):
            getattr(self.su, "SU" + n).restype = self.ref
        self.su.SUInitialize()
        return self

    def __exit__(self, *_):
        self.su.SUTerminate()
        self.dir_handle.close()

    def call(self, name, *args):
        rc = getattr(self.su, "SU" + name)(*args)
        if rc:
            raise RuntimeError(f"SU{name} returned {rc}")

    def string(self, func, obj):
        s = self.ref()
        self.call("StringCreate", self.ptr(s))
        try:
            self.call(func, obj, self.ptr(s))
            n = self.sz()
            self.call("StringGetUTF8Length", s, self.ptr(n))
            buf = c.create_string_buffer(n.value + 1)
            written = self.sz()
            self.call("StringGetUTF8", s, len(buf), buf, self.ptr(written))
            return buf.value.decode("utf-8")
        finally:
            self.call("StringRelease", self.ptr(s))

    def groups(self, model):
        root = self.ref()
        self.call("ModelGetEntities", model, self.ptr(root))
        n = self.sz()
        self.call("EntitiesGetNumGroups", root, self.ptr(n))
        arr = (self.ref * n.value)()
        if n.value:
            self.call("EntitiesGetGroups", root, n, arr, self.ptr(n))
        return root, [self.ref(x) for x in arr]

    def attribute(self, group, key):
        ent = self.ref(self.su.SUGroupToEntity(group))
        ad = self.ref()
        if (
            self.su.SUEntityGetAttributeDictionary(ent, NS, self.ptr(ad))
            or not ad.value
        ):
            return None
        tv = self.ref()
        self.call("TypedValueCreate", self.ptr(tv))
        try:
            if self.su.SUAttributeDictionaryGetValue(ad, key.encode(), self.ptr(tv)):
                return None
            return self.string("TypedValueGetString", tv)
        finally:
            self.call("TypedValueRelease", self.ptr(tv))

    def set_attrs(self, group, attrs):
        ad = self.ref()
        self.call("AttributeDictionaryCreate", self.ptr(ad), NS)
        for key, value in attrs.items():
            tv = self.ref()
            self.call("TypedValueCreate", self.ptr(tv))
            try:
                self.call("TypedValueSetString", tv, str(value).encode("utf-8"))
                self.call("AttributeDictionarySetValue", ad, key.encode(), tv)
            finally:
                self.call("TypedValueRelease", self.ptr(tv))
        ent = self.ref(self.su.SUGroupToEntity(group))
        self.call("EntityAddAttributeDictionary", ent, ad)

    def local_geometry(self, group):
        # Group transforms are editable. The box pieces within that group are not.
        faces = sorted(
            [round(v, 3) for v in bounds] for bounds in self.face_bounds_mm(group)
        )
        return hashlib.sha256(json.dumps(faces).encode()).hexdigest()

    def stamp(self, model, token):
        if not token:
            return
        for group in self.groups(model)[1]:
            if not self.attribute(group, "id"):
                continue
            ent = self.ref(self.su.SUGroupToEntity(group))
            ad = self.ref()
            self.call("EntityGetAttributeDictionary", ent, NS, self.ptr(ad))
            tv = self.ref()
            self.call("TypedValueCreate", self.ptr(tv))
            try:
                self.call("TypedValueSetString", tv, token.encode("utf8"))
                self.call("AttributeDictionarySetValue", ad, b"sync_base", tv)
                self.call(
                    "TypedValueSetString", tv, self.local_geometry(group).encode()
                )
                self.call("AttributeDictionarySetValue", ad, b"geometry", tv)
            finally:
                self.call("TypedValueRelease", self.ptr(tv))

    def bounds_mm(self, group):
        de = self.ref(self.su.SUGroupToDrawingElement(group))
        b = (c.c_double * 6)()
        self.call("DrawingElementGetBoundingBox", de, self.ptr(b))
        return [round(x * MM_PER_INCH, 5) for x in b]

    def material_name(self, group):
        de = self.ref(self.su.SUGroupToDrawingElement(group))
        mat = self.ref()
        if self.su.SUDrawingElementGetMaterial(de, self.ptr(mat)) or not mat.value:
            return None
        return self.string("MaterialGetName", mat)

    def camera_state(self, model):
        cam = self.ref()
        self.call("ModelGetCamera", model, self.ptr(cam))
        eye = (c.c_double * 3)()
        target = (c.c_double * 3)()
        up = (c.c_double * 3)()
        self.call(
            "CameraGetOrientation", cam, self.ptr(eye), self.ptr(target), self.ptr(up)
        )
        return [list(eye), list(target), list(up)]

    def face_bounds_mm(self, group):
        ent = self.ref()
        self.call("GroupGetEntities", group, self.ptr(ent))
        n = self.sz()
        self.call("EntitiesGetNumFaces", ent, self.ptr(n))
        if not n.value:
            return []
        arr = (self.ref * n.value)()
        self.call("EntitiesGetFaces", ent, n, arr, self.ptr(n))
        out = []
        for raw in arr:
            face = self.ref(raw)
            count = self.sz()
            self.call("FaceGetNumVertices", face, self.ptr(count))
            vertices = (self.ref * count.value)()
            self.call("FaceGetVertices", face, count, vertices, self.ptr(count))
            points = []
            for vertex in vertices:
                pos = (c.c_double * 3)()
                self.call("VertexGetPosition", self.ref(vertex), self.ptr(pos))
                points.append([v * MM_PER_INCH for v in pos])
            out.append(
                [min(p[i] for p in points) for i in range(3)]
                + [max(p[i] for p in points) for i in range(3)]
            )
        return out

    def material(self, model, name, cache):
        if not name:
            return None
        if name in cache:
            return cache[name]
        count = self.sz()
        self.call("ModelGetNumMaterials", model, self.ptr(count))
        if count.value:
            arr = (self.ref * count.value)()
            self.call("ModelGetMaterials", model, count, arr, self.ptr(count))
            for value in arr:
                candidate = self.ref(value)
                if self.string("MaterialGetName", candidate) == name:
                    cache[name] = candidate
                    return candidate
        mat = self.ref()
        self.call("MaterialCreate", self.ptr(mat))
        self.call("MaterialSetName", mat, str(name).encode("utf-8"))
        self.call("ModelAddMaterials", model, 1, self.ptr(mat))
        cache[name] = mat
        return mat

    def group(self, root, name, attrs, material=None):
        g = self.ref()
        self.call("GroupCreate", self.ptr(g))
        self.call("EntitiesAddGroup", root, g)
        self.call("GroupSetName", g, name.encode("utf-8"))
        if attrs:
            self.set_attrs(g, attrs)
        if material:
            de = self.ref(self.su.SUGroupToDrawingElement(g))
            self.call("DrawingElementSetMaterial", de, material)
        return g

    def box(self, group, x0, y0, z0, x1, y1, z1):
        if min(x1 - x0, y1 - y0, z1 - z0) <= 0:
            raise ValueError("box has zero dimension")
        vertices = [
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y1, z0),
            (x0, y1, z0),
            (x0, y0, z1),
            (x1, y0, z1),
            (x1, y1, z1),
            (x0, y1, z1),
        ]
        faces = [
            (3, 2, 1, 0),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 0, 4, 7),
        ]
        ent = self.ref()
        self.call("GroupGetEntities", group, self.ptr(ent))
        geo = self.ref()
        self.call("GeometryInputCreate", self.ptr(geo))
        try:
            values = (c.c_double * 24)(
                *(v / MM_PER_INCH for xyz in vertices for v in xyz)
            )
            self.call("GeometryInputSetVertices", geo, 8, values)
            for indices in faces:
                loop = self.ref()
                self.call("LoopInputCreate", self.ptr(loop))
                for i in indices:
                    self.call("LoopInputAddVertexIndex", loop, i)
                idx = self.sz()
                self.call("GeometryInputAddFace", geo, self.ptr(loop), self.ptr(idx))
            self.call("EntitiesFill", ent, geo, True)
        finally:
            self.call("GeometryInputRelease", self.ptr(geo))


def _wall_axis(w):
    a, b = w["a"], w["b"]
    if abs(a[1] - b[1]) < 1e-6 and a[0] != b[0]:
        return "x", 1 if b[0] > a[0] else -1, abs(b[0] - a[0])
    if abs(a[0] - b[0]) < 1e-6 and a[1] != b[1]:
        return "y", 1 if b[1] > a[1] else -1, abs(b[1] - a[1])
    raise ValueError(f"wall {w.get('id')} must be axis aligned")


def _wall_piece(api, group, w, t0, t1, z0, z1):
    axis, sign, _ = _wall_axis(w)
    a = w["a"]
    half = float(w["thickness"]) / 2
    if axis == "x":
        xs = sorted((a[0] + sign * t0, a[0] + sign * t1))
        api.box(group, xs[0], a[1] - half, z0, xs[1], a[1] + half, z1)
    else:
        ys = sorted((a[1] + sign * t0, a[1] + sign * t1))
        api.box(group, a[0] - half, ys[0], z0, a[0] + half, ys[1], z1)


def write_synthetic(doc, dest, *, dll=DLL, extra_group=True):
    """Create a new model from a document; never overwrites a path."""
    dest = Path(dest).resolve()
    if dest.exists():
        raise FileExistsError(dest)
    if doc.get("units") != "mm":
        raise ValueError("requires units=mm")
    walls = doc.get("walls", [])
    opens = doc.get("openings", [])
    cols = doc.get("columns", [])
    identities = [
        (kind, str(obj["id"]))
        for kind, seq in (("wall", walls), ("opening", opens), ("column", cols))
        for obj in seq
    ]
    if len(identities) != len(set(identities)):
        raise ValueError("duplicate input IDs")
    wm = {w["id"]: w for w in walls}
    for o in opens:
        if o.get("wall") not in wm:
            raise ValueError(f"opening {o['id']} has missing wall")
        _, _, length = _wall_axis(wm[o["wall"]])
        if float(o["offset"]) < 0 or float(o["offset"]) + float(o["width"]) > length:
            raise ValueError("opening outside wall")
    if not dest.parent.is_dir():
        raise FileNotFoundError(dest.parent)
    with Api(dll) as api:
        model = api.ref()
        try:
            api.call("ModelCreate", api.ptr(model))
            root = api.ref()
            api.call("ModelGetEntities", model, api.ptr(root))
            materials = {}
            for w in walls:
                axis, sign, length = _wall_axis(w)
                height = float(w.get("height", doc.get("height", 3000)))
                mat = api.material(model, w.get("material"), materials)
                g = api.group(
                    root,
                    f"{PREFIX}wall|{w['id']}",
                    {"kind": "wall", "id": w["id"], "axis": axis, "direction": sign},
                    mat,
                )
                holes = sorted(
                    (
                        float(o["offset"]),
                        float(o["offset"]) + float(o["width"]),
                        float(o.get("height", 2100)),
                    )
                    for o in opens
                    if o["wall"] == w["id"]
                )
                cursor = 0.0
                for lo, hi, door_height in holes:
                    if lo < cursor:
                        raise ValueError(f"overlapping openings on wall {w['id']}")
                    if lo > cursor:
                        _wall_piece(api, g, w, cursor, lo, 0, height)
                    if height > door_height:
                        _wall_piece(api, g, w, lo, hi, door_height, height)
                    cursor = hi
                if cursor < length:
                    _wall_piece(api, g, w, cursor, length, 0, height)
            for o in opens:
                w = wm[o["wall"]]
                axis, _, _ = _wall_axis(w)
                mat = api.material(model, o.get("material"), materials)
                g = api.group(
                    root,
                    f"{PREFIX}opening|{o['id']}",
                    {"kind": "opening", "id": o["id"], "wall": o["wall"]},
                    mat,
                )
                # A thin editable door leaf occupies the declared clear opening.
                x, y = w["a"]
                direction = _wall_axis(w)[1]
                lo = float(o["offset"])
                hi = lo + float(o["width"])
                h = float(o.get("height", 2100))
                if axis == "x":
                    a, b = sorted((x + direction * lo, x + direction * hi))
                    api.box(g, a, y - 20, 0, b, y + 20, h)
                else:
                    a, b = sorted((y + direction * lo, y + direction * hi))
                    api.box(g, x - 20, a, 0, x + 20, b, h)
            for col in cols:
                if "polygon" in col:
                    ring = [tuple(p) for p in col["polygon"]]
                    if ring[0] == ring[-1]:
                        ring.pop()
                    xs, ys = zip(*ring)
                    x, y = min(xs), min(ys)
                    ww, dd = max(xs) - x, max(ys) - y
                    if (
                        len(ring) != 4
                        or len(set(ring)) != 4
                        or len(set(xs)) != 2
                        or len(set(ys)) != 2
                        or any(
                            a[0] != b[0] and a[1] != b[1]
                            for a, b in zip(ring, ring[1:] + ring[:1])
                        )
                    ):
                        raise ValueError("Rectangular column required")
                else:
                    x = float(col.get("x_mm", col.get("x")))
                    y = float(col.get("y_mm", col.get("y")))
                    ww = float(col.get("width_mm", col.get("w")))
                    dd = float(col.get("depth_mm", col.get("h")))
                h = float(col.get("height", doc.get("height", 3000)))
                mat = api.material(model, col.get("material"), materials)
                g = api.group(
                    root,
                    f"{PREFIX}column|{col['id']}",
                    {"kind": "column", "id": col["id"]},
                    mat,
                )
                api.box(g, x, y, 0, x + ww, y + dd, h)
            api.stamp(model, doc.get("_sync_base"))
            if extra_group:
                g = api.group(root, "USER_NOTE_UNTRACKED", {}, None)
                api.box(g, -500, -500, 0, -400, -400, 100)
            api.call("ModelSaveToFile", model, str(dest).encode("utf-8"))
        finally:
            if model:
                api.call("ModelRelease", api.ptr(model))
    return read_skp(
        dest,
        dll=dll,
        expected_ids={
            kind: [ident for k, ident in identities if k == kind]
            for kind in ("wall", "opening", "column")
        },
    )


def _model_snapshot(api, model):
    root, groups = api.groups(model)
    return groups, {}


def read_skp(path, *, dll=DLL, expected_ids=None):
    """Read persisted SKP group identity and measured geometry; never mutates it."""
    path = Path(path).resolve(strict=True)
    stamps = set()
    raw = {"wall": {}, "opening": {}, "column": {}}
    diag = {
        "unmarked_groups": [],
        "name_attribute_conflicts": [],
        "duplicate_ids": [],
        "missing_ids": [],
        "geometry_warnings": [],
        "group_count": 0,
    }
    with Api(dll) as api:
        model = api.ref()
        try:
            api.call("ModelCreateFromFile", api.ptr(model), str(path).encode("utf-8"))
            groups, _ = _model_snapshot(api, model)
            diag["group_count"] = len(groups)
            for group in groups:
                name = api.string("GroupGetName", group)
                parts = name.split("|", 2) if name.startswith(PREFIX) else []
                attr_kind = api.attribute(group, "kind")
                attr_id = api.attribute(group, "id")
                if attr_kind and attr_id:
                    kind, ident = attr_kind, attr_id
                    if len(parts) == 3 and (parts[1], parts[2]) != (kind, ident):
                        diag["name_attribute_conflicts"].append(
                            {"name": name, "attribute_id": ident, "kind": kind}
                        )
                        continue
                    marker = "attribute"
                elif len(parts) == 3:
                    kind, ident = parts[1], parts[2]
                    marker = "name_recovery"
                else:
                    diag["unmarked_groups"].append(
                        {"name": name, "bounds_mm": api.bounds_mm(group)}
                    )
                    continue
                if kind not in raw or not ident:
                    diag["geometry_warnings"].append(f"unknown marker {name}")
                    continue
                if ident in raw[kind]:
                    diag["duplicate_ids"].append({"kind": kind, "id": ident})
                    raw[kind][ident] = None
                    continue
                origin = api.attribute(group, "sync_base")
                if origin and api.attribute(group, "geometry") != api.local_geometry(
                    group
                ):
                    diag["geometry_warnings"].append("Modified group contents " + ident)
                stamps.add(origin)
                b = api.bounds_mm(group)
                mat = api.material_name(group)
                t = (c.c_double * 16)()
                api.call("GroupGetTransform", group, api.ptr(t))
                if (
                    abs(b[2]) > 0.01
                    or any(abs(t[i]) > 1e-7 for i in (1, 2, 3, 4, 6, 7, 8, 9, 11))
                    or min(t[i] for i in (0, 5, 10, 15)) <= 0
                ):
                    diag["geometry_warnings"].append(
                        f"unsupported transform or level {ident}"
                    )
                raw[kind][ident] = {
                    "id": ident,
                    "bounds_mm": b,
                    "material": mat,
                    "marker_source": marker,
                    "name": name,
                }
                if kind == "wall":
                    raw[kind][ident]["axis"] = api.attribute(group, "axis")
                    raw[kind][ident]["direction"] = api.attribute(group, "direction")
                if kind == "opening":
                    raw[kind][ident]["wall"] = api.attribute(group, "wall")
        finally:
            if model:
                api.call("ModelRelease", api.ptr(model))
    walls = {}
    opens = {}
    columns = {}
    for ident, r in raw["wall"].items():
        if not r:
            continue
        x0, y0, z0, x1, y1, z1 = r["bounds_mm"]
        axis = (
            r["axis"]
            if r["axis"] in ("x", "y")
            else ("x" if x1 - x0 >= y1 - y0 else "y")
        )
        sign = -1 if r["direction"] == "-1" else 1
        if axis == "x":
            a, b = (
                ([x0, (y0 + y1) / 2], [x1, (y0 + y1) / 2])
                if sign > 0
                else ([x1, (y0 + y1) / 2], [x0, (y0 + y1) / 2])
            )
            thickness = y1 - y0
        else:
            a, b = (
                ([(x0 + x1) / 2, y0], [(x0 + x1) / 2, y1])
                if sign > 0
                else ([(x0 + x1) / 2, y1], [(x0 + x1) / 2, y0])
            )
            thickness = x1 - x0
        walls[ident] = {
            "id": ident,
            "a": a,
            "b": b,
            "thickness": round(thickness, 3),
            "height": round(z1 - z0, 3),
            "material": r["material"],
            "marker_source": r["marker_source"],
        }
        if thickness <= 0 or abs(a[0] - b[0]) + abs(a[1] - b[1]) < 1:
            diag["geometry_warnings"].append(f"degenerate wall {ident}")
    for ident, r in raw["opening"].items():
        if not r:
            continue
        wall = walls.get(r["wall"])
        if not wall:
            diag["geometry_warnings"].append(
                f"opening {ident} has missing/conflicted wall {r['wall']}"
            )
            continue
        x0, y0, z0, x1, y1, z1 = r["bounds_mm"]
        axis = "x" if wall["a"][1] == wall["b"][1] else "y"
        sign = (
            1
            if wall["b"][0 if axis == "x" else 1] > wall["a"][0 if axis == "x" else 1]
            else -1
        )
        center = (y0 + y1) / 2 if axis == "x" else (x0 + x1) / 2
        if abs(center - wall["a"][1 if axis == "x" else 0]) > 0.01:
            diag["geometry_warnings"].append(f"detached door {ident}")
        low = x0 if axis == "x" else y0
        high = x1 if axis == "x" else y1
        start = low if sign > 0 else high
        offset = (start - wall["a"][0 if axis == "x" else 1]) * sign
        width = high - low
        opens[ident] = {
            "id": ident,
            "wall": r["wall"],
            "offset": round(offset, 3),
            "width": round(width, 3),
            "height": round(z1 - z0, 3),
            "material": r["material"],
            "marker_source": r["marker_source"],
        }
        length = math.dist(wall["a"], wall["b"])
        if offset < -1 or offset + width > length + 1:
            diag["geometry_warnings"].append(
                f"opening {ident} outside wall {r['wall']}"
            )
    for ident, r in raw["column"].items():
        if not r:
            continue
        x0, y0, z0, x1, y1, z1 = r["bounds_mm"]
        columns[ident] = {
            "id": ident,
            "x_mm": x0,
            "y_mm": y0,
            "width_mm": round(x1 - x0, 3),
            "depth_mm": round(y1 - y0, 3),
            "height": round(z1 - z0, 3),
            "material": r["material"],
            "marker_source": r["marker_source"],
        }
    if expected_ids:
        for kind, ids in expected_ids.items():
            have = {"wall": walls, "opening": opens, "column": columns}.get(kind, {})
            diag["missing_ids"] += [
                {"kind": kind, "id": str(i)} for i in ids if str(i) not in have
            ]
    diag["status"] = (
        "conflict"
        if any(
            diag[k]
            for k in (
                "name_attribute_conflicts",
                "duplicate_ids",
                "missing_ids",
                "geometry_warnings",
            )
        )
        else "ok"
    )
    return {
        "walls": walls,
        "openings": opens,
        "columns": columns,
        "diagnostics": diag,
        "sync_base": next(iter(stamps)) if len(stamps) == 1 else None,
        "units": "mm",
    }


def save_copy(source, dest, *, dll=DLL):
    """Save a manually amended model to a new path; compare group and note counts."""
    source = Path(source).resolve(strict=True)
    dest = Path(dest).resolve()
    if source == dest or dest.exists():
        raise FileExistsError(dest)
    before = read_skp(source, dll=dll)
    with Api(dll) as api:
        model = api.ref()
        try:
            api.call("ModelCreateFromFile", api.ptr(model), str(source).encode("utf-8"))
            api.call("ModelSaveToFile", model, str(dest).encode("utf-8"))
        finally:
            if model:
                api.call("ModelRelease", api.ptr(model))
    after = read_skp(
        dest,
        dll=dll,
        expected_ids={
            "wall": list(before["walls"]),
            "opening": list(before["openings"]),
            "column": list(before["columns"]),
        },
    )
    d = after["diagnostics"]
    d["preservation_check"] = {
        "group_count_equal": before["diagnostics"]["group_count"] == d["group_count"],
        "unmarked_groups_equal": before["diagnostics"]["unmarked_groups"]
        == d["unmarked_groups"],
    }
    if not all(d["preservation_check"].values()):
        d["status"] = "conflict"
    return after


def _validate_merge_spec(wall_id, wall, openings):
    if wall.get("id", wall_id) != wall_id:
        raise ValueError("wall ID change is unsupported")
    axis, sign, length = _wall_axis(wall)
    thickness = float(wall["thickness"])
    height = float(wall["height"])
    coords = [*wall["a"], *wall["b"], thickness, height]
    if (
        not all(math.isfinite(float(v)) for v in coords)
        or length <= 1
        or thickness <= 1
        or height <= 1
    ):
        raise ValueError("invalid wall dimensions")
    spans = []
    for ident, o in openings.items():
        if o.get("id", ident) != ident or o.get("wall") != wall_id:
            raise ValueError(f"opening {ident} identity/wall mismatch")
        off = float(o["offset"])
        width = float(o["width"])
        dh = float(o["height"])
        if (
            not all(math.isfinite(v) for v in (off, width, dh))
            or off < 0
            or width <= 1
            or off + width > length
            or dh <= 1
            or dh >= height
        ):
            raise ValueError(f"opening {ident} outside wall or lacks lintel")
        spans.append((off, off + width, ident))
    spans.sort()
    for a, b in zip(spans, spans[1:]):
        if b[0] < a[1] - 1e-6:
            raise ValueError("overlapping door openings")
    return axis, sign, length, spans


def _add_merged_wall(api, model, root, wall_id, wall, openings, materials):
    _, _, length, spans = _validate_merge_spec(wall_id, wall, openings)
    axis, sign, _ = _wall_axis(wall)
    material = api.material(model, wall.get("material"), materials)
    group = api.group(
        root,
        f"{PREFIX}wall|{wall_id}",
        {"kind": "wall", "id": wall_id, "axis": axis, "direction": sign},
        material,
    )
    cursor = 0.0
    height = float(wall["height"])
    for lo, hi, ident in spans:
        if lo > cursor:
            _wall_piece(api, group, wall, cursor, lo, 0, height)
        _wall_piece(api, group, wall, lo, hi, float(openings[ident]["height"]), height)
        cursor = hi
    if cursor < length:
        _wall_piece(api, group, wall, cursor, length, 0, height)
    return group


def _add_merged_opening(api, model, root, ident, o, wall, materials):
    axis, sign, _ = _wall_axis(wall)
    material = api.material(model, o.get("material"), materials)
    group = api.group(
        root,
        f"{PREFIX}opening|{ident}",
        {"kind": "opening", "id": ident, "wall": o["wall"]},
        material,
    )
    x, y = wall["a"]
    lo = float(o["offset"])
    hi = lo + float(o["width"])
    h = float(o["height"])
    if axis == "x":
        a, b = sorted((x + sign * lo, x + sign * hi))
        api.box(group, a, y - 20, 0, b, y + 20, h)
    else:
        a, b = sorted((y + sign * lo, y + sign * hi))
        api.box(group, x - 20, a, 0, x + 20, b, h)
    return group


def _void_clear(api, group, wall, openings):
    """For newly generated axis-aligned wall faces, verify the entire door prism is empty."""
    axis, sign, _ = _wall_axis(wall)
    start = wall["a"][0 if axis == "x" else 1]
    faces = api.face_bounds_mm(group)
    if not faces:
        return False
    coord = 0 if axis == "x" else 1
    for o in openings.values():
        p, q = sorted(
            (
                start + sign * float(o["offset"]),
                start + sign * (float(o["offset"]) + float(o["width"])),
            )
        )
        h = float(o["height"])
        for b in faces:
            # Face intervals must not enter the open width below the lintel.
            if (
                min(b[coord + 3], q - 1) > max(b[coord], p + 1) + 1e-5
                and min(b[5], h - 1) > max(b[2], 1) + 1e-5
            ):
                return False
    return True


def merge_wall(source, dest, wall_id, wall, openings, *, dll=DLL):
    """Replace one managed wall and exactly its existing doors in a new SKP.

    Other root groups and the model camera pass through unchanged. Refuses any
    ambiguous identity, missing marker, nested target group or unsupported spec.
    """
    source = Path(source).resolve(strict=True)
    dest = Path(dest).resolve()
    if source == dest or dest.exists():
        raise FileExistsError(dest)
    if not dest.parent.is_dir():
        raise FileNotFoundError(dest.parent)
    wall_id = str(wall_id)
    before = read_skp(source, dll=dll)
    if before["diagnostics"]["status"] != "ok":
        raise ValueError("source has identity or geometry conflicts")
    if wall_id not in before["walls"]:
        raise ValueError(f"managed wall {wall_id} missing")
    target_ids = {k for k, v in before["openings"].items() if v["wall"] == wall_id}
    if set(openings) != target_ids:
        raise ValueError(f"exact attached opening IDs required: {sorted(target_ids)}")
    if before["walls"][wall_id]["marker_source"] != "attribute" or any(
        before["openings"][k]["marker_source"] != "attribute" for k in target_ids
    ):
        raise ValueError(
            "target wall/door stable attribute missing; refusing name-only recovery"
        )
    if any(not isinstance(v, dict) for v in openings.values()):
        raise ValueError("opening specs must be dicts")
    _validate_merge_spec(wall_id, wall, openings)
    camera_before = None
    void_verified = False
    with Api(dll) as api:
        model = api.ref()
        try:
            api.call("ModelCreateFromFile", api.ptr(model), str(source).encode("utf-8"))
            camera_before = api.camera_state(model)
            root, groups = api.groups(model)
            to_erase = []
            found = set()
            original_names = {}
            for g in groups:
                kind = api.attribute(g, "kind")
                ident = api.attribute(g, "id")
                if (kind, ident) == ("wall", wall_id) or (kind, ident) in {
                    ("opening", k) for k in target_ids
                }:
                    key = (kind, ident)
                    if key in found:
                        raise ValueError(f"duplicate managed group {key}")
                    found.add(key)
                    original_names[key] = api.string("GroupGetName", g)
                    contents = api.ref()
                    api.call("GroupGetEntities", g, api.ptr(contents))
                    n = api.sz()
                    api.call("EntitiesGetNumGroups", contents, api.ptr(n))
                    if n.value:
                        raise ValueError(f"target group {key} contains nested groups")
                    to_erase.append(api.ref(api.su.SUGroupToEntity(g)))
            if len(found) != len(target_ids) + 1:
                raise ValueError("target group missing in native model")
            api.call(
                "EntitiesErase",
                root,
                api.sz(len(to_erase)),
                (api.ref * len(to_erase))(*to_erase),
            )
            materials = {}
            wall_group = _add_merged_wall(
                api, model, root, wall_id, wall, openings, materials
            )
            for ident, o in openings.items():
                _add_merged_opening(api, model, root, ident, o, wall, materials)
            for g in api.groups(model)[1]:
                key = (api.attribute(g, "kind"), api.attribute(g, "id"))
                if key in original_names:
                    api.call("GroupSetName", g, original_names[key].encode("utf8"))
            api.stamp(model, wall.get("_sync_base", before.get("sync_base")))
            void_verified = _void_clear(api, wall_group, wall, openings)
            if not void_verified:
                raise RuntimeError("new wall faces still occupy a door opening")
            api.call("ModelSaveToFile", model, str(dest).encode("utf-8"))
        finally:
            if model:
                api.call("ModelRelease", api.ptr(model))
    after = read_skp(
        dest,
        dll=dll,
        expected_ids={
            "wall": list(before["walls"]),
            "opening": list(before["openings"]),
            "column": list(before["columns"]),
        },
    )
    with Api(dll) as api:
        model = api.ref()
        try:
            api.call("ModelCreateFromFile", api.ptr(model), str(dest).encode("utf-8"))
            camera_after = api.camera_state(model)
            _, groups = api.groups(model)
            reopened = [
                g
                for g in groups
                if api.attribute(g, "kind") == "wall"
                and api.attribute(g, "id") == wall_id
            ]
            reopened_void = len(reopened) == 1 and _void_clear(
                api, reopened[0], wall, openings
            )
        finally:
            if model:
                api.call("ModelRelease", api.ptr(model))
    preserved = all(
        before[section][k] == after[section].get(k)
        for section in ("walls", "openings", "columns")
        for k in before[section]
        if not (section == "walls" and k == wall_id)
        and not (section == "openings" and k in target_ids)
    )
    expected_wall = {
        k: wall.get(k) for k in ("a", "b", "thickness", "height", "material")
    }
    actual_wall = after["walls"][wall_id]
    wall_match = (
        all(
            math.dist(expected_wall[k], actual_wall[k]) <= 0.1
            if k in ("a", "b")
            else abs(float(expected_wall[k]) - float(actual_wall[k])) <= 0.1
            for k in ("a", "b", "thickness", "height")
        )
        and expected_wall["material"] == actual_wall["material"]
    )
    door_match = all(
        abs(float(o[k]) - float(after["openings"][ident][k])) <= 0.1
        for ident, o in openings.items()
        for k in ("offset", "width", "height")
    ) and all(
        o.get("material") == after["openings"][ident]["material"]
        for ident, o in openings.items()
    )
    d = after["diagnostics"]
    d["merge_check"] = {
        "new_wall_matches": wall_match,
        "new_doors_match": door_match,
        "wall_void_clear": void_verified and reopened_void,
        "other_managed_objects_equal": preserved,
        "unmarked_groups_equal": before["diagnostics"]["unmarked_groups"]
        == d["unmarked_groups"],
        "group_count_equal": before["diagnostics"]["group_count"] == d["group_count"],
        "camera_equal": all(
            abs(x - y) < 1e-7
            for row1, row2 in zip(camera_before, camera_after)
            for x, y in zip(row1, row2)
        ),
    }
    if not all(d["merge_check"].values()):
        d["status"] = "conflict"
    return after


def main():
    import argparse

    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("synthetic")
    b.add_argument("json")
    b.add_argument("dest")
    r = sp.add_parser("read")
    r.add_argument("skp")
    cp = sp.add_parser("copy")
    cp.add_argument("source")
    cp.add_argument("dest")
    mg = sp.add_parser("merge-wall")
    mg.add_argument("source")
    mg.add_argument("dest")
    mg.add_argument("wall_id")
    mg.add_argument("spec_json")
    a = p.parse_args()
    if a.cmd == "synthetic":
        out = write_synthetic(
            json.loads(Path(a.json).read_text(encoding="utf-8")), a.dest
        )
    elif a.cmd == "read":
        out = read_skp(a.skp)
    elif a.cmd == "copy":
        out = save_copy(a.source, a.dest)
    else:
        spec = json.loads(Path(a.spec_json).read_text(encoding="utf-8"))
        out = merge_wall(a.source, a.dest, a.wall_id, spec["wall"], spec["openings"])
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
