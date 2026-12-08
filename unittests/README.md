# Tests

Automated tests for both pipelines, written with the standard library's `unittest`. They need
no packages beyond the pipelines' own (`ifcopenshell`, `pyproj`). Run them from the repository
root with the virtual environment active:

```bash
python -m unittest discover -s unittests                          # everything, about 30 s
python -m unittest discover -s unittests -v                       # with test names
python -m unittest discover -s unittests -p "test_gml2ifc.py"     # one file
```

Each test runs the converters the way a user would, from the command line, and reads the IFC
file back with `ifcopenshell`.

| File | What it tests |
|---|---|
| [`test_gml2ifc.py`](test_gml2ifc.py) | GML2IFC on small CityGML files the tests write themselves: coordinates, holes, buildings from LOD0 and LOD2 files, CityFurniture, transport in IFC 4.3 and IFC4, input validation, time stamps, true north |
| [`test_detaljplan2ifc.py`](test_detaljplan2ifc.py) | Detaljplan2IFC, both stages, on small detaljplan files the tests write themselves: coordinates, holes, classes and spatial structure, `IfcSpatialZone`, input validation, time stamps, true north |
| [`test_dates.py`](test_dates.py) | Reading the data's own date for the time stamps, in both pipelines' copies of the function |
| [`test_real_data.py`](test_real_data.py) | Both pipelines on the real test data in `raw/`. Skipped when `raw/` is absent: it is third-party data and not in the repository |
| [`support.py`](support.py) | Shared helpers: running a converter, reading points back, building synthetic inputs |

## The coordinate check

Every geometry point in the IFC, plus the offset in `IfcMapConversion`, must equal the raw
coordinate rounded to the nearest millimetre, to within 1 µm. Comparing with the rounded value
rather than accepting anything within 0.5 mm means that a shift of the whole model fails too.
The check first confirms that nothing else moves the geometry (no rotation or scale in
`IfcMapConversion`, no offset in any placement), since only then is that sum the map coordinate.

The synthetic inputs write coordinates with 0, 1, 3, 4, 6 and 11 decimals, in exponent notation,
just either side of half a millimetre, and with negative heights. Every raw point must appear in
the IFC and every IFC point must come from the raw data. On the real data, LOD0 footprints of
buildings that also have LOD2 are left out of the first half, since they are not written (see
decision A in [TODO.md](../TODO.md)).

## Current behaviour that is planned to change

Some tests pin down behaviour that [TODO.md](../TODO.md) plans to change, so that the change is
made on purpose. A comment in each test says so. Update them along with that work:

- a building in both the LOD0 and the LOD2 file keeps only its LOD2 version (decision A);
- BuildingParts are folded into their building, and `trecim:Section` becomes an attribute
  (phase 3);
- non-finite GML coordinates are rejected and counted instead of stopping the run (phase 2).

## Not covered yet

- Edges shorter than a millimetre: the test comes with the phase 2 decision (stop or drop).
- Identical file for identical input: GlobalIds are still random (phase 4).
