"""GML2IFC/gml_to_ifc.py on small synthetic CityGML files."""

import math
import unittest

import ifcopenshell

import support
from support import (assert_points_match, box, box_points, building, city_furniture,
                     geometry_points, gml_document, mm, multisurface, polygon, pset)

PSET = "BEGEES_CityGMLAttributes"
VERSIONS = {"4.3": "IFC4X3_ADD2", "4": "IFC4"}


def by_uuid(f, uuid):
    return [p for p in f.by_type("IfcProduct") if pset(p, PSET).get("objektUUID") == uuid]


class Coordinates(support.TempDirTestCase):
    """Every coordinate in the IFC is the raw value rounded to the nearest
    millimetre, whatever way the raw value is written."""

    # 0 and 3 decimals; 1 and 4 decimals; a negative height and 11 decimals.
    HOUSE = box(("150000", "150012.345"), ("6570000.5", "6570008.1234"), ("-2.5", "9.87654321098"))
    # Exponent notation, 6 decimals, values just either side of half a millimetre,
    # and one that rounds up into the next metre.
    ROAD = [("1.5002e5", "6570020.0004999", "0"), ("150040.123456", "6570020.0005001", "0"),
            ("150040.123456", "6570035.9999999", "0.25"), ("150020", "6570035.9999999", "0.25")]
    ROAD_HOLE = [("150025", "6570025", "0.1"), ("150030.0004", "6570025", "0.1"),
                 ("150030.0004", "6570030.00049", "0.1")]
    WALL_LINE = [("150050.5", "6570001.25", "0"), ("150060.75", "6570001.25", "0")]
    WALL = box(("150050.5", "150060.75"), ("6570001", "6570001.5"), ("0", "1.5"))

    RAW = box_points(HOUSE) + ROAD + ROAD_HOLE + WALL_LINE + box_points(WALL)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        gml = cls.write("input.gml", gml_document(
            building(uuid="house", lod2=cls.HOUSE),
            '<tran:Road gml:id="road"><tran:lod2MultiSurface>'
            f"{multisurface(polygon(cls.ROAD, cls.ROAD_HOLE))}</tran:lod2MultiSurface></tran:Road>",
            # CityFurniture comes as an LOD1 line and an LOD2 solid sharing one objektUUID.
            city_furniture("wall", "wall_LOD1", line=cls.WALL_LINE),
            city_furniture("wall", "wall_LOD2", solid=cls.WALL),
        ))
        cls.files = {}
        for version in VERSIONS:
            out = cls.tmp / f"out_{version}.ifc"
            result = support.run(support.GML_TO_IFC, gml, "-o", out, "--ifc-version", version)
            if result.returncode != 0:
                raise AssertionError(f"conversion failed:\n{result.stdout}\n{result.stderr}")
            cls.files[version] = ifcopenshell.open(str(out))

    def test_every_point_is_the_raw_value_rounded_to_mm(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                assert_points_match(self, geometry_points(f), self.RAW)

    def test_false_origin_is_the_minimum_corner(self):
        rounded = [mm(p) for p in self.RAW]
        expected = tuple(min(p[axis] for p in rounded) for axis in range(3))
        self.assertEqual(expected[2], -2.5)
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
                self.assertEqual(hole, {mm(p) for p in self.ROAD_HOLE})

    def test_furniture_line_and_solid_become_one_object(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                (wall,) = by_uuid(f, "wall")
                self.assertTrue(wall.is_a("IfcWall"))
                reps = {(r.RepresentationIdentifier, r.RepresentationType)
                        for r in wall.Representation.Representations}
                self.assertEqual(reps, {("Body", "Brep"), ("Axis", "Curve3D")})

    def test_schema_valid(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                self.assertEqual(f.schema_identifier, VERSIONS[version])
                self.assertEqual(support.validation_errors(f), [])


class Buildings(support.TempDirTestCase):
    """How buildings from the LOD0 and LOD2 files are combined. Parts of this
    describe current behaviour that TODO.md plans to change (decision A, phase 3);
    those tests say so and get updated with that work."""

    LOD2_BOX = box(("150000", "150010"), ("6570000", "6570010"), ("0", "12"))
    # Slightly off the LOD2 box, so a footprint point leaking into the IFC is caught.
    LOD0_RING = [("149999.5", "6569999.5", "0"), ("150010.5", "6569999.5", "0"),
                 ("150010.5", "6570010.5", "0"), ("149999.5", "6570010.5", "0")]
    ONLY_LOD0_RING = [("150020", "6570000", "0"), ("150025", "6570000", "0"),
                      ("150025", "6570005", "0")]
    PART_A = box(("150030", "150035"), ("6570000", "6570005"), ("0", "6"))
    PART_B = box(("150035", "150040"), ("6570000", "6570005"), ("0", "9"))
    ANONYMOUS = [box(("150050", "150052"), ("6570000", "6570002"), ("0", "3")),
                 box(("150060", "150062"), ("6570000", "6570002"), ("0", "3"))]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        lod2 = cls.write("lod2.gml", gml_document(
            building(uuid="shared", lod2=cls.LOD2_BOX,
                     extra="<gml:description>LOD2 record</gml:description>"),
            building(uuid="parted", parts=(building(tag="BuildingPart", uuid="part-a", lod2=cls.PART_A),
                                           building(tag="BuildingPart", uuid="part-b", lod2=cls.PART_B))),
            *(building(lod2=b) for b in cls.ANONYMOUS),
        ))
        lod0 = cls.write("lod0.gml", gml_document(
            building(uuid="shared", extra="<gml:description>LOD0 record</gml:description>",
                     parts=(building(tag="BuildingPart", uuid="shared-part", footprint=cls.LOD0_RING,
                                     extra="<trecim:metodIPlanTyp>Survey</trecim:metodIPlanTyp>"),)),
            building(uuid="only-lod0", footprint=cls.ONLY_LOD0_RING),
        ))
        out = cls.tmp / "out.ifc"
        result = support.run(support.GML_TO_IFC, lod0, lod2, "-o", out)
        if result.returncode != 0:
            raise AssertionError(f"conversion failed:\n{result.stdout}\n{result.stderr}")
        cls.f = ifcopenshell.open(str(out))

    def test_lod2_wins_and_lod0_attributes_do_not_leak(self):
        # Current behaviour, decision A in TODO.md is open. LOD0-only survey data
        # appearing on an LOD2 building was a real bug once.
        (b,) = by_uuid(self.f, "shared")
        attrs = pset(b, PSET)
        self.assertEqual(attrs.get("description"), "LOD2 record")
        self.assertNotIn("metodIPlanTyp", attrs)
        self.assertEqual([r.RepresentationType for r in b.Representation.Representations], ["Brep"])
        assert_points_match(self, geometry_points(self.f, [b]), box_points(self.LOD2_BOX))

    def test_building_with_only_lod0_keeps_its_footprint(self):
        (b,) = by_uuid(self.f, "only-lod0")
        self.assertEqual([r.RepresentationType for r in b.Representation.Representations],
                         ["SurfaceModel"])
        assert_points_match(self, geometry_points(self.f, [b]), self.ONLY_LOD0_RING)

    def test_building_parts_are_folded_into_the_building(self):
        # Current behaviour; phase 3 in TODO.md makes each part its own IfcBuilding.
        (b,) = by_uuid(self.f, "parted")
        self.assertEqual(by_uuid(self.f, "part-a") + by_uuid(self.f, "part-b"), [])
        assert_points_match(self, geometry_points(self.f, [b]),
                            box_points(self.PART_A) + box_points(self.PART_B))

    def test_buildings_without_ids_are_all_kept(self):
        self.assertEqual(len(self.f.by_type("IfcBuilding")), 5)

    def test_schema_valid(self):
        self.assertEqual(support.validation_errors(self.f), [])


class Transport(support.TempDirTestCase):
    """Roads, tracks and traffic areas in IFC 4.3 and IFC4, and trecim:Section."""

    SQUARE = [("150000", "6570000", "0"), ("150010", "6570000", "0"), ("150010", "6570010", "0")]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        surface = f"<tran:lod1MultiSurface>{multisurface(polygon(cls.SQUARE))}</tran:lod1MultiSurface>"
        gml = cls.write("transport.gml", gml_document(
            f'<tran:Road gml:id="road">{surface}'
            "<trecim:sectionOfRoad><trecim:Section/></trecim:sectionOfRoad></tran:Road>",
            f'<tran:Track gml:id="track">{surface}'
            "<trecim:intersectionOfTrack><trecim:Intersection/></trecim:intersectionOfTrack></tran:Track>",
            f'<tran:TrafficArea gml:id="area">{surface}</tran:TrafficArea>',
            "<trecim:Section/>",
        ))
        cls.files, cls.reports = {}, {}
        for version in VERSIONS:
            out = cls.tmp / f"out_{version}.ifc"
            result = support.run(support.GML_TO_IFC, gml, "-o", out, "--ifc-version", version)
            if result.returncode != 0:
                raise AssertionError(f"conversion failed:\n{result.stdout}\n{result.stderr}")
            cls.files[version] = ifcopenshell.open(str(out))
            cls.reports[version] = result.stdout

    @staticmethod
    def named(f, name):
        (product,) = [p for p in f.by_type("IfcProduct") if p.Name == name]
        return product

    def test_ifc43_roads_are_facilities_aggregated_into_the_site(self):
        f = self.files["4.3"]
        (site,) = f.by_type("IfcSite")
        aggregated = {o for r in site.IsDecomposedBy for o in r.RelatedObjects}
        contained = {e for r in site.ContainsElements for e in r.RelatedElements}
        road, track, area = (self.named(f, n) for n in ("road", "track", "area"))
        self.assertTrue(road.is_a("IfcRoad") and track.is_a("IfcRoad"))
        self.assertTrue(area.is_a("IfcPavement"))
        self.assertLessEqual({road, track}, aggregated)
        self.assertIn(area, contained)

    def test_ifc4_roads_are_civil_elements_with_object_type(self):
        f = self.files["4"]
        (site,) = f.by_type("IfcSite")
        contained = {e for r in site.ContainsElements for e in r.RelatedElements}
        for name, object_type in (("road", "Road"), ("track", "Track"), ("area", "TrafficArea")):
            with self.subTest(name=name):
                product = self.named(f, name)
                self.assertTrue(product.is_a("IfcCivilElement"))
                self.assertEqual(product.ObjectType, object_type)
                self.assertIn(product, contained)

    def test_sections_become_an_attribute(self):
        # Current behaviour; phase 3 in TODO.md makes a Section its own object.
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                self.assertEqual(pset(self.named(f, "road"), PSET).get("roadNetworkRole"), "Section")
                self.assertEqual(pset(self.named(f, "track"), PSET).get("roadNetworkRole"),
                                 "Intersection")
                self.assertRegex(self.reports[version], r"unhandled element type\) : 1 .*Section: 1")

    def test_schema_valid(self):
        for version, f in self.files.items():
            with self.subTest(ifc_version=version):
                self.assertEqual(support.validation_errors(f), [])


class InputValidation(support.TempDirTestCase):
    """Bad input stops the run before anything is written."""

    SQUARE = [("150000", "6570000", "0"), ("150010", "6570000", "0"), ("150010", "6570010", "0")]

    def footprint(self, uuid="b"):
        return building(uuid=uuid, footprint=self.SQUARE)

    def test_inputs_in_different_crs(self):
        a = self.write("crs_a.gml", gml_document(self.footprint(), srs="EPSG:3011"))
        b = self.write("crs_b.gml", gml_document(self.footprint(), srs="EPSG:3010"))
        out = self.tmp / "crs.ifc"
        self.assertFailsWithoutOutput(support.run(support.GML_TO_IFC, a, b, "-o", out), out,
                                      "disagree on CRS")

    def test_no_crs(self):
        gml = self.write("no_crs.gml", gml_document(self.footprint(), srs=None))
        out = self.tmp / "no_crs.ifc"
        self.assertFailsWithoutOutput(support.run(support.GML_TO_IFC, gml, "-o", out), out,
                                      "refusing to guess")

    def test_doctype(self):
        gml = self.write("doctype.gml", gml_document(
            self.footprint(), prolog='<!DOCTYPE core:CityModel [<!ENTITY a "x">]>\n'))
        out = self.tmp / "doctype.ifc"
        self.assertFailsWithoutOutput(support.run(support.GML_TO_IFC, gml, "-o", out), out,
                                      "DOCTYPE")

    def test_not_well_formed(self):
        gml = self.write("broken.gml", gml_document(self.footprint())[:-20])
        out = self.tmp / "broken.ifc"
        self.assertFailsWithoutOutput(support.run(support.GML_TO_IFC, gml, "-o", out), out,
                                      "not well-formed")

    def test_unreadable_creation_date(self):
        gml = self.write("bad_date.gml", gml_document(building(
            uuid="b", footprint=self.SQUARE, extra="<core:creationDate>27/03/2026</core:creationDate>")))
        out = self.tmp / "bad_date.ifc"
        self.assertFailsWithoutOutput(support.run(support.GML_TO_IFC, gml, "-o", out), out,
                                      "core:creationDate '27/03/2026' is not an ISO 8601 date")

    def test_true_north_for_an_unknown_crs(self):
        gml = self.write("unknown_crs.gml", gml_document(self.footprint(), srs="EPSG:99999"))
        out = self.tmp / "unknown_crs.ifc"
        self.assertFailsWithoutOutput(
            support.run(support.GML_TO_IFC, gml, "-o", out, "--true-north"), out,
            "could not compute true north")

    def test_non_finite_coordinates_are_rejected_and_counted(self):
        # Current behaviour; phase 2 in TODO.md makes this stop the run instead.
        bad = [("nan", "6570000", "0"), ("150010", "inf", "0"), ("150010", "6570010", "0")]
        gml = self.write("nan.gml", gml_document(self.footprint("good"),
                                                 building(uuid="bad", footprint=bad)))
        out = self.tmp / "nan.ifc"
        result = support.run(support.GML_TO_IFC, gml, "-o", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"Rejected coordinate lists\s*: 1")
        f = ifcopenshell.open(str(out))
        self.assertEqual(support.map_origin(f), (150000.0, 6570000.0, 0.0))
        assert_points_match(self, geometry_points(f), self.SQUARE)


class TimeStamps(support.TempDirTestCase):
    """The file's time stamps are the data's own date, never the current time."""

    SQUARE = [("150000", "6570000", "0"), ("150010", "6570000", "0"), ("150010", "6570010", "0")]

    def convert(self, name, *dates):
        """Converts one file per entry in dates (None: a file without a date)."""
        files = []
        for i, date in enumerate(dates):
            extra = f"<core:creationDate>{date}</core:creationDate>" if date else ""
            files.append(self.write(f"{name}_{i}.gml", gml_document(
                building(uuid=f"{name}{i}", footprint=self.SQUARE, extra=extra))))
        out = self.tmp / f"{name}.ifc"
        result = support.run(support.GML_TO_IFC, *files, "-o", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        f = ifcopenshell.open(str(out))
        (history,) = f.by_type("IfcOwnerHistory")
        return f.header.file_name.time_stamp, history.CreationDate, result.stderr

    def test_latest_date_across_all_files(self):
        stamp, created, stderr = self.convert("latest", "2026-03-27", "2026-03-30", None)
        self.assertEqual(stamp, "2026-03-30T00:00:00+00:00")
        self.assertEqual(created, 1774828800)
        self.assertNotIn("Warning", stderr)

    def test_date_with_time_zone(self):
        stamp, created, _ = self.convert("zone", "2026-03-30+02:00")
        self.assertEqual(stamp, "2026-03-30T00:00:00+02:00")
        self.assertEqual(created, 1774828800 - 2 * 3600)

    def test_no_date_warns_and_writes_the_placeholder(self):
        stamp, created, stderr = self.convert("none", None)
        self.assertEqual(stamp, "1970-01-01T00:00:00+00:00")
        self.assertEqual(created, 0)
        self.assertIn("Warning: no core:creationDate", stderr)


class TrueNorth(support.TempDirTestCase):
    """TrueNorth: grid north by default, the real direction with --true-north."""

    # Near Haparanda in SWEREF 99 TM, where grid and true north are 8.3° apart.
    EPSG = 3006
    CORNER = (915000.0, 7325000.0)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        e, n = cls.CORNER
        cls.gml = cls.write("north.gml", gml_document(
            building(uuid="b", lod2=box((f"{e}", f"{e + 40}"), (f"{n}", f"{n + 20}"), ("0", "10"))),
            srs=f"EPSG:{cls.EPSG}"))

    def convert(self, *flags):
        out = self.tmp / f"north{'_'.join(flags)}.ifc"
        result = support.run(support.GML_TO_IFC, self.gml, "-o", out, *flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        return ifcopenshell.open(str(out))

    def test_grid_north_by_default(self):
        f = self.convert()
        (context,) = [c for c in f.by_type("IfcGeometricRepresentationContext")
                      if not c.is_a("IfcGeometricRepresentationSubContext")]
        self.assertEqual(tuple(context.TrueNorth.DirectionRatios), (0.0, 1.0))

    def test_true_north_matches_the_meridian_convergence_at_the_centre(self):
        f = self.convert("--true-north")
        e, n = self.CORNER
        expected = support.meridian_convergence(self.EPSG, e + 20, n + 10)
        self.assertGreater(expected, 8)
        self.assertAlmostEqual(support.true_north_angle(f), expected, delta=1e-6)
        # TrueNorth is information only: the geometry must not move.
        self.assertEqual(support.map_origin(f), (e, n, 0.0))
        self.assertFalse(math.isnan(support.true_north_angle(f)))


if __name__ == "__main__":
    unittest.main()
