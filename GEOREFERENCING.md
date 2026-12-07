# Georeferencing

How both pipelines place their IFC output on the map, why it is done this way, and what to
change if a requirement changes. Every number below comes from running the current code on the
test data for one city block in Stockholm (SWEREF 99 18 00 / EPSG:3011), called *the test site*.

## In short

- **Nothing is reprojected, rotated or scaled.** The IFC stays in the SWEREF 99 zone the supplier
  delivered, read from the input file itself.
- **Geometry is stored relative to a false origin**, the minimum corner of the data's own extent
  (see [How the false origin is set](#how-the-false-origin-is-set)). `IfcMapConversion` and
  `IfcProjectedCRS` record that origin and the CRS, so any reader gets map coordinates back by
  adding one number per axis.
- **The only loss is a millimetre rounding when coordinates are read** (at most 0.5 mm). Everything
  after that is exact. See [Precision budget](#precision-budget).
- **True north is opt-in.** By default `TrueNorth` is grid north, which can be off by up to 8.5°
  depending on the input CRS. `--true-north` writes the real direction. See
  [True north](#true-north).

## The chain, step by step

```
GML2IFC (one step)
  .gml  srsName="EPSG:3011" ──────────► which CRS ─────────────────────────┐
        gml:posList  E N H ──────────► vertices in map coordinates         │
                                         └─ min corner = false origin ──┐  │
        vertex − origin ─────────────► IfcCartesianPoint (local)        │  │
                                       IfcMapConversion  (the origin) ◄─┘  │
                                       IfcProjectedCRS   ("EPSG:3011") ◄───┘

Detaljplan2IFC (two steps): the same, with a CityJSON file in between that carries
  the CRS (metadata.referenceSystem) and the origin (transform.translate)
```

### How the false origin is set

Both pipelines set the false origin in the same five steps. The tables below give the function for
each one.

1. **Read and round.** Every coordinate is rounded to the nearest millimetre as soon as it is read,
   and points that become identical are merged. This comes first, so every later step works on
   rounded values.
2. **Find the extent.** The lowest and highest easting, northing and height across all the rounded
   points. GML2IFC takes a single extent over all input files combined.
3. **Take the minimum corner.** The false origin is (lowest easting, lowest northing, lowest
   height). Because it comes from rounded points, it is itself a whole-millimetre value.
   `--false-origin E N [H]` replaces steps 2 and 3 with a value you supply; H defaults to 0.
4. **Subtract.** Each point minus the origin is the local coordinate written to `IfcCartesianPoint`.
   Every placement is at (0, 0, 0) with no rotation, so nothing else moves the geometry.
5. **Record.** The origin is written to `IfcMapConversion` (`Eastings`, `Northings`,
   `OrthogonalHeight`). Any reader gets back to map coordinates by adding it: map = local + origin.
   The origin is also converted to latitude/longitude for `IfcSite`.

Detaljplan2IFC splits this across its two stages. Stage 1 does steps 1–3 and stores the corner as
CityJSON `transform.translate`. Stage 2 reads it back as the origin and does steps 4 and 5. In
between, the CityJSON file stores each point as whole millimetres from the corner (stage 1, step 3
below), and stage 2 converts them back to metres before subtracting.

Easy to misread:

- **The origin is a corner of the extent, not a vertex.** The three minimums are taken separately,
  so usually no point in the data lies exactly on the origin. In the test site's detaljplan, the
  lowest easting comes from the vertex (155400.479446, 6577543.399866) and the lowest northing from
  (155582.376527, 6577283.553602), 317 m away. The origin, (155400.479, 6577283.554), is at neither.
- **Height is included.** H is the lowest height in the data, not a fixed 0. At the test site it
  happens to come out as 0 in both models.
- **Nothing is scaled.** Both IFC files are in metres. The only millimetre step is the rounding in
  step 1. The millimetre integers in Detaljplan2IFC's CityJSON file are a storage format between the
  two stages, not a change of unit.
- **GML2IFC's extent includes geometry that is later dropped.** Every building's LOD0 footprint is
  read, but a building that also has an LOD2 solid is written with the solid only. Its footprint
  still counts towards the extent, so the origin can come from a point that is not in the IFC file.

### GML2IFC ([`gml_to_ifc.py`](GML2IFC/gml_to_ifc.py))

| # | Function | What happens | Test site |
|---|---|---|---|
| 1 | `detect_epsg_from_gml` | Reads `srsName` from `gml:boundedBy/gml:Envelope`, or else the first `srsName` anywhere in the file. Accepts the `EPSG:3011`, URN and URL forms. **No `srsName` stops the run.** | `<gml:Envelope srsName="EPSG:3011">` |
| 2 | `parse_gml_files` | Every input file is checked. **If two files name different EPSG codes, the run stops**, because one model can only have one CRS. | 4 files, all 3011 |
| 3 | `_pos_list_points`, `VertexStore.add` | Each `gml:posList` becomes numbers. Lists with `nan`/`inf` or a broken triple are rejected and counted. Coordinates are rounded to the millimetre so shared vertices merge. They are still full map coordinates. | `155463.707 6577379.613 32.036` |
| 4 | `main` | False origin = minimum corner of **all inputs combined**. `--false-origin E N [Z]` overrides it. | E 155429.28, N 6577226.645, H 0 |
| 5 | `GeometryBuilder._real_coord` | Every vertex minus the origin becomes an `IfcCartesianPoint`. Every placement in the file is at (0,0,0) with no rotation, so this is the final local position. | (34.427, 152.968, 32.036) |
| 6 | `create_context`, `create_projected_crs_and_map_conversion` | Writes the CRS and the origin (below). `TrueNorth` on the context is (0, 1), or the computed direction with `--true-north` (see [True north](#true-north)). | |
| 7 | `ref_lat_lon_elev` | `pyproj` converts the origin to WGS 84 for `IfcSite.RefLatitude`/`RefLongitude`. | 59°18′36.66″ N, 18°5′43.16″ E |

What lands in the IFC file (decimal noise trimmed):

```
#18=IfcProjectedCRS('EPSG:3011','EPSG:3011','SWEREF99','RH2000',$,$,$)
#19=IfcMapConversion(#16,#18,155429.28,6577226.645,0.,1.,0.,1.)
#89=IfcCartesianPoint((34.427,152.968,32.036))
```

| Attribute | Value | Meaning |
|---|---|---|
| `IfcMapConversion.SourceCRS` | `#16` | The model's geometric representation context, i.e. "the local coordinates" |
| `.TargetCRS` | `#18` | The map CRS below |
| `.Eastings` / `.Northings` / `.OrthogonalHeight` | 155429.28 / 6577226.645 / 0 | The false origin |
| `.XAxisAbscissa` / `.XAxisOrdinate` | 1 / 0 | Local X points due east: no rotation |
| `.Scale` | 1 | No scaling |
| `IfcProjectedCRS.Name` | `EPSG:3011` | From step 1; this is what BIM tools resolve the projection from |
| `.GeodeticDatum` / `.VerticalDatum` | `SWEREF99` / `RH2000` | Constants: CityGML has no field to read them from |
| `.MapProjection` / `.MapZone` / `.MapUnit` | empty | Not written (see [what to change](#fill-in-the-full-crs-description)) |

### Detaljplan2IFC

Stage 1, [`lm_detaljplan_to_cityjson.py`](Detaljplan2IFC/lm_detaljplan_to_cityjson.py):

| # | Function | What happens | Test site |
|---|---|---|---|
| 1 | `detect_crs` | Reads `koordinatsystemPlan`, which Lantmäteriet's schema requires on every geometry. The file's top-level GeoJSON `crs` member is not used. **No value anywhere stops the run.** If features disagree, the plan boundary's value wins, with a warning. | `"koordinatsystemPlan": "EPSG:3011"` |
| 2 | (writer) | The CRS goes into CityJSON as `metadata.referenceSystem`, in the URN form FME needs. 2D coordinates get z = 0. | `urn:ogc:def:crs:EPSG::3011` |
| 3 | `VertexStore.add`, `VertexStore.finalize` | Rounded to the millimetre so shared vertices merge. Then `translate` is set to the minimum corner, and every vertex is stored as whole millimetres from it: `round((v − translate) / 0.001)`. | `[155614.874831, 6577399.102122]` → `[214396, 115548, 0]`, translate `[155400.479, 6577283.554, 0]` |

Stage 2, [`lm_cityjson_to_ifc.py`](Detaljplan2IFC/lm_cityjson_to_ifc.py):

| # | Function | What happens | Test site |
|---|---|---|---|
| 4 | `detect_crs_from_cityjson` | Reads the EPSG code back from `metadata.referenceSystem`. **Missing stops the run.** | 3011 |
| 5 | `main` | False origin defaults to `transform.translate`, so local coordinates are exactly integer × scale. `--false-origin` overrides it. | E 155400.479, N 6577283.554, H 0 |
| 6–8 | as GML2IFC steps 5–7 | Same functions, same output entities. | point (214.396, 115.548, 0); 59°18′38.50″ N, 18°5′41.34″ E |

### Reading it back

buildingSMART defines the conversion from local (x, y, z) to map (E, N, H) as:

```
E = Eastings  + Scale · (XAxisAbscissa · x − XAxisOrdinate · y)
N = Northings + Scale · (XAxisOrdinate · x + XAxisAbscissa · y)
H = OrthogonalHeight + z
```

With our values this reduces to E = x + Eastings, N = y + Northings, H = z + OrthogonalHeight.
[`ifc_viewer.py`](ifc_viewer.py) (`to_true_coords`) applies the full formula. Applied to the two
traced points it returns:

| Pipeline | Raw input | Read back from IFC | Difference |
|---|---|---|---|
| GML2IFC | 155463.707, 6577379.613, 32.036 | 155463.707, 6577379.613, 32.036 | 0.000 mm |
| Detaljplan2IFC | 155614.874831, 6577399.102122 | 155614.875, 6577399.102 | 0.169 mm |

## Why it is done this way

**The CRS is read from the input, never assumed.** Lantmäteriet's schema allows 13 zones
(EPSG:3006–3018), and CityGML can be in any of them. A model georeferenced to the wrong zone is
hundreds of kilometres off yet looks completely normal, so a missing or conflicting CRS stops the
run instead of falling back to a default.

**The vertical datum (RH 2000, EPSG:5613) is a constant.** The detaljplan schema allows only that
one height system nationwide, and CityGML has no standard field for it.

**A false origin, because of floating-point precision.** The IFC file stores 64-bit doubles, but
many viewers and game-engine-based tools draw in 32-bit floats. The smallest step a 32-bit float
can take grows with the number's size:

| Value (m) | 32-bit step | 64-bit step |
|---|---|---|
| 6 577 283 (a northing) | 0.5 m | 0.000000001 m |
| 155 582 (an easting) | 0.016 m | negligible |
| 2 000 (local, large site) | 0.12 mm | negligible |
| 500 (local, typical block) | 0.03 mm | negligible |

Raw SWEREF coordinates would snap every vertex to a half-metre grid in those tools. Local
coordinates keep them well under a millimetre.

**The origin comes from each dataset's own data.** The data is treated as the single source of
truth. Nothing site-specific is hardcoded, so a file from anywhere in Sweden converts correctly.
The minimum corner keeps every local coordinate positive. The consequence is that **two models of
the same site have different origins**: at the test site the GML and detaljplan origins are 63.8 m
apart. They line up only in tools that apply `IfcMapConversion`; a tool that places models
origin-to-origin shows them 63.8 m apart. `ifc_viewer.py` shows the correct alignment for
comparison.

**`IfcMapConversion` + `IfcProjectedCRS`, because it is the standard.** It is the method
buildingSMART recommends from IFC4 on, the only one that names the target CRS, and it inverts
exactly. It exists unchanged in both IFC 4.3 and IFC4, so `--ifc-version` does not affect it.

**Translation only: no rotation, `Scale` = 1.** The source is already a metric grid with north up,
and architects' survey data uses the same grid. A rotation would make every coordinate depend on
sin/cos and turn an exact offset into a rounded one. At the test site the grid differs from the
ground by +0.4 ppm (0.04 mm over 100 m), which is negligible.

**No reprojection.** Keeping the supplier's zone adds zero error, and the regional SWEREF 99 zones
exist precisely to keep distortion small. At the test site, reprojecting to SWEREF 99 TM
(EPSG:3006) would raise the grid-north offset from 0.08° to 2.66° and the scale error from
+0.4 ppm to −19.6 ppm. The model would also stop matching municipal data, which uses the local zone.

**`TrueNorth` is grid north by default; `--true-north` writes the real direction.** The default
(0, 1), straight up the local Y axis, was never a deliberate choice: it is IFC's own default
written out. True north differs by the meridian convergence: 0.08° at the test site, but up to
8.5° for data delivered in SWEREF 99 TM. No geometry moves, but anything that uses north as a
direction is skewed. The real value stays opt-in until the target BIM tools are shown not to
misuse it. See [True north](#true-north).

**`RefLatitude`/`RefLongitude` are a supplement.** Some older or simpler tools read only the site's
latitude and longitude. `IfcMapConversion` is the authoritative record.

**CityJSON integers (Detaljplan2IFC only) are a convention, not a requirement.** In CityJSON 1.0,
which this pipeline writes, `transform` is optional: *"If the CityJSON file does not have a
"transform" member, then the values of the vertices must be read as-is"* and *"Transform is used
to reduce the file size only"* ([spec 1.0.3](https://www.cityjson.org/specs/1.0.3/)). In CityJSON
1.1 it is mandatory and vertices must be integers ([spec 1.1.3](https://www.cityjson.org/specs/1.1.3/)).
Neither version prescribes a scale. We keep the integers because `transform.translate` carries the
default false origin to stage 2 and the output stays compatible with 1.1.

**Millimetre resolution, because that is all the data carries.** A detaljplan is accurate to
roughly decimetres. Most raw numbers do carry 10–11 decimals, but those digits are leftover
arithmetic noise, not measurement: 10 of the test site's 231 distinct points coincide with another
point within a micrometre, i.e. the same corner stored with different noise in different features.

### Alternatives considered

| Alternative | Why not |
|---|---|
| Raw map coordinates, no origin | 32-bit tools snap to a 0.5 m grid; many BIM tools warn about or refuse coordinates this large. |
| Offset in the `IfcSite` placement | The large numbers remain in the file, and nothing states which CRS they belong to. This was the usual IFC2x3 workaround. |
| `IfcSite` latitude/longitude only | No projected CRS, and tools disagree on how to turn angles into a placement. Written, but only as a supplement. |
| Reproject to SWEREF 99 TM or WGS 84 | Adds distortion (see above) and no longer matches municipal or survey data. WGS 84 is in degrees, not metres. |
| One fixed origin for all data | Guarantees identical origins, but local coordinates grow without limit for sites far from that point. |
| Wrapping the `cityjson2ifc` CLI | It has no CRS or georeferencing support; post-processing its output is more fragile than exporting directly. |

## Precision budget

| Step | GML2IFC | Detaljplan2IFC |
|---|---|---|
| Reading: millimetre rounding in `VertexStore.add` | ≤ 0.5 mm | ≤ 0.5 mm |
| CityJSON integers | — | no further loss (the scale equals the rounding) |
| Subtracting the origin, writing IFC doubles | ~10⁻¹¹ m float noise | ~10⁻¹¹ m float noise |
| Reader adds the origin back | exact | exact |
| **Measured end to end, test site** | **worst 0.500 mm.** Of the 1 734 distinct points written, 1 188 are bit-exact and 546 rounded (mean 0.35 mm): the transport file has 4 decimals, some heights more | **worst 0.499 mm, mean 0.34 mm.** None of the 231 distinct points is bit-exact |

Exact preservation is technically possible: with no rounding and the exact minimum corner as
origin, all 1 970 GML points and all 231 detaljplan points survive writing to IFC, reading back and
adding the origin bit-for-bit. What stands in the way is the millimetre rounding (both pipelines)
and the CityJSON integer quantization (Detaljplan2IFC).

## True north

**Status:** implemented in both converters as the opt-in flag `--true-north`. Without it, both
still write grid north, `TrueNorth = (0, 1)`. It stays off by default until it has been tested in
the target BIM tools; see [Why it is off by default](#why-it-is-off-by-default).

### The problem

`TrueNorth = (0, 1)` claims that true north equals grid north. The real difference is the
**meridian convergence**, which grows with distance from the zone's central meridian and with
latitude. Because the pipelines never reproject, the size of the error depends on which CRS the
supplier delivered. Measured with `pyproj`:

| Site | In its local zone | If delivered in SWEREF 99 TM (EPSG:3006) |
|---|---|---|
| Test site, Stockholm | +0.08° (0.1 m sideways per 100 m) | +2.66° (4.6 m per 100 m) |
| Göteborg | −0.03° (0.0 m) | −2.56° (4.5 m) |
| Malmö | −0.41° (0.7 m) | −1.65° (2.9 m) |
| Strömstad | −0.71° (1.2 m) | −3.28° (5.7 m) |
| Kiruna | −0.02° (0.0 m) | +4.85° (8.5 m) |
| Haparanda | +0.80° (1.4 m) | **+8.34° (14.7 m)** |

Across each zone's full official area of use, the extremes are 0.9°–3.9° for the 12 local zones
and **8.5° for SWEREF 99 TM** (far north-east). SWEREF 99 TM input is realistic: Lantmäteriet's
detaljplan schema allows it, and many national datasets use it.

**Affected:** anything that uses north as a direction, such as sun and shadow studies, solar and
energy analysis, the north arrow, and "south-facing" checks. **Not affected:** geometry and
position, which come from `IfcMapConversion` and are exact.

### What the IFC standard says

From the IFC 4.3 specification source for
[`IfcGeometricRepresentationContext`](https://github.com/buildingSMART/IFC4.3.x-development/blob/master/docs/schemas/resource/IfcRepresentationResource/Entities/IfcGeometricRepresentationContext.md):

- *"Direction of the true north, or geographic northing direction, relative to the underlying
  project coordinate system."* It must be a two-dimensional direction (rule `North2D`) and
  defaults to (0, 1).
- With a map conversion present, *"the true north is for information only"*, the map conversion
  *"shall take precedence"*, and `TrueNorth` *"shall not be added to any transformation already
  applied by an IfcCoordinateOperation"*.

So the authoritative north is already implied by the file: a tool that does real geodesy can
derive it from `IfcMapConversion` plus the named CRS. The default (0, 1) contradicts that, and
tools that read `TrueNorth` directly, which is common for sun studies, are off by the full
convergence. `--true-north` makes the file consistent with itself. (The IFC4 wording has not been
checked.)

### How it is computed

`compute_true_north` in both `gml_to_ifc.py` and `lm_cityjson_to_ifc.py`:

1. **At the centre of the data's horizontal extent**, not the false origin, which is a corner. One
   value covers the whole model, while true north drifts slightly across a large site: at worst
   (SWEREF 99 TM, far north) 0.02° per km. The centre keeps the edges within half of that. At the
   test site the centre and the origin differ by 0.002°.
2. **Directly from the projection.** The centre is converted to latitude/longitude, and two points
   0.00005° south and north of it on the same meridian are projected back to the grid. The
   normalised grid vector between them *is* the `TrueNorth` vector, because the local axes are the
   grid axes (`IfcMapConversion` has no rotation). This has no sign convention to get wrong:

   ```python
   import math
   from pyproj import Transformer
   to_geo  = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
   to_grid = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
   lon, lat = to_geo.transform(centre_e, centre_n, errcheck=True)
   e0, n0 = to_grid.transform(lon, lat - 5e-5, errcheck=True)
   e1, n1 = to_grid.transform(lon, lat + 5e-5, errcheck=True)
   length = math.hypot(e1 - e0, n1 - n0)
   true_north = ((e1 - e0) / length, (n1 - n0) / length)
   ```

   If `IfcMapConversion` ever gets a rotation, this vector must be rotated into the local axes too.
3. **Before anything is built.** If `pyproj` cannot compute it, the run stops with the reason and
   writes no file, in line with the rule that nothing affecting georeferencing is guessed. Falling
   back to (0, 1) would quietly write the value the flag exists to fix.
4. **Reported** in the console, e.g. `True north  : +0.0837° from grid north (anticlockwise
   positive), computed at E=155544.291 N=6577328.733`.

### Why it is off by default

The standard says a tool must not apply `TrueNorth` as a rotation on top of `IfcMapConversion`.
A tool that does it anyway would rotate the whole model by the convergence, which (0, 1) hides:
at 8.5°, a point 500 m from the origin would move about 74 m. Revit's own "True North" setting
behaves like the survey grid's north rather than geographic north, so an importer could plausibly
treat `TrueNorth` as such a rotation. This is untested. Until Revit and Archicad have been checked
with a `--true-north` file, the default stays at grid north, which no tool rotates by.

### Verified

| Case | Result |
|---|---|
| Test site, GML2IFC (centre E 155544.291, N 6577328.733) | `TrueNorth = (−0.001461, 0.999999)`, +0.0837° |
| Test site, Detaljplan2IFC (centre E 155533.761, N 6577453.373) | +0.0836° |
| Haparanda, SWEREF 99 TM (65.836° N, 24.137° E) | +8.3478° |
| Kiruna, SWEREF 99 TM | +4.8418° |
| Malmö, SWEREF 99 TM | −1.6474° |
| Unknown EPSG code, or no geometry | Run stops with the reason; no file written |
| Without the flag | `TrueNorth = (0, 1)`, as before |

Every computed value equals `pyproj`'s own meridian convergence at that point (to within
5 × 10⁻¹⁰°) and the angle `ifcopenshell.util.geolocation.get_true_north()` reads back from the
file. All outputs pass IFC schema validation in both IFC 4.3 and IFC4.

**Still to do:** test a `--true-north` file in Revit and Archicad. If neither rotates the model, make
true north the default.

## What to change if requirements change

Each item says where the change goes and what it costs. "Tested" means it was run on the
test data; nothing here is enabled in the code today.

### Sub-millimetre precision

*When:* a downstream check compares coordinates against the source below a millimetre.

*Change:* round to 6 decimals instead of 3 in `VertexStore.add` (in both pipelines), and in
Detaljplan2IFC set `SCALE = 0.000001` in `lm_detaljplan_to_cityjson.py`. Both rounding points must
change: `VertexStore.add` rounds before the scale is ever applied. Stage 2 reads the scale from
the CityJSON file and needs no change.

*Effect (tested, Detaljplan2IFC):* worst error 0.499 mm → 0.0005 mm. Vertex count unchanged
(221), so shared vertices still merge. CityJSON +2 KB. The origin becomes the true corner,
E 155400.479446, N 6577283.553602.

*Cost:* CityJSON integers grow 1000× (largest 339 639 558). That is fine in JSON and Python, but a
reader that stores them as 32-bit integers overflows on a plan wider than about 2.1 km.

*Alternative:* drop the CityJSON `transform` and write plain decimal vertices, which 1.0 allows.
That makes stage 1 lossless, but stage 2 must then take its default origin from the vertex extent
instead of `translate`, and the output can no longer move to CityJSON 1.1.

### A specific or shared origin

*When:* a project has an agreed survey point, or a target tool places models origin-to-origin
instead of reading `IfcMapConversion`.

*Change:* nothing; both converters already take `--false-origin E N [Z]`. Give every model of a
site the same value and they share a local origin. `IfcMapConversion` follows automatically, so
the models stay correctly georeferenced either way.

*A related small change (not implemented):* round the default origin down to whole metres in each
script's `main()`, so it is easier to read and to type into a tool's shared-coordinates dialog.

### True north instead of grid north

Pass `--true-north` to either converter. To make it the default once BIM tools are verified, flip
the flag in both converters' `main()`, e.g. to a `--grid-north` opt-out. See
[True north](#true-north).

### Rotation or scale in the map conversion

*When:* a project wants a local grid rotated to a building axis, or ground distances instead of
grid distances.

*Change:* set `XAxisAbscissa`/`XAxisOrdinate` (cos/sin of the rotation) and `Scale` in
`create_projected_crs_and_map_conversion` (both pipelines). Per-axis scale needs
`IfcMapConversionScaled`, which exists only in IFC 4.3, not IFC4.

*Cost:* map coordinates are no longer an exact offset, and tool support for rotated conversions is
weaker. Not tested.

### A different target CRS

*When:* a recipient needs everything in one national CRS, e.g. SWEREF 99 TM.

*Change:* transform every vertex with `pyproj` right after reading (before the origin is computed),
and write the new EPSG code. Not tested.

*Cost:* at the test site, grid north moves 2.66° from true north (instead of 0.08°) and the scale
error grows to −19.6 ppm. The model also stops matching municipal survey data in the local zone.

### Fill in the full CRS description

*When:* a target tool does not recognise `EPSG:<code>` from `IfcProjectedCRS.Name` alone.

*Change:* also set `MapProjection`, `MapZone` and `MapUnit` (the model's metre unit) in
`create_projected_crs_and_map_conversion`. All three exist in both IFC 4.3 and IFC4. Not tested.

### Inputs without a CRS

There is deliberately no fallback. If one is ever needed, add an explicit opt-in flag where the user
names the EPSG code, never a silent default, so a missing CRS can never produce a plausible but
misplaced model.

## Known limitations

- **Alignment depends on `IfcMapConversion` support.** How faithfully a BIM tool honours it has to
  be tested per tool (e.g. Revit, Archicad). Load one model from each pipeline and compare against
  `ifc_viewer.py`.
- **`TrueNorth` is grid north unless `--true-north` is given**, off by the meridian convergence:
  0.08° at the test site, up to 8.5° for SWEREF 99 TM input. See [True north](#true-north).
- **The CRS record is minimal:** only `Name` identifies the projection (see above).
- **GML2IFC's `deg_to_compound` lacks the seconds carry** that Detaljplan2IFC's version has. In rare
  cases it can write 1 000 000 microseconds in `RefLatitude`/`RefLongitude` instead of rolling over
  to the next second. This affects only the informational latitude/longitude, never geometry.
