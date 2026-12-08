"""Detaljplan2IFC, both stages, on small synthetic detaljplan files."""

import json
import unittest

import ifcopenshell

import support
from support import (assert_points_match, detaljplan_document, detaljplan_feature,
                     geometry_points, mm, pset)

PSET = "BEGEES_DetaljplanBestammelse"
VERSIONS = {"4.3": "IFC4X3_ADD2", "4": "IFC4"}
SCHEMA = json.loads(support.DETALJPLAN_SCHEMA.read_text(encoding="utf-8"))

# Written as 150020.0 by json.dumps and swapped for exponent notation in the file.
EXPONENT = (": 150020.0", ": 1.5002e5"), ("[150020.0", "[1.5002e5")


def closed(ring):
    return list(ring) + [ring[0]]


def box_faces(xs, ys, zs):
    """A box as a GeoJSON MultiPolygon, one polygon per face (the 'kropp' encoding)."""
    def c(i, j, k):
        return [xs[i], ys[j], zs[k]]
    faces = [[c(0, 0, 0), c(0, 1, 0), c(1, 1, 0), c(1, 0, 0)],
             [c(0, 0, 1), c(1, 0, 1), c(1, 1, 1), c(0, 1, 1)],
             [c(0, 0, 0), c(1, 0, 0), c(1, 0, 1), c(0, 0, 1)],
             [c(1, 0, 0), c(1, 1, 0), c(1, 1, 1), c(1, 0, 1)],
             [c(1, 1, 0), c(0, 1, 0), c(0, 1, 1), c(1, 1, 1)],
             [c(0, 1, 0), c(0, 0, 0), c(0, 0, 1), c(0, 1, 1)]]
    return [[closed(face)] for face in faces]


def by_id(f, fid):
    (product,) = [p for p in f.by_type("IfcProduct") if pset(p, PSET).get("Objektidentitet") == fid]
    return product


class DetaljplanCase(support.TempDirTestCase):

    @classmethod
    def convert(cls, name, document, *flags, edits=(), schema=None):
        """Runs both stages. Returns (stage 1 result, stage 2 result or None, output path)."""
        text = json.dumps(document, ensure_ascii=False)
        for old, new in edits:
            text = text.replace(old, new)
        source = cls.write(f"{name}.json", text)
        cityjson, out = cls.tmp / f"{name}.city.json", cls.tmp / f"{name}.ifc"
        stage1 = support.run(support.DETALJPLAN_TO_CITYJSON, source, "-o", cityjson)
        if stage1.returncode != 0:
            return stage1, None, out
        schema_flag = ("--schema", schema) if schema else ()
        stage2 = support.run(support.CITYJSON_TO_IFC, cityjson, "-o", out, *schema_flag, *flags)
        return stage1, stage2, out

    @classmethod
    def convert_ok(cls, name, document, *flags, **kwargs):
        stage1, stage2, out = cls.convert(name, document, *flags, **kwargs)
        for result in (stage1, stage2):
            if result is None or result.returncode != 0:
                raise AssertionError(f"conversion failed:\n{stage1.stdout}\n{stage1.stderr}\n"
                                     f"{stage2 and stage2.stdout}\n{stage2 and stage2.stderr}")
        return ifcopenshell.open(str(out)), stage2


