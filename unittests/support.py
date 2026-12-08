"""Shared helpers for the tests: run a converter, read an IFC file back, and build
small synthetic inputs. Standard library plus the pipelines' own dependencies
(ifcopenshell, pyproj); see README.md in this folder."""

import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ifcopenshell
import ifcopenshell.validate

ROOT = Path(__file__).resolve().parent.parent
GML_TO_IFC = ROOT / "GML2IFC" / "gml_to_ifc.py"
DETALJPLAN_TO_CITYJSON = ROOT / "Detaljplan2IFC" / "lm_detaljplan_to_cityjson.py"
CITYJSON_TO_IFC = ROOT / "Detaljplan2IFC" / "lm_cityjson_to_ifc.py"
DETALJPLAN_SCHEMA = ROOT / "Detaljplan2IFC" / "schema.json"

#: An IFC coordinate counts as the raw value rounded to the nearest millimetre when
#: it is within this many metres of it. Leaves room for float noise only, so a
#: systematic shift of even a micrometre fails.
TOLERANCE = 1e-6


def run(script: Path, *args) -> subprocess.CompletedProcess:
    """Runs a converter the way a user would, with this interpreter."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True,
                          text=True, encoding="utf-8", env=env, cwd=ROOT)


def load_module(path: Path):
    """Imports a converter script as a module, for testing single functions."""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TempDirTestCase(unittest.TestCase):
    """A test class with its own temporary folder, self.tmp, for inputs and outputs."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp = Path(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def write(cls, name: str, text: str) -> Path:
        path = cls.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def assertFailsWithoutOutput(self, result, output: Path, message: str | None = None):
        """The run stopped with an error and left no output file behind."""
        self.assertNotEqual(result.returncode, 0, f"run did not fail:\n{result.stdout}")
        self.assertFalse(output.exists(), "a failed run left an output file")
        if message:
            self.assertIn(message, result.stderr)


# ── Reading an IFC file back ──────────────────────────────────────────────────

def map_origin(f) -> tuple[float, float, float]:
    """The false origin from the file's one IfcMapConversion, after checking it
    carries no rotation or scale, so that map coordinate = local + origin."""
    (mc,) = f.by_type("IfcMapConversion")
    if (mc.XAxisAbscissa, mc.XAxisOrdinate, mc.Scale) != (1.0, 0.0, 1.0):
        raise AssertionError(f"IfcMapConversion rotates or scales: {mc}")
    return mc.Eastings, mc.Northings, mc.OrthogonalHeight or 0.0


def _is_identity(placement) -> bool:
    return (tuple(placement.Location.Coordinates) == (0.0, 0.0, 0.0)
            and (placement.Axis is None or tuple(placement.Axis.DirectionRatios) == (0.0, 0.0, 1.0))
            and (placement.RefDirection is None
                 or tuple(placement.RefDirection.DirectionRatios) == (1.0, 0.0, 0.0)))


def geometry_points(f, products=None) -> list[tuple[float, float, float]]:
    """Every point of the given products' geometry (default: all products) in map
    coordinates. Checks first that no placement moves the geometry, since the
    sum local + origin would otherwise not be the map coordinate."""
    origin = map_origin(f)
    for context in f.by_type("IfcGeometricRepresentationContext"):
        if context.WorldCoordinateSystem and not _is_identity(context.WorldCoordinateSystem):
            raise AssertionError(f"context is not at the origin: {context}")
    points = []
    for product in (f.by_type("IfcProduct") if products is None else products):
        if not product.Representation:
            continue
        placement = product.ObjectPlacement
        if placement.PlacementRelTo is not None or not _is_identity(placement.RelativePlacement):
            raise AssertionError(f"{product} has a placement that moves it")
        for rep in product.Representation.Representations:
            for item in rep.Items:
                for e in f.traverse(item):
                    if e.is_a("IfcCartesianPoint"):
                        points.append(tuple(c + o for c, o in zip(e.Coordinates, origin)))
    return points


def mm(point) -> tuple[float, ...]:
    """A point rounded to the nearest millimetre: what the IFC must contain."""
    return tuple(round(float(c), 3) for c in point)


