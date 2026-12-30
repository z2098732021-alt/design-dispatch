"""Public synthetic fixtures only. No external project paths or network."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from exchange import run, survey, verify_directory
from spatial import normalize, check_fixed, load, measure
from section_area import rectangular_room
import ezdxf


def rect(x, y, width, height):
    return [[x, y], [x + width, y], [x + width, y + height], [x, y + height]]


class Spatial(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.doc = load(ROOT / "assets/studio32.json")

    def test_three_bases_and_overlap_union(self):
        doc = self.doc
        doc["columns"] = [
            dict(id="K1", polygon=rect(100, 100, 500, 400)),
            dict(id="K2", polygon=rect(400, 100, 500, 400)),
        ]
        doc["requirements"] = [
            dict(id="T", metric="net_area_m2:A", op=">=", value=11, text="净面积")
        ]
        first = measure(doc)
        self.assertEqual(first["checks"][0]["status"], "uncheckable")
        self.assertIsNone(first["rooms"]["A"]["net_m2"])
        doc["column_inventory_complete"] = True
        result = measure(doc)
        room = result["rooms"]["A"]
        self.assertEqual(room["axis_m2"], 12)
        self.assertAlmostEqual(room["inside_m2"], (3000 - 60 - 50) * (4000 - 120) / 1e6)
        self.assertEqual(room["column_m2"], 0.32)
        self.assertAlmostEqual(room["net_m2"], 10.8932)
        self.assertEqual(result["checks"][0]["status"], "not_met")
        doc["requirements"][0]["metric"] = "space_area_m2:A"
        self.assertEqual(measure(doc)["checks"][0]["status"], "uncheckable")

    def test_locked_and_levels(self):
        doc = self.doc
        doc["shell"] = rect(0, 0, 8000, 4000)
        doc["entrances"] = [dict(id="entry", a=[6100, 0], b=[7100, 0])]
        doc["walls"][4]["locked"] = True
        doc["columns"] = [dict(id="C", polygon=rect(500, 500, 400, 400))]
        for key in ("columns", "walls", "entrances", "shell"):
            other = copy.deepcopy(doc)
            if key == "shell":
                other[key][1][0] += 100
            elif key == "walls":
                other[key][-1]["thickness"] += 10
            else:
                other[key].pop()
            with self.assertRaisesRegex(ValueError, "Locked"):
                check_fixed(doc, other)
        other = copy.deepcopy(doc)
        other["entrances"][0]["a"][1] = 25
        with self.assertRaisesRegex(ValueError, "exterior"):
            normalize(other)
        doc["levels"] = [
            dict(id="g", height=3000, elevation=0),
            dict(id="u", height=3000, elevation=3000),
        ]
        doc["spaces"].append(
            dict(
                id="upper",
                name="Upper",
                level="u",
                polygon=rect(0, 0, 3000, 4000),
                basis="inside",
            )
        )
        result = measure(doc)
        self.assertEqual(result["rooms"]["upper"]["column_m2"], 0)
        self.assertEqual(result["rooms"]["A"]["column_m2"], 0.16)

    def test_hole_and_column_exchange(self):
        ring = rect(0, 0, 6000, 5000)
        hole = rect(2000, 2000, 1000, 1000)
        doc = dict(
            project="New",
            project_id="courtyard",
            revision="R1",
            units="mm",
            height=3000,
            shell=ring,
            holes=[hole],
            column_inventory_complete=True,
            spaces=[
                dict(
                    id="Hall",
                    name="Exhibit",
                    polygon=ring,
                    holes=[hole],
                    basis="inside",
                )
            ],
            columns=[dict(id="P1", polygon=rect(100, 200, 500, 500))],
            entrances=[dict(id="X", a=[3000, 0], b=[4100, 0])],
        )
        src = self.tmp / "source.json"
        src.write_text(json.dumps(doc), encoding="utf8")
        args = SimpleNamespace(
            action="exchange",
            source=src,
            output=self.tmp / "new",
            state=None,
            baseline=None,
            config=None,
        )
        data = run(args)
        self.assertEqual(data["rooms"]["Hall"]["net_m2"], 28.75)
        self.assertTrue(data["exchange"]["readback"])
        with self.assertRaises(ValueError):
            run(args)
        other = self.tmp / "new" / "areas.json"
        other.write_text("{}", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Measurement mismatch"):
            verify_directory(self.tmp / "new")

    def test_survey_origin_and_handles(self):
        path = self.tmp / "base.dxf"
        f = ezdxf.new("R2013", units=4)
        m = f.modelspace()

        def ring(layer, vertices):
            return m.add_lwpolyline(
                vertices, close=True, dxfattribs={"layer": layer}
            ).dxf.handle

        zone = ring("PLOT", rect(0, 0, 5000, 4000))
        column = ring("POST", rect(4600, 3600, 500, 500))
        side = ring("FIXED", rect(0, 0, 100, 4000))
        north = ring("GLASS", rect(100, 3900, 4900, 100))
        m.add_line((2000, 0), (3000, 0), dxfattribs={"layer": "ENTRY"})
        f.saveas(path)
        c = dict(
            project="Site",
            project_id="site",
            height=3200,
            layer_map={"shell": "PLOT", "columns": "POST", "entrances": "ENTRY"},
        )
        data = survey(path, c)
        self.assertEqual(data["columns"][0]["source"]["handle"], column)
        self.assertEqual(data["entrances"][0]["b"], [3000, 0])
        self.assertTrue(any("FIXED" in s for s in data["unresolved"]))
        takeoff = rectangular_room(
            path,
            dict(
                zone=zone,
                height=3200,
                columns=[column],
                inside_faces={
                    "west": [side],
                    "north": [north],
                    "south": ["zone"],
                    "east": ["zone"],
                },
            ),
        )
        r = takeoff["rooms"]["room"]
        self.assertEqual(
            (r["zone_m2"], r["inside_m2"], r["column_m2"], r["net_upper_m2"]),
            (20, 19.11, 0.12, 18.99),
        )
        self.assertIsNone(r["axis_m2"])

    def test_contract_to_production(self):
        src = self.doc
        spec = dict(
            schemaVersion="1.0.0",
            project=dict(
                projectId="S",
                title="Test",
                courseName="Example",
                projectType="office",
                baseDrawingPath=None,
            ),
            units="mm",
            constraints=dict(
                leavePersonalFieldsBlank=True,
                forbidAiFakeModel=True,
                strictDrawingWhitelist=["plan"],
            ),
            concept=dict(
                theme="Test",
                style="Simple",
                narrative="One level",
                palette=[
                    dict(name=str(i), hex=c, role="test")
                    for i, c in enumerate(["#193839", "#DFEAE4", "#F1DFC2"])
                ],
                zoningStrategy="test",
                circulation="Open",
            ),
            spaces=[
                dict(
                    id=r["id"],
                    name=r["name"],
                    zone="plan",
                    polygonMm=r["polygon"],
                    areaSqm=12 if r["id"] == "A" else 20,
                    floorLevelMm=0,
                    ceilingHeightMm=3000,
                    finishes=dict(
                        floorMaterialCode=r["floor"],
                        wallMaterialCode="W",
                        ceilingMaterialCode="C",
                    ),
                )
                for r in src["spaces"]
            ],
            walls=[
                dict(
                    id=w["id"],
                    layer="WL",
                    startMm=w["a"],
                    endMm=w["b"],
                    thicknessMm=w["thickness"],
                    heightMm=3000,
                    status="existing",
                )
                for w in src["walls"]
            ],
            openings=[
                dict(
                    id="ENT",
                    type="door",
                    wallId="S",
                    originMm=[6600, 0],
                    widthMm=1000,
                    heightMm=2200,
                    sillHeightMm=0,
                )
            ],
            materials=[
                dict(code="W", name="paint", category="wall", spec="test", unit="m2")
            ],
            constructions=[],
            deliverableScope=dict(
                needResearch=False,
                need3dModel=False,
                needCad=True,
                needCost=False,
                needPptx=False,
                needBoardPdf=False,
            ),
        )
        with self.assertRaisesRegex(ValueError, "opening_anchor"):
            normalize(spec)
        choices = dict(
            opening_anchor="center",
            spaces={
                r["id"]: dict(use=r["use"], seats=4, basis="axis")
                for r in src["spaces"]
            },
        )
        doc = normalize(spec, choices)
        self.assertEqual(doc["openings"][0]["offset"], 6100)
        self.assertTrue(doc["walls"][0]["locked"])
        self.assertEqual(measure(doc)["rooms"]["A"]["inside_m2"], 11.2132)
        self.assertEqual(doc["unresolved"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