class Coordinates(DetaljplanCase):
    """Every coordinate in the IFC is the raw value rounded to the nearest
    millimetre, through both stages."""

    PLAN = [[149990, 6569990], [150100, 6569990], [150100, 6570100], [149990.0004999, 6570100]]
    # Negative height, 3, 4 and 11 decimals.
    BODY = box_faces([150000, 150012.345], [6570000.5, 6570008.1234], [-2.5, 9.87654321098])
    # 2D; exponent notation, 6 decimals, values either side of half a millimetre.
    AREA = [[150020.0, 6570020], [150040.123456, 6570020.0005001],
            [150040.123456, 6570035.9999999], [150020.0, 6570035.9999999]]
    AREA_HOLE = [[150025, 6570025], [150030.0004, 6570025], [150030.0004, 6570030.00049]]
    LINE = [[150050.5, 6570001.25, 1.0], [150060.75, 6570001.25, 1.5]]
    POINT = [150070.0005, 6570002.0004999, 0.0]

    # What the IFC must hold; 2D points get height 0.
    RAW = ([(x, y, 0.0) for x, y in PLAN + AREA + AREA_HOLE]
           + [tuple(p) for face in BODY for p in face[0]] + [tuple(p) for p in LINE]
           + [tuple(POINT)])

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        document = detaljplan_document(
            detaljplan_feature("plan", "detaljplan", plan=[closed(cls.PLAN)], namn="Test plan",
                               versionGiltigFran="2026-08-17T14:22:22.5344983+02:00"),
            detaljplan_feature("body", "användningsbestämmelse",
                               [("kropp", {"type": "MultiPolygon", "coordinates": cls.BODY})]),
            detaljplan_feature("area", "egenskapsbestämmelse",
                               [("yta", {"type": "Polygon",
                                         "coordinates": [closed(cls.AREA), closed(cls.AREA_HOLE)]})]),
            detaljplan_feature("line", "egenskapsbestämmelse",
                               [("linje", {"type": "LineString", "coordinates": cls.LINE})]),
            detaljplan_feature("point", "administrativ bestämmelse",
                               [("punkt", {"type": "Point", "coordinates": cls.POINT})]),
        )
        cls.files = {}
        for version in VERSIONS:
            cls.files[version], _ = cls.convert_ok(f"coords_{version}", document,
                                                   "--ifc-version", version, edits=EXPONENT)
        assert "1.5002e5" in (cls.tmp / "coords_4.3.json").read_text(encoding="utf-8")
        cls.cityjson = json.loads((cls.tmp / "coords_4.3.city.json").read_text(encoding="utf-8"))

    def test_every_point_is_the_raw_value_rounded_to_mm(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                assert_points_match(self, geometry_points(f), self.RAW)

    def test_false_origin_is_the_minimum_corner(self):
        rounded = [mm(p) for p in self.RAW]
        expected = tuple(min(p[axis] for p in rounded) for axis in range(3))
        self.assertEqual(expected[2], -2.5)
        self.assertEqual(tuple(self.cityjson["transform"]["translate"]), expected)
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                self.assertEqual(support.map_origin(f), expected)

    def test_hole_is_kept(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                holed = [face for face in f.by_type("IfcFace") if len(face.Bounds) > 1]
                self.assertEqual(len(holed), 1)
                (inner,) = [b for b in holed[0].Bounds if not b.is_a("IfcFaceOuterBound")]
                origin = support.map_origin(f)
                hole = {mm(c + o for c, o in zip(p.Coordinates, origin)) for p in inner.Bound.Polygon}
                self.assertEqual(hole, {(x, y, 0.0) for x, y in map(mm, self.AREA_HOLE)})

    def test_classes_and_spatial_structure_follow_schema_json(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                (site,) = f.by_type("IfcSite")
                self.assertEqual(pset(site, PSET).get("Objektidentitet"), "plan")
                self.assertIsNotNone(site.Representation)
                contained = {e for r in site.ContainsElements for e in r.RelatedElements}
                for fid, feature_type in (("body", "användningsbestämmelse"),
                                          ("area", "egenskapsbestämmelse"),
                                          ("line", "egenskapsbestämmelse"),
                                          ("point", "administrativ bestämmelse")):
                    entry = SCHEMA["feature_types"][feature_type]
                    product = by_id(f, fid)
                    self.assertTrue(product.is_a(entry["ifc_class"]), f"{fid}: {product.is_a()}")
                    self.assertEqual(getattr(product, "ObjectType", None), entry.get("ifc_object_type"))
                    self.assertIn(product, contained)

    def test_schema_valid(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                self.assertEqual(f.schema_identifier, VERSIONS[version])
                self.assertEqual(support.validation_errors(f), [])


class InputValidation(DetaljplanCase):
    """Bad input stops the run before anything is written."""

    SQUARE = [[150000, 6570000], [150010, 6570000], [150010, 6570010]]

    def plan(self, ring=None, crs="EPSG:3011"):
        return detaljplan_document(detaljplan_feature(
            "plan", "detaljplan", plan=[closed(ring or self.SQUARE)], crs=crs))

    def test_no_crs(self):
        stage1, _, _ = self.convert("no_crs", self.plan(crs=None))
        self.assertFailsWithoutOutput(stage1, self.tmp / "no_crs.city.json", "koordinatsystemPlan")

    def test_non_finite_coordinates(self):
        for name, value in (("nan", "NaN"), ("inf", "Infinity"), ("huge", "1e400")):
            with self.subTest(value=value):
                stage1, _, _ = self.convert(name, self.plan(), edits=[("[150010, 6570010]",
                                                                       f"[150010, {value}]")])
                self.assertFailsWithoutOutput(stage1, self.tmp / f"{name}.city.json")

    def test_cityjson_without_crs(self):
        cityjson = self.write("no_reference.city.json", json.dumps({
            "type": "CityJSON", "version": "1.0", "metadata": {},
            "transform": {"scale": [0.001] * 3, "translate": [150000, 6570000, 0]},
            "CityObjects": {}, "vertices": []}))
        out = self.tmp / "no_reference.ifc"
        self.assertFailsWithoutOutput(support.run(support.CITYJSON_TO_IFC, cityjson, "-o", out), out,
                                      "EPSG")


class TimeStamps(DetaljplanCase):
    """The file's time stamps are the plan boundary's versionGiltigFran, never the
    current time."""

    SQUARE = [[150000, 6570000], [150010, 6570000], [150010, 6570010]]

    def convert_with(self, name, boundary_date=None, provision_date=None):
        boundary = {"versionGiltigFran": boundary_date} if boundary_date else {}
        provision = {"versionGiltigFran": provision_date} if provision_date else {}
        return self.convert(name, detaljplan_document(
            detaljplan_feature("plan", "detaljplan", plan=[closed(self.SQUARE)], **boundary),
            detaljplan_feature("area", "egenskapsbestämmelse",
                               [("yta", {"type": "Polygon", "coordinates": [closed(self.SQUARE)]})],
                               **provision)))

    def stamps(self, out):
        f = ifcopenshell.open(str(out))
        (history,) = f.by_type("IfcOwnerHistory")
        return f.header.file_name.time_stamp, history.CreationDate

    def test_boundary_date(self):
        _, stage2, out = self.convert_with("dated", "2026-08-17T14:22:22.5344983+02:00",
                                           provision_date="2030-01-01T00:00:00Z")
        self.assertEqual(stage2.returncode, 0, stage2.stderr)
        self.assertEqual(self.stamps(out), ("2026-08-17T14:22:22+02:00", 1786969342))
        self.assertNotIn("Warning", stage2.stderr)

    def test_no_boundary_date_warns_and_writes_the_placeholder(self):
        # A date on a provision is not the plan's date.
        _, stage2, out = self.convert_with("undated", provision_date="2030-01-01T00:00:00Z")
        self.assertEqual(stage2.returncode, 0, stage2.stderr)
        self.assertEqual(self.stamps(out), ("1970-01-01T00:00:00+00:00", 0))
        self.assertIn("Warning: the plan boundary has no versionGiltigFran", stage2.stderr)

    def test_unreadable_date(self):
        _, stage2, out = self.convert_with("bad_date", "17 augusti 2026")
        self.assertFailsWithoutOutput(stage2, out, "versionGiltigFran '17 augusti 2026'")


class SpatialZones(DetaljplanCase):
    """A provision mapped to IfcSpatialZone is referenced by the site, not
    contained in it, as the IFC standard requires for zones."""

    SQUARE = [[150000, 6570000], [150010, 6570000], [150010, 6570010]]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        schema = json.loads(json.dumps(SCHEMA))
        schema["feature_types"]["egenskapsbestämmelse"].update(
            ifc_class="IfcSpatialZone", ifc_predefined_type="USERDEFINED",
            ifc_object_type="egenskapsbestämmelse")
        variant = support.write_json(cls.tmp / "schema_zones.json", schema)
        document = detaljplan_document(
            detaljplan_feature("plan", "detaljplan", plan=[closed(cls.SQUARE)]),
            detaljplan_feature("zone", "egenskapsbestämmelse",
                               [("yta", {"type": "Polygon", "coordinates": [closed(cls.SQUARE)]})]),
            detaljplan_feature("use", "användningsbestämmelse",
                               [("yta", {"type": "Polygon", "coordinates": [closed(cls.SQUARE)]})]))
        cls.files = {version: cls.convert_ok(f"zones_{version}", document, "--ifc-version", version,
                                             schema=variant)[0]
                     for version in VERSIONS}

    def test_zone_is_referenced_not_contained(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                (site,) = f.by_type("IfcSite")
                zone, use = by_id(f, "zone"), by_id(f, "use")
                self.assertTrue(zone.is_a("IfcSpatialZone"))
                self.assertEqual((zone.PredefinedType, zone.ObjectType),
                                 ("USERDEFINED", "egenskapsbestämmelse"))
                referenced = {e for r in site.ReferencesElements for e in r.RelatedElements}
                contained = {e for r in site.ContainsElements for e in r.RelatedElements}
                self.assertEqual(referenced, {zone})
                self.assertEqual(contained, {use})

    def test_schema_valid(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                self.assertEqual(support.validation_errors(f), [])


class TrueNorth(DetaljplanCase):
    """TrueNorth: grid north by default, the real direction with --true-north."""

    # Near Haparanda in SWEREF 99 TM, where grid and true north are 8.3° apart.
    EPSG = 3006
    RING = [[915000, 7325000], [915040, 7325000], [915040, 7325020], [915000, 7325020]]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document = detaljplan_document(detaljplan_feature(
            "plan", "detaljplan", plan=[closed(cls.RING)], crs=f"EPSG:{cls.EPSG}"))

    def test_grid_north_by_default(self):
        f, _ = self.convert_ok("grid", self.document)
        (context,) = [c for c in f.by_type("IfcGeometricRepresentationContext")
                      if not c.is_a("IfcGeometricRepresentationSubContext")]
        self.assertEqual(tuple(context.TrueNorth.DirectionRatios), (0.0, 1.0))

    def test_true_north_matches_the_meridian_convergence_at_the_centre(self):
        f, _ = self.convert_ok("true", self.document, "--true-north")
        expected = support.meridian_convergence(self.EPSG, 915020, 7325010)
        self.assertGreater(expected, 8)
        self.assertAlmostEqual(support.true_north_angle(f), expected, delta=1e-6)
        self.assertEqual(support.map_origin(f), (915000.0, 7325000.0, 0.0))


if __name__ == "__main__":
    unittest.main()