def assert_points_match(test, ifc_points, raw_points, every_raw_point=True):
    """Every IFC point equals a raw point rounded to the nearest millimetre
    (within TOLERANCE), and, if every_raw_point, every raw point is present."""
    expected = {mm(p) for p in raw_points}
    found = set()
    for p in ifc_points:
        key = mm(p)
        off = max(abs(a - b) for a, b in zip(p, key))
        test.assertLessEqual(off, TOLERANCE, f"IFC point {p} is {off} m off the millimetre grid")
        test.assertIn(key, expected, f"IFC point {p} matches no raw point rounded to the millimetre")
        found.add(key)
    if every_raw_point:
        missing = expected - found
        test.assertFalse(missing, f"{len(missing)} raw point(s) missing from the IFC, e.g. "
                                  f"{sorted(missing)[:3]}")


def validation_errors(f) -> list:
    """ifcopenshell's schema validation of a file: [] when valid."""
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    return log.statements


def pset(product, name: str) -> dict:
    """The named property set of a product as {property: value}."""
    for rel in product.IsDefinedBy:
        if rel.is_a("IfcRelDefinesByProperties") and rel.RelatingPropertyDefinition.Name == name:
            return {p.Name: p.NominalValue.wrappedValue
                    for p in rel.RelatingPropertyDefinition.HasProperties}
    return {}


def true_north_angle(f) -> float:
    """TrueNorth as degrees from grid north, anticlockwise positive."""
    (context,) = [c for c in f.by_type("IfcGeometricRepresentationContext")
                  if not c.is_a("IfcGeometricRepresentationSubContext")]
    x, y = context.TrueNorth.DirectionRatios[:2]
    return math.degrees(math.atan2(-x, y))


def meridian_convergence(epsg: int, easting: float, northing: float) -> float:
    """pyproj's meridian convergence in degrees at a grid point: the angle the
    TrueNorth vector must show."""
    from pyproj import Proj, Transformer
    lon, lat = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True) \
        .transform(easting, northing)
    return Proj(f"EPSG:{epsg}").get_factors(lon, lat).meridian_convergence


# ── Synthetic CityGML ─────────────────────────────────────────────────────────
# Coordinates are given as strings, so a test controls exactly how they are
# written in the file (number of decimals, exponent notation, ...).

_GML_NAMESPACES = (
    'xmlns:core="http://www.opengis.net/citygml/2.0" '
    'xmlns:gml="http://www.opengis.net/gml" '
    'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
    'xmlns:frn="http://www.opengis.net/citygml/cityfurniture/2.0" '
    'xmlns:tran="http://www.opengis.net/citygml/transportation/2.0" '
    'xmlns:trecim="3CIM-Sweden/2.0"'
)


def gml_document(*members: str, srs: str | None = "EPSG:3011", prolog: str = "") -> str:
    """A CityModel with one cityObjectMember per member. srs goes on the
    document's gml:Envelope only; None leaves the file without any srsName."""
    envelope = (f'<gml:boundedBy><gml:Envelope srsName="{srs}" srsDimension="3">'
                f'<gml:lowerCorner>0 0 0</gml:lowerCorner><gml:upperCorner>0 0 0</gml:upperCorner>'
                f'</gml:Envelope></gml:boundedBy>') if srs else ""
    body = "".join(f"<core:cityObjectMember>{m}</core:cityObjectMember>" for m in members)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n{prolog}'
            f'<core:CityModel {_GML_NAMESPACES}>{envelope}{body}</core:CityModel>\n')


def pos_list(points) -> str:
    return " ".join(" ".join(p) for p in points)


def ring(points) -> str:
    """A closed gml:LinearRing; the first point is repeated at the end here."""
    return (f"<gml:LinearRing><gml:posList>{pos_list(list(points) + [points[0]])}"
            f"</gml:posList></gml:LinearRing>")


def polygon(exterior, *holes) -> str:
    interiors = "".join(f"<gml:interior>{ring(h)}</gml:interior>" for h in holes)
    return f"<gml:Polygon><gml:exterior>{ring(exterior)}</gml:exterior>{interiors}</gml:Polygon>"


def surface_members(polygons) -> str:
    return "".join(f"<gml:surfaceMember>{p}</gml:surfaceMember>" for p in polygons)


def multisurface(*polygons) -> str:
    return f"<gml:MultiSurface>{surface_members(polygons)}</gml:MultiSurface>"


