# To do

Planned and open work for both pipelines, most important first. When an item lands, tick it and
move any lasting explanation into the relevant README or [GEOREFERENCING.md](GEOREFERENCING.md).

## 1. Raw input matches the IFC 1:1

**Goal (decided 2026-12-02):** every run reproduces the raw input in the IFC exactly, every time.

- **In scope:** bit-exact coordinates; every raw object as its own IFC object; identical input gives
  an identical file.
- **Out of scope, deliberately:** attribute values as their exact original text. Typed IFC values
  are more useful (`"ja"` becomes `IfcBoolean` true). The gaps this leaves are listed under
  [Later: attribute gaps](#later-attribute-gaps).

**Where it stands** (measured on the test data, 2026-12-02):

| | GML2IFC | Detaljplan2IFC |
|---|---|---|
| Distinct raw points bit-exact in the IFC | 1 188 of 1 970: 546 rounded (≤ 0.5 mm), 236 not written | 0 of 231: all rounded to the millimetre |
| Raw objects without their own IFC object | LOD0 footprints of the 8 buildings that also have LOD2; 10 BuildingParts; 8 `trecim:Section` | none found |
| Same input run twice | different file: random GlobalIds and the current time | same |
| Automated tests | none | none |

### Decisions needed before phases 3 and 4

- [ ] **A. A building in both the LOD0 and the LOD2 file: one IFC object or two?**
  Recommended: one `IfcBuilding` with LOD2 as the `Body` representation and LOD0 as a separate
  `FootPrint` representation, and each file's attributes in their own property set, so LOD0
  survey data never mixes with LOD2 data. The alternative, two overlapping buildings with the same
  `objektUUID`, doubles quantities and confuses users.
- [ ] **B. Which timestamp to write?** Today it is the current time, so every run differs.
  Recommended: the data's own date (latest `creationDate` in the GML, `versionGiltigFran` in the
  detaljplan). Alternative: a fixed constant.

### Phase 1: self-check and tests

- [ ] **Self-check in both converters.** Write to a temporary file, re-open the IFC, re-read the raw
  input independently, and confirm that every raw ring and line appears bit-exact (after
  `IfcMapConversion`) in its own IFC object, and that every raw object exists exactly once with
  nothing extra. On a mismatch, stop, name the object and file, and leave no output file. No option
  to skip it.
- [ ] **`tests/` with the standard library's `unittest`** and small synthetic input files committed
  to the repo: negative heights, 4+ decimals, holes, BuildingParts, LOD0 + LOD2, Sections, objects
  without IDs, `nan`, conflicting CRS.
- [ ] **End-to-end test on the real test data** that runs only when the local `raw/` data is present (it is
  third-party data and not in the repo).

### Phase 2: bit-exact coordinates

- [ ] Remove the millimetre rounding in `VertexStore.add` (both pipelines); merge only identical
  points.
- [ ] False origin: the exact minimum corner for easting and northing, and **0 for height**.
  Subtracting the origin is only guaranteed exact when a coordinate lies between 1× and 2× the
  origin, which holds for SWEREF eastings/northings on a site but not for small heights.
- [ ] Detaljplan2IFC stage 1 writes CityJSON 1.0 **without** `transform` (plain decimal vertices,
  allowed in 1.0); stage 2 accepts both forms. Cost: the CityJSON output can no longer move to 1.1
  as is.
- [ ] Bad coordinates (`nan`, `inf`, broken lists) **stop the run** in both pipelines, with a
  message naming the file and object, instead of being skipped and counted.
- [ ] Update [GEOREFERENCING.md](GEOREFERENCING.md): precision budget, "How the false origin is
  set" (steps 1 and 3), height origin.

### Phase 3: every raw object as its own IFC object

- [ ] BuildingParts become their own `IfcBuilding` (`CompositionType` `PARTIAL`) aggregated under
  the parent building, with their own geometry and property set. Valid in IFC 4.3 and IFC4.
- [ ] LOD0 kept alongside LOD2, and CityFurniture's LOD1 alongside LOD2, as decided in A.
- [ ] `trecim:Section` becomes an `IfcCivilElement` without geometry, carrying its attributes (new
  `schema.json` entry).
- [ ] CityGML types the script doesn't know (vegetation, water, land use, …) are converted with the
  `default` class and generically read geometry instead of being skipped. Geometry encodings the
  reader can't interpret (`gml:pos`, `xlink:href`, curves) stop the run, naming the object.
