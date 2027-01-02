"""Read the static Design Dispatch SVG dialect back in project millimetres."""

import importlib.util
from pathlib import Path
import re
from xml.etree import ElementTree as ET


# Share the door clearance policy and palette, never the candidate's code or CSS.
_SOURCE = Path(__file__).resolve().parents[1] / "modules/interiors/run.py"
_spec = importlib.util.spec_from_file_location("dd_local_interiors", _SOURCE)
interiors = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(interiors)
SVG = "{http://www.w3.org/2000/svg}"


def verify_preview(path: Path, doc: dict, variant: dict) -> None:
    """Check one view, including non-selected candidates. Never render input XML."""
    try:
        if path.stat().st_size > 8 * 1024**2:
            raise ValueError("oversized SVG")
        source = path.read_text(encoding="utf-8-sig")
        if "<!" in source or "<?" in source or "\0" in source:
            raise ValueError("unexpected SVG declaration")
        _read(ET.fromstring(source), doc, variant)
    except (ET.ParseError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"{path.name} [{variant.get('id')}] {exc}") from exc


def _read(root, doc, variant):
    def need(ok, message):
        if not ok:
            raise ValueError(message)

    points = [p for room in doc["spaces"] for p in room["polygon"]]
    left, bottom, right, top = interiors.bounds(points)
    survey = doc.get("survey_faces")

    def viewport(pad):
        return f"0 0 {right-left+2*pad:.0f} {top-bottom+2*pad:.0f}"

    # Older Studio32 views had a 400 mm border, no survey banner or column labels.
    legacy = not survey and root.get("viewBox") == viewport(400)
    pad = 400 if legacy else 610
    need(root.tag == SVG + "svg" and root.find(SVG + "polygon") is not None,
         "empty SVG or missing room boundary")
    need(root.get("aria-label") == variant["id"] + " 平面布置图", "wrong candidate")
    need(root.attrib == {"viewBox": viewport(pad), "role": "img",
                         "aria-label": variant["id"] + " 平面布置图"}, "viewport or visibility")
    need(not (root.text or "").strip(), "unexpected SVG text")
    nodes = iter(root)

    def take(tag, where, attrs, text="", geometry=(), children=nodes):
        # A closed set of attributes also excludes transforms, clips, inline CSS
        # and event handlers. Only the exporter stylesheet and paint are valid.
        node = next(children, None)
        need(node is not None and node.tag == SVG + tag, f"{where}: missing {tag}")
        need(node.attrib.keys() == attrs.keys() | set(geometry)
             and all(node.get(k) == v for k, v in attrs.items()),
             f"{where}: unexpected attributes or visibility")
        need((node.text or "").strip() == text.strip() and not (node.tail or "").strip()
             and (tag == "g" or len(node) == 0), f"{where}: content differs")
        return node

    # The exporter formats each coordinate and dimension independently with
    # .0f. Check the top-left and size separately to avoid doubling the error.
    def number(value, where):
        need(re.fullmatch(r"-?[0-9]{1,12}", value), f"{where}: invalid coordinate")
        return int(value)

    def compare(actual, expected, where):
        need(abs(actual - expected) <= 0.5, f"{where}: expected {expected:g} mm, got {actual:g} mm")

    def position(x, y, a, b, where):
        compare(number(x, where) + left - pad, a, where + " X")
        compare(top + pad - number(y, where), b, where + " Y")

    def line(tag, attrs, outline, where):
        node = take(tag, where, attrs, geometry=("points",))
        pairs = node.get("points").split()
        need(len(pairs) == len(outline), f"{where}: vertex count")
        for pair, (a, b) in zip(pairs, outline):
            xy = pair.split(",")
            need(len(xy) == 2, f"{where}: invalid point")
            position(*xy, a, b, where)

    def rect(cls, box, where, children=nodes):
        node = take("rect", where, {"class": cls}, geometry=("x", "y", "width", "height"),
                    children=children)
        x, y, width, depth = box
        position(node.get("x"), node.get("y"), x, y + depth, where)
        compare(number(node.get("width"), where), width, where + " width")
        compare(number(node.get("height"), where), depth, where + " depth")

    def label(text, x, y, cls="item", children=nodes, **attrs):
        take("text", f"label {text}", {"class": cls, "x": str(x), "y": str(y), **attrs},
             text, children=children)

    take("style", "stylesheet", {}, interiors.PREVIEW_CSS)
    if survey:
        sx, sy, ex, ey = interiors.bounds(survey["shell"])
        label(f'室内外框 {ex-sx:g} × {ey-sy:g} mm　/　{doc["revision"]}', pad, 310, "label")
    for room in doc["spaces"]:
        line("polygon", {"class": "room"}, room["polygon"], "room " + room["id"])
        x, _, _, y = interiors.bounds(room["polygon"])
        label(room.get("name", room["id"]), round(x-left+pad+160), round(top-y+pad+250), "label")
        for zone in interiors.opening_zones(doc, room):
            rect("door", zone["rect"], "door " + zone["opening_id"])
    for column in doc.get("columns", []):
        line("polygon", {"fill": "#243344"}, column["polygon"], "column " + column["id"])
        if not legacy:
            x, y, u, v = interiors.bounds(column["polygon"])
            label(column["id"], round((x+u)/2-left+pad), round(top-(y+v)/2+pad+34),
                  style="fill:#fff", **{"text-anchor": "middle"})
    if survey:
        for wall in doc["walls"]:
            if wall.get("locked"):
                continue
            a, b = wall["a"], wall["b"]
            axis = int(a[0] != b[0])
            x = (b if axis else a)[0] - left + pad - 200
            label(f'{wall["id"]}　{"XY"[axis]} = {a[axis]:g} mm', f"{x:g}",
                  f"{top-b[1]+pad+170:g}", **{"text-anchor": "end"})
        doors = "　".join(f'{o["id"]}　{o["width"]:g} × {o["height"]:g}' for o in doc["openings"])
        label(doors + " mm", pad, f"{top-bottom+2*pad-300:g}")
    for seat, route in variant.get("paths", {}).items():
        line("polyline", {"fill": "none", "stroke": "#be522c", "stroke-width": "22",
                          "opacity": ".72"}, route, "route " + seat)
    for fixture in variant["fixtures"]:
        where = "fixture " + fixture["id"]
        group = iter(take("g", where, {}))
        x, y, w, h = interiors.r(fixture)
        title = f'{fixture["id"]} {fixture["kind"]} {w}×{h} mm'
        take("title", where, {}, title, children=group)
        cls = "chair" if "chair" in fixture["kind"] else "desk"
        rect(cls, (x, y, w, h), where, group)
        label(fixture["id"].split("-")[-1], round(x+w/2-left+pad), round(top-(y+h/2)+pad+35),
              children=group, **{"text-anchor": "middle"})
        need(next(group, None) is None, f"{where}: unexpected drawing element")
    label("单位 mm · 绿色：门扇全宽方形包络且至少 900 mm · 桌/椅为通用尺寸",
          pad, round(top-bottom+2*pad-80), "small")
    need(next(nodes, None) is None, "unexpected drawing element")
