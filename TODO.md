# To do

Planned and open work for both pipelines, most important first. When an item lands, tick it and
move any lasting explanation into the relevant README or [GEOREFERENCING.md](GEOREFERENCING.md).

## 1. Raw input matches the IFC 1:1

**Goal (decided 2026-12-02, coordinates revised 2026-12-04):** every run reproduces the raw input
in the IFC, every time, with every object present and every coordinate exactly as specified below.

- **In scope:** every coordinate equals the raw value rounded to the nearest millimetre; every raw
  object as its own IFC object; identical input gives an identical file.
- **Out of scope, deliberately:**
  - Bit-exact coordinates. Millimetres are kept: the worst case is 0.5 mm per axis per point, and
    the model as a whole does not shift. Going exact remains an option, described in
    [GEOREFERENCING.md](GEOREFERENCING.md#sub-millimetre-precision).
  - Attribute values as their exact original text. Typed IFC values are more useful (`"ja"`
    becomes `IfcBoolean` true). The gaps this leaves are listed under
    [Later: attribute gaps](#later-attribute-gaps).

**Where it stands** (measured on the test data, 2026-12-02):

| | GML2IFC | Detaljplan2IFC |
|---|---|---|
| Distinct raw points in the IFC | 1 734 of 1 970, all within the 0.5 mm rounding; 236 not written | 231 of 231, all within the 0.5 mm rounding |
| Raw objects without their own IFC object | LOD0 footprints of the 8 buildings that also have LOD2; 10 BuildingParts; 8 `trecim:Section` | none found |
| Same input run twice | different file: random GlobalIds (the time stamps are fixed since 2026-12-08) | same as GML2IFC |
| Automated tests | [`unittests/`](unittests/README.md), since 2026-12-08 | same as GML2IFC |

### Decisions needed before phases 3 and 4

- [ ] **A. A building in both the LOD0 and the LOD2 file: one IFC object or two?**
  Recommended: one `IfcBuilding` with LOD2 as the `Body` representation and LOD0 as a separate
  `FootPrint` representation, and each file's attributes in their own property set, so LOD0
  survey data never mixes with LOD2 data. The alternative, two overlapping buildings with the same
  `objektUUID`, doubles quantities and confuses users.
- [x] **B. Which timestamp to write?** Decided 2026-12-04: **the data's own date**, instead of the
  current time, which makes every run differ. Applies to `IfcOwnerHistory.CreationDate` and the
  file header's time stamp. Implemented 2026-12-08.
  - GML2IFC: the latest `core:creationDate` across all input files. In the test data these are
    dates without a time (`2026-03-27`, `2026-03-30`), and the transport file has none.
  - Detaljplan2IFC: `versionGiltigFran` of the plan boundary (`detaljplan` feature), e.g.
    `2026-08-17T14:22:22.5344983+02:00`. The provisions carry none in the test data.
  - [x] No date at all (e.g. the transport file on its own): a warning, and the fixed placeholder
    `1970-01-01T00:00:00+00:00` (decided 2026-12-08). A date without a time counts as midnight
    UTC, and a date that can't be read stops the run.

### Phase 1: self-check and tests

- [ ] **Self-check in both converters.** Write to a temporary file, re-open the IFC, re-read the raw
  input independently, and confirm that every raw ring and line appears in its own IFC object
  (after `IfcMapConversion`) as the raw value rounded to the nearest millimetre, and that every raw
  object exists exactly once with nothing extra. Points are compared against that expected value,
  not just "within 0.5 mm", so a systematic shift can't slip through. On a mismatch, stop, name the
  object and file, and leave no output file. No option to skip it.
- [x] **[`unittests/`](unittests/README.md) with the standard library's `unittest`** (2026-12-08).
  The tests write their own small synthetic inputs rather than reading committed files. Covered:
  negative heights; coordinates with 0–11 decimals and in exponent notation; holes;
  BuildingParts; LOD0 + LOD2; Sections; objects without IDs; `nan` and `inf`; conflicting and
  missing CRS; DOCTYPE; time stamps; true north; `IfcSpatialZone`. Each check was confirmed to
  fail against a deliberately broken converter (e.g. a 0.4 mm shift, centimetre rounding, a
  dropped hole).
- [ ] Test for edges shorter than a millimetre, once phase 2 decides between stopping and dropping.
- [x] **End-to-end test on the real test data** that runs only when the local `raw/` data is
  present (it is third-party data and not in the repo).

### Phase 2: coordinate handling

- [ ] Bad coordinates (`nan`, `inf`, broken lists) **stop the run** in both pipelines, with a
  message naming the file and object, instead of being skipped and counted.
- [ ] **Edges shorter than a millimetre.** Points closer together than that can merge when
  rounded, and an edge that collapses to zero length leaves a degenerate face. None occur in the
  test data (shortest edge 3 mm). Decide: stop the run (recommended, in line with failing early) or
  drop the repeated point.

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
- [x] Timestamps from the data's own date, as decided in B (2026-12-08).
- [ ] Test that converts the same input twice and compares the files byte for byte.

## 2. True north

Grid north `(0, 1)` is off from true north by 0.08° at the test site and up to 8.5° for SWEREF 99
TM input. Implemented 2026-12-04 as the opt-in flag `--true-north`; details in
[GEOREFERENCING.md § True north](GEOREFERENCING.md#true-north).

- [x] Decided: if `pyproj` can't compute it, the run stops (no fallback to grid north).
- [x] Decided: computed at the centre of the extent, not the false origin.
- [x] Decided: opt-in flag, grid north stays the default until BIM tools are checked.
- [x] Implemented in both converters, printed in the console report.
- [x] Verified: matches `pyproj`'s meridian convergence, reads back with
  `ifcopenshell.util.geolocation.get_true_north()`, schema-valid in IFC 4.3 and IFC4, Haparanda in
  EPSG:3006 gives +8.35°, failures stop the run with no file.
- [ ] **Check a `--true-north` file in Revit and Archicad**: does either rotate the model by
  `TrueNorth`? (Part of section 3.)
- [ ] If neither does, make true north the default (e.g. a `--grid-north` opt-out instead).

## 3. Compatibility checks in BIM tools

- [ ] **`IfcMapConversion` in Revit and Archicad.** Each model has its own false origin, so the two
  pipelines' models line up only in tools that honour it. Load one model from each pipeline and
  compare against `ifc_viewer.py`.
- [ ] **`TrueNorth` in Revit and Archicad.** Load a `--true-north` file and check that the model
  is not rotated. Decides whether true north can become the default (section 2).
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
