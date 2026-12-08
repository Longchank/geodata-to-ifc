"""Both pipelines on the real test data in raw/, which is third-party data and not
in the repository: these tests are skipped when it is absent. The raw files are
read independently of the converters and compared with what the IFC holds."""

import json
import math
import re
import unittest
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

import ifcopenshell

import support
from support import assert_points_match, geometry_points, mm, pset

RAW = support.ROOT / "raw"
GML_FILES = sorted((RAW / "GML").glob("*.gml")) if (RAW / "GML").is_dir() else []
DETALJPLAN_FILES = sorted(p for p in RAW.glob("*.json") if not p.name.endswith(".city.json")) \
    if RAW.is_dir() else []

GML = "{http://www.opengis.net/gml}"
CORE = "{http://www.opengis.net/citygml/2.0}"
BLDG = "{http://www.opengis.net/citygml/building/2.0}"
TRECIM = "{3CIM-Sweden/2.0}"


def as_utc_if_naive(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_date(text: str) -> datetime:
    """Python's own ISO parser, with fractions cut to the 6 digits Python 3.10 reads."""
    text = re.sub(r"(\.\d{6})\d+", r"\1", text.strip()).replace("Z", "+00:00")
    return as_utc_if_naive(datetime.fromisoformat(text))


def stamps(f):
    (history,) = f.by_type("IfcOwnerHistory")
    return f.header.file_name.time_stamp, history.CreationDate


@unittest.skipUnless(GML_FILES, "no raw/GML/*.gml (the real test data is not in the repository)")
class RealGml(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        out = cls.tmp / "gml.ifc"
        result = support.run(support.GML_TO_IFC, *GML_FILES, "-o", out)
        if result.returncode != 0:
            raise AssertionError(f"conversion failed:\n{result.stdout}\n{result.stderr}")
        cls.f = ifcopenshell.open(str(out))

        cls.all_points, cls.written_points, dates, cls.buildings = [], [], [], set()
        for path in GML_FILES:
            root = ET.parse(path).getroot()
            # LOD0 footprints of buildings that also have LOD2 are not written
            # (decision A in TODO.md), so only the other points must all appear.
            footprint_lists = {id(e) for fp in root.iter(f"{BLDG}lod0FootPrint")
                               for e in fp.iter(f"{GML}posList")}
            for pos_list in root.iter(f"{GML}posList"):
                numbers = [float(n) for n in pos_list.text.split()]
                assert len(numbers) % 3 == 0 and all(map(math.isfinite, numbers)), path.name
                points = [tuple(numbers[i:i + 3]) for i in range(0, len(numbers), 3)]
                cls.all_points += points
                if id(pos_list) not in footprint_lists:
                    cls.written_points += points
            dates += [parse_date(e.text) for e in root.iter(f"{CORE}creationDate") if e.text]
            for b in root.iter(f"{BLDG}Building"):
                cls.buildings.add(b.findtext(f"{TRECIM}objektUUID") or b.get(f"{GML}id"))
        cls.latest = max(dates) if dates else None

    def test_every_ifc_point_is_a_raw_point_rounded_to_mm(self):
        assert_points_match(self, geometry_points(self.f), self.all_points, every_raw_point=False)

    def test_every_raw_point_outside_lod0_footprints_is_in_the_ifc(self):
        ifc = {mm(p) for p in geometry_points(self.f)}
        missing = {mm(p) for p in self.written_points} - ifc
        self.assertFalse(missing, f"{len(missing)} raw points missing, e.g. {sorted(missing)[:3]}")

    def test_false_origin_is_the_minimum_corner(self):
        rounded = [mm(p) for p in self.all_points]
        self.assertEqual(support.map_origin(self.f),
                         tuple(min(p[axis] for p in rounded) for axis in range(3)))

    def test_every_building_once(self):
        self.assertEqual(len(self.f.by_type("IfcBuilding")), len(self.buildings))

    def test_time_stamp_is_the_latest_creation_date(self):
        self.assertIsNotNone(self.latest)
        self.assertEqual(stamps(self.f), (self.latest.isoformat(timespec="seconds"),
                                          int(self.latest.timestamp())))

    def test_schema_valid(self):
        self.assertEqual(support.validation_errors(self.f), [])


@unittest.skipUnless(DETALJPLAN_FILES, "no raw/*.json (the real test data is not in the repository)")
class RealDetaljplan(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cases = []
        for i, path in enumerate(DETALJPLAN_FILES):
            src = json.loads(path.read_text(encoding="utf-8-sig"))
            if src.get("type") != "FeatureCollection":
                continue
            cityjson, out = cls.tmp / f"{i}.city.json", cls.tmp / f"{i}.ifc"
            for result in (support.run(support.DETALJPLAN_TO_CITYJSON, path, "-o", cityjson),
                           support.run(support.CITYJSON_TO_IFC, cityjson, "-o", out)):
                if result.returncode != 0:
                    raise AssertionError(f"conversion failed:\n{result.stdout}\n{result.stderr}")
            cls.cases.append((f"file {i + 1}", src, ifcopenshell.open(str(out))))
        if not cls.cases:
            raise unittest.SkipTest("no detaljplan FeatureCollection in raw/*.json")

    @staticmethod
    def raw_points(src):
        """Every coordinate of every feature's geometry, as written (2D or 3D)."""
        def walk(value):
            if isinstance(value, list) and value and all(isinstance(v, (int, float)) for v in value):
                yield tuple(float(v) for v in value)
            elif isinstance(value, list):
                for v in value:
                    yield from walk(v)
        for feature in src["features"]:
            props = feature["properties"]
            for entry in props.get("bestammelsegeometri", []) + props.get("plangeometri", []):
                position = entry["geometri"]["position"]
                yield from walk(position.get("coordinates"))
                for member in position.get("geometries", []):
                    yield from walk(member.get("coordinates"))

    def test_every_raw_point_and_only_raw_points(self):
        # 2D raw points are compared on E and N only, since their height is filled in.
        for name, src, f in self.cases:
            with self.subTest(name):
                raw = list(self.raw_points(src))
                ifc = geometry_points(f)
                for p in ifc:
                    off = max(abs(a - b) for a, b in zip(p, mm(p)))
                    self.assertLessEqual(off, support.TOLERANCE, f"{p} is off the millimetre grid")
                self.assertEqual({mm(p)[:2] for p in ifc}, {mm(p)[:2] for p in raw})
                missing_3d = {mm(p) for p in raw if len(p) == 3} - {mm(p) for p in ifc}
                self.assertFalse(missing_3d, f"{len(missing_3d)} 3D raw points missing")
                origin = support.map_origin(f)
                self.assertEqual(origin[:2], tuple(min(mm(p)[axis] for p in raw) for axis in (0, 1)))

    def test_every_feature_once(self):
        for name, src, f in self.cases:
            with self.subTest(name):
                raw_ids = sorted(feat["properties"]["objektidentitet"] for feat in src["features"])
                ifc_ids = sorted(pset(p, "BEGEES_DetaljplanBestammelse")["Objektidentitet"]
                                 for p in f.by_type("IfcProduct")
                                 if pset(p, "BEGEES_DetaljplanBestammelse"))
                self.assertEqual(ifc_ids, raw_ids)

    def test_time_stamp_is_the_boundary_version_date(self):
        for name, src, f in self.cases:
            with self.subTest(name):
                (boundary,) = [feat["properties"] for feat in src["features"]
                               if feat["properties"]["feature:typ"] == "detaljplan"]
                date = parse_date(boundary["versionGiltigFran"])
                self.assertEqual(stamps(f), (date.isoformat(timespec="seconds"), int(date.timestamp())))

    def test_schema_valid(self):
        for name, _, f in self.cases:
            with self.subTest(name):
                self.assertEqual(support.validation_errors(f), [])


if __name__ == "__main__":
    unittest.main()
