# Backlog

Deferred work and known bugs, not yet scheduled. Work that has a
[GitHub issue](https://github.com/richard-gledhill/barra2-dl/issues) is tracked there, not here: when an item gets an
issue, keep the detail in the issue and remove it from this file. Pick an item up by following the flow in
[README.md](README.md); remove it here when it ships. Known bugs are pinned by strict `xfail` tests, which will
fail loudly once the bug is fixed, so remove the `xfail` in the same change.

## Known bugs

| Item | Detail | Pinned by |
|---|---|---|
| `None_` filename prefix | `point_data_urlfilenames(..., fileout_prefix=None)` produces filenames starting `None_`. | `tests/test_download.py::test_point_data_urlfilenames_default_prefix` |

## Manual checks owed

- Windographer import of a nearest-node and an `average4` csv with the metadata header (RFC-007 acceptance). Follow
  [`testing/manual-checks.md`](testing/manual-checks.md) and record the result in its table. If Windographer doesn't
  read the location, time step or time zone, take it to RFC-006.

## Deferred features (from existing `Todo` notes)

- Reuse a covering file for a `nearest_nodes` lookup of a nearby point (today each distinct point has its own pair of
  small files in `<cache>/nodes`).
- Download only new data using the existing time range (`_list_timestamp_range`), with a validity check for files
  downloaded in the last three months.
- Default `fileout_prefix` and naming files by BARRA2 node.
- Checks for mismatched or multiple suffixed columns in `_merge_suffix_columns`, and for missing `ua`/`va` pairs in
  `convert_wind_components`.

## Deferred features (from slice 2b)

- csv output for a boundary (one csv per used node, or the site mean only).
- Boundaries of several parts (`MultiPolygon`, several features): today refused, one site per part.
- Shapefile and KMZ boundaries, and polygons across the antimeridian.
- A node-inside-polygon filter, the alternative to the cell-overlap inclusion rule.
- Listing the nodes of a plain box `area` in the run summary. The GUI has no plain box, so nothing needs it (dropped with slice 5).

## Deferred features (from the GUI, slice 5 retired)

- Mast-list CSV import in the notebook GUI, for analysts who keep masts in a spreadsheet. A `project.toml` with one `[[site]]` per
  mast does the same today. Needs a decision on columns, header and whether a row makes a site or chosen nodes.
- An optional node layer in the GUI map: the BARRA2 grid nodes around a site or area plus a margin, from the server, never a stored
  file. Find nodes and the polygon preview already show the nodes a site plans to use. The internal fixed-field fetch takes a box,
  so the lookup can reuse it.

## Deferred features (from the RFC roadmap)

The detail is in the [roadmap](requirements/wind-engineering-roadmap-prd.md).

- Export to wind-engineering software: Windographer, WAsP `.tab`, openWind, WindPRO (RFC-006,
  [section 3.3](requirements/wind-engineering-roadmap-prd.md#33-export-to-wind-engineering-software)).
- Derived variables: air density, shear, veer and hub-height speed
  ([section 3.4](requirements/wind-engineering-roadmap-prd.md#34-derived-variables)).
- Data-quality and summary report
  ([section 3](requirements/wind-engineering-roadmap-prd.md#3-opportunities-ranked), item 9).

The command-line tool is now [issue #191](https://github.com/richard-gledhill/barra2-dl/issues/191).

## Tooling and process (from the scratch-cookiecutter-uv template review)

- Ruff niceties from the template: `fix = true`, `format.preview`.
- Add the `pretty-format-json` pre-commit hook if JSON files are added.