- [ ] Detaljplan2IFC: a second plan boundary, an unrecognised geometry type, or conflicting
  `koordinatsystemPlan` values stop the run (all three are warnings today).

### Phase 4: identical file for identical input

- [ ] **Deterministic GlobalIds** from `objektUUID` / `objektidentitet` / `gml:id`, or else from the
  input file's content hash plus the object's position. Property sets and relationships derive
  theirs from their owner. This also keeps BCF issues and model comparisons working across re-runs.
- [ ] Sort the input files, so argument order doesn't change the output.
- [ ] Timestamps as decided in B.
- [ ] Test that converts the same input twice and compares the files byte for byte.

## 2. True north (in progress)

Both pipelines write `TrueNorth = (0, 1)` (grid north). The error is 0.08° at the test site but up to
8.5° for SWEREF 99 TM input. Design, prototype and spec quotes:
[GEOREFERENCING.md § In progress: true north](GEOREFERENCING.md#in-progress-true-north).

- [ ] Decide: if `pyproj` can't compute it, stop the run (recommended) or fall back to (0, 1)?
- [ ] Decide: compute at the centre of the extent (recommended) or at the false origin?
- [ ] Implement in `create_context` in both converters and print it in the console report.
- [ ] Verify: read back with `ifcopenshell.util.geolocation.get_true_north()`, schema-validate,
  unit-test at Haparanda in EPSG:3006 (expect +8.34°), and check in Revit and Archicad.

## 3. Compatibility checks in BIM tools

- [ ] **`IfcMapConversion` in Revit and Archicad.** Each model has its own false origin, so the two
  pipelines' models line up only in tools that honour it. Load one model from each pipeline and
  compare against `ifc_viewer.py`.
- [ ] **`IfcSpatialZone` import in Revit**, which unblocks the paused item below.

## 4. Blocked

- [ ] **Hole orientation in Detaljplan2IFC.** `GeometryBuilder.build_face()` in
  `lm_cityjson_to_ifc.py` marks every ring, outer and holes, `Orientation=True`. Probably correct,
  but unverified: no detaljplan test file with a hole exists yet. Once one does: (1) compare the
  hole ring's winding with the outer ring's (shoelace formula); (2) tessellate the result with
  `ifcopenshell.geom` and confirm the face area shrinks by about the hole's area; (3) only then
  decide whether `Orientation` must be computed per ring. The test site's GML has 3 polygons with
  holes, which can be used to check GML2IFC in the meantime.

## 5. Paused

- [ ] **`IfcSpatialZone` for the three bestämmelse types** (now `IfcGeographicElement` /
  `IfcCivilElement`). Semantically better, since they are legal zones rather than physical
  elements, but waiting for the Revit check above. When resumed, it is three `ifc_class` values in
  `Detaljplan2IFC/schema.json`.

## Later: attribute gaps

Deliberately outside the 1:1 guarantee (see section 1), kept here so the choice stays visible.
Counts are from the test data.

- [ ] Detaljplan2IFC: `bestammelsevarde` is flattened to its value, so `beskrivning`, `vardetyp`
  and `enhet` are lost from their object; `bestammelsevarde.datatyp` (70 values), `geometri.typ`
  (78) and `geometri.dimension` are not kept.
- [ ] GML2IFC: `codeSpace` (945) and `gml:id` (858) XML attributes are not kept; appearance data
  (`target`, `diffuseColor`, `isFront`, `theme`) is dropped; `gml:name` (10) and descriptions (8)
  are missing; 76 `informationSystem` values are lost because `ext_` property names are
  sanitised in a way that loses information. BuildingPart `objektUUID`s (10) are covered by
  phase 3.

## Small fixes

- [ ] GML2IFC's `deg_to_compound` lacks the seconds carry that Detaljplan2IFC's version has, so it
  can write 1 000 000 microseconds in `RefLatitude`/`RefLongitude`. Informational only, never
  geometry.

## Ideas, not started

- [ ] **Extract GML data with a GeoJSON polygon.** Open questions before design: the selection rule
  (intersects, fully within, or centroid within); the output (a GML subset, IFC, or a table); the
  GeoJSON's CRS (RFC 7946 GeoJSON is WGS 84, so reproject it or require the same EPSG as the GML);
  2D or 3D test.
- [ ] **Viewer extras** (parked, nice to have): object tree, click to select, hide/show, attribute
  panel.