def box(xs, ys, zs) -> dict[str, list[list[tuple]]]:
    """The six faces of an axis-aligned box as rings of corner points, keyed by
    CityGML semantic surface: xs, ys, zs are (min, max) coordinate strings."""
    def c(i, j, k):
        return xs[i], ys[j], zs[k]
    return {
        "GroundSurface": [[c(0, 0, 0), c(0, 1, 0), c(1, 1, 0), c(1, 0, 0)]],
        "RoofSurface": [[c(0, 0, 1), c(1, 0, 1), c(1, 1, 1), c(0, 1, 1)]],
        "WallSurface": [[c(0, 0, 0), c(1, 0, 0), c(1, 0, 1), c(0, 0, 1)],
                        [c(1, 0, 0), c(1, 1, 0), c(1, 1, 1), c(1, 0, 1)],
                        [c(1, 1, 0), c(0, 1, 0), c(0, 1, 1), c(1, 1, 1)],
                        [c(0, 1, 0), c(0, 0, 0), c(0, 0, 1), c(0, 1, 1)]],
    }


def box_points(faces) -> list[tuple]:
    return [p for rings in faces.values() for r in rings for p in r]


def bounded_by(faces) -> str:
    """bldg:boundedBy elements holding LOD2 surfaces, as from box()."""
    return "".join(
        f"<bldg:boundedBy><bldg:{tag}><bldg:lod2MultiSurface>"
        f"{multisurface(*[polygon(r) for r in rings])}"
        f"</bldg:lod2MultiSurface></bldg:{tag}></bldg:boundedBy>"
        for tag, rings in faces.items())


def building(uuid: str | None = None, gml_id: str | None = None, lod2=None, footprint=None,
             parts: tuple[str, ...] = (), extra: str = "", tag: str = "Building") -> str:
    """A bldg:Building (or BuildingPart, with tag=) with optional LOD2 faces
    (from box()), an LOD0 footprint ring, BuildingPart elements and extra child
    XML such as attributes."""
    attrs = f' gml:id="{gml_id}"' if gml_id else ""
    xml = f"<bldg:{tag}{attrs}>{extra}"
    if uuid:
        xml += f"<trecim:objektUUID>{uuid}</trecim:objektUUID>"
    if footprint:
        xml += f"<bldg:lod0FootPrint>{multisurface(polygon(footprint))}</bldg:lod0FootPrint>"
    if lod2:
        xml += bounded_by(lod2)
    xml += "".join(f"<bldg:consistsOfBuildingPart>{p}</bldg:consistsOfBuildingPart>" for p in parts)
    return xml + f"</bldg:{tag}>"


def city_furniture(uuid: str, gml_id: str, line=None, solid=None,
                   class_function=("50000", "51101")) -> str:
    """A frn:CityFurniture with an LOD1 line (points) and/or an LOD2 solid
    (faces from box()). The default class|function is a retaining wall."""
    xml = (f'<frn:CityFurniture gml:id="{gml_id}"><trecim:objektUUID>{uuid}</trecim:objektUUID>'
           f"<frn:class>{class_function[0]}</frn:class><frn:function>{class_function[1]}</frn:function>")
    if line:
        xml += (f"<frn:lod1Geometry><gml:LineString><gml:posList>{pos_list(line)}</gml:posList>"
                f"</gml:LineString></frn:lod1Geometry>")
    if solid:
        faces = [polygon(r) for rings in solid.values() for r in rings]
        xml += (f"<frn:lod2Geometry><gml:Solid><gml:exterior><gml:CompositeSurface>"
                f"{surface_members(faces)}</gml:CompositeSurface></gml:exterior></gml:Solid>"
                f"</frn:lod2Geometry>")
    return xml + "</frn:CityFurniture>"


# ── Synthetic Lantmäteriet detaljplan ─────────────────────────────────────────

def detaljplan_feature(fid: str, feature_type: str, geometries=(), plan=None,
                       crs: str | None = "EPSG:3011", **properties) -> dict:
    """One feature. geometries are (geometri.typ, GeoJSON position) pairs for
    bestammelsegeometri; plan is the boundary polygon's coordinates."""
    def geometri(typ, position):
        g = {"typ": typ, "position": position}
        if crs:
            g["koordinatsystemPlan"] = crs
        return {"geometri": g}
    props = {"objektidentitet": fid, "feature:typ": feature_type, **properties}
    if geometries:
        props["bestammelsegeometri"] = [geometri(t, p) for t, p in geometries]
    if plan:
        props["plangeometri"] = [geometri("yta", {"type": "Polygon", "coordinates": plan})]
    return {"type": "Feature", "id": fid, "geometry": None, "properties": props}


def detaljplan_document(*features) -> dict:
    return {"type": "FeatureCollection", "features": list(features)}


def write_json(path: Path, data, **kwargs) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False, **kwargs), encoding="utf-8")
    return path
