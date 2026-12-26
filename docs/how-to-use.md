# How to use barra2-dl

There are four ways to run barra2-dl. All of them use the same downloads, cache and output formats.

| Way | Use it when |
|---|---|
| [Notebook GUI](#notebook-gui) | You want to choose sites and nodes on a map, without writing code |
| [Project toml file](#project-toml-file) | You have one or more sites to download with the same settings, or want a run you can repeat |
| [Command line](#command-line) | You want to run a project file or one point from a terminal, a scheduled job or another program |
| [Step by step in Python](#step-by-step-in-python) | You want your own list of variables, or the data in pandas or xarray |

A run covers the AUS-11 (BARRA-R2) or AUST-04 (BARRA-C2) domain at `1hr` or, on AUST-04, `20min`. See
[BARRA2 data](barra2-data.md) for what each holds and the known problems in the data. For installing barra2-dl, see
the [home page](index.md#installation).

## Notebook GUI

The GUI is a Jupyter notebook with a form and a map: place your masts or draw an area, choose the nodes, and run. It is
not part of the installed package. The [GUI guide](gui.md) covers installing, starting and using it.

## Project toml file

A project file lists your sites and the settings they share, so one short script downloads them all and you can repeat
the run later. It can also be imported into the notebook GUI.

It is a TOML file with a `[settings]` table and one `[[site]]` table for each mast, point or area. Only `start`, `end` and
the sites are required (a longer example is
[`scripts/example_project.toml`](https://github.com/open-renewables/barra2-dl/blob/main/scripts/example_project.toml)):

```toml
[settings]
domain = "AUS-11"
freq = "1hr"
preset = "wind+density"
node_selection = "nearest"   # or "average4"; a site with a box or nodes sets its own
format = "csv"               # the output: csv (with a metadata header) or netcdf
download = "netcdf4"         # or "csv", for a nearest-node point site with csv output
start = "2023-01-01"
end = "2023-01-31"
cache = "cache"              # relative folders are relative to this file
out = "output"
# workers = 4                # parallel downloads; the default is one fewer than the CPUs of the machine
# timeout = 20               # seconds to wait for the server on each request
# retries = 3                # retries of a file after a server or connection fault

[[site]]
name = "mast-north"          # becomes the filename prefix
lat = -23.55
lon = 133.40

[[site]]
name = "farm-area"
north = -23.40
south = -23.70
east = 133.50
west = 133.20                # a box is an area download: netCDF only
format = "netcdf"
```

A point site can also give `nodes` and `node_mean` (see [Choosing specific nodes](#choosing-specific-nodes)), and a site
can give `polygon` and `node_mean` instead of a point (see [Site boundary](#site-boundary)). Any site can override
`domain`, `freq`, `preset`, `node_selection`, `format`, `download`, `start` and `end`; `cache`, `out`, `workers`,
`timeout` and `retries` belong to the whole project. Unknown keys are errors, so a typo isn't silently ignored. Every key is listed in the
[project-file reference](project-file.md).

Save it as `project.toml` and run it with the [command line](#command-line), `barra2-dl run project.toml`, or from Python:

```python
import logging

import barra2_dl

logging.basicConfig(level=logging.INFO, format='%(message)s')  # show progress; the library only logs

project = barra2_dl.project.load_project('project.toml')
for site in project.sites:
    result = barra2_dl.project.run_site(site, project.settings)
    print(result.site, result.status, result.missing, result.outputs)
```

A project downloads the variables of a preset. For your own list of variables, use the
[steps](#step-by-step-in-python) instead.

`load_project` checks everything at once and raises one `ProjectError` listing each problem with its site and key (an
area as csv, `20min` on AUS-11, a preset the frequency doesn't have, a duplicate name ...) before any request. The same
checks are available as `project.validate(settings, site)`, which returns the problems as data.

`run_site` downloads (netCDF4 by default, with the csv download as an option for a nearest-node point site), merges, and
writes the output and a run summary. A failing site doesn't raise: its `status` is `ok`, `partial` (output written, some
files missing, listed in `missing`), `failed` or `cancelled`, so a loop over sites carries on. `project.plan_site` lists the
files a run would download and which are already cached, without any request.

**Run summary.** `<name>_run_summary.json` is written beside the output for every outcome. It holds the inputs, the
package and dataset versions, the result of every file (downloaded, skipped, failed or cancelled, with the status code and
attempts), the missing months, the outputs, and for each node the requested and actual position, distance and `orog`
(and, for `average4` and `nodes`, its number, which matches the `node<k>` file name, and its weight).

**Retries, progress and cancel.** Each file is retried up to three times (after 1, 2 and 4 seconds) on a timeout,
connection error, server error or empty response; a 404 is not retried. If the server is slow or your connection drops,
raise `timeout` (20 seconds) or `retries` (each further wait doubles, up to 60 seconds), in the project file or as
arguments of the download functions. `download_serial` and `download_multithread` return a `FileResult` per file, and take
`progress(done, total, result)` and a `threading.Event` to cancel.

### Data in memory

To use the data directly instead of reading an output file back, call `fetch_site` in place of `run_site`. It downloads,
checks and merges in the same way, and returns the merged xarray Dataset without writing an output or run summary:

```python
data = barra2_dl.project.fetch_site(project.sites[0], project.settings)
if data.dataset is None:  # failed or cancelled
    print(data.status, data.error)
else:
    print(data.dataset)
    frames = barra2_dl.merge.dataset_to_frames(data.dataset)  # point sites: DataFrames, here with the key 'nearest'
```

`data` also has the `status`, `missing` months, file results, dataset versions and nodes, and
`project.site_result_to_dict(data)` returns them as a run summary. The downloaded files are still kept in the `cache`
folder. A box or `polygon` site needs no `format = "netcdf"` here.

## Command line

Installing barra2-dl adds a `barra2-dl` command. Run a [project file](#project-toml-file), or one point without a file:

```bash
barra2-dl run project.toml
barra2-dl point --lat -23.55 --lon 133.40 --start 2023-01-01 --end 2023-03-31 --name mast-north --format netcdf
```

`barra2-dl point --help` lists the options, which are the [settings keys](project-file.md#settings-keys) of a project file,
with the same defaults. `cache` and `output` are made in the current folder unless you give `--cache` and `--out`.

Both commands take:

| Option | What it does |
|---|---|
| `--dry-run` | Lists the files a run would download and which are already cached, without a request |
| `--json` | Writes the results to stdout as a JSON list: one [run summary](#project-toml-file) per site, or with `--dry-run` each site's files |
| `--quiet` | Shows only warnings and errors, not each file |

Results go to stdout, and progress and errors to stderr, so `barra2-dl run project.toml --json > results.json` holds only the
JSON. Ctrl-C lets the files under way finish and cancels the rest; press it again to stop at once. Run the command again to
carry on. The exit code tells a calling program what happened:

| Exit code | Meaning |
|---|---|
| 0 | Every site is complete |
| 1 | A site failed |
| 2 | The command or the project is invalid; nothing was run |
| 3 | No site failed, but some files are missing |
| 130 | Cancelled with Ctrl-C |

## Step by step in Python

`run_site` chains these steps for you. Call them yourself for full control:

1. **Download** one file per variable per month, plus the node altitude, into a cache folder.
2. **Merge** the cached files into one pandas DataFrame.
3. **Convert** the wind components to speed and direction, and optionally the units.
4. **Output** the result as the DataFrame itself, as csv, or as netCDF.

Steps 1 to 3 below are the same for the DataFrame and csv outputs. For netCDF there is a parallel route that downloads
netCDF4 files and merges them straight into an xarray Dataset, with no DataFrame ([Output 3](#output-3-netcdf)).
Complete, runnable versions of the whole pipeline are in
[`scripts/`](https://github.com/open-renewables/barra2-dl/tree/main/scripts):

| Output | Script | Notebook |
|---|---|---|
| csv | `example_barra2_dl_csv.py` | `example_barra2_dl_csv.ipynb` |
| netCDF | `example_barra2_dl_netcdf.py` | `example_barra2_dl_netcdf.ipynb` |

### Download, merge and convert

```python
from datetime import datetime
from pathlib import Path

import barra2_dl
from barra2_dl.globals import BARRA2_INDEX, BARRA2_PRESET_DEFAULT, BARRA2_URL
from barra2_dl.mapping import LatLonPoint

cache_dir = Path('cache')
cache_dir.mkdir(exist_ok=True)  # the download folder must already exist
point = LatLonPoint(-23.5527472, 133.3961111)

# the default preset, wind+density: winds at 10 to 250 m plus pressure, temperature and humidity
variables = barra2_dl.download.preset_variables(BARRA2_PRESET_DEFAULT, domain='AUS-11', freq='1hr')

urlfilenames = barra2_dl.download.point_data_urlfilenames(
    BARRA2_URL, variables, point.lat, point.lon, datetime(2023, 1, 1), datetime(2023, 3, 31),
    fileout_prefix='Demo', domain='AUS-11', freq='1hr',
)
results = barra2_dl.download.download_multithread(urlfilenames, cache_dir)  # files already in the cache are skipped
for result in results:
    if result.status == 'failed':  # failures are returned, not raised
        print(result.filename, result.error)

df = barra2_dl.merge.merge_csvs_to_df(str(cache_dir), 'Demo_AUS-11_1hr_*.csv', BARRA2_INDEX)
df = barra2_dl.convert.convert_wind_components(df)
df = barra2_dl.convert.convert_units(df)  # optional: K to degC, Pa to hPa, precipitation flux to mm h-1
```

- Data comes from the grid node nearest the point; see [Choosing the nodes](#choosing-the-nodes) for the alternatives.
- Variable names are checked before anything is downloaded. A name that isn't available raises a `ValueError` that lists
  close matches.
- The node altitude (`orog`) is downloaded with every point. It is one value, not a time series, so it isn't merged:
  read it with `merge.read_fixed_fields(cache_dir, 'Demo_AUS-11_fx_*.csv')`.
- At `20min` use the `wind` preset: pressure and humidity are not published every 20 minutes, so `wind+density`
  raises an error rather than downloading part of it.

### Finding variables

To build your own list instead of using a preset, `list_variables` returns the variables that can be downloaded as a
DataFrame with the columns `domain`, `freq`, `var`, `units`, `cell_methods` and `long_name`:

```python
barra2_dl.download.list_variables('AUST-04')  # one domain, all frequencies
barra2_dl.download.list_variables('AUS-11', '1hr', search='gust')  # matches the name or description, ignoring case
barra2_dl.download.list_variables('AUS-11', '1hr', preset='wind+density')  # the variables of a preset
barra2_dl.download.list_variables(freq='fx')  # the fixed fields, such as orog

barra2_dl.download.list_variables().to_csv('barra2_variables.csv', index=False)  # export the full list
```

`ua10m` and `va10m` are not listed: they are aliases of `uas` and `vas`. The list is as it was when your installed
version of barra2-dl was built; the function doesn't ask the server. To see whether BARRA2 has added or removed variables
since, call `inventory_changes`, which makes a few small requests:

```python
for change in barra2_dl.download.inventory_changes():  # empty if your list is up to date
    print(change)  # for example: AUS-11 1hr: added newvar; removed oldvar
```

It only reports. An added variable can be downloaded once a barra2-dl release lists it.

At AUST-04 `20min` some presets are only partly available, and `list_variables` lists the part that is. To check that a
whole preset can be downloaded, use `preset_variables`, which raises an error if it can't.

### Output 1: the pandas DataFrame

After step 3, `df` is a wide DataFrame with one row per time stamp. Columns carry their unit in the name, for example
`ua50m[unit="m s-1"]`, and the derived wind columns are `v50m[unit="m s-1"]` (speed) and `v50m_phi_met[unit="degrees"]`
(the direction the wind blows from, clockwise from north). The 10 m wind is named `ua10m`/`va10m`, like the other
heights.

Use the DataFrame directly for analysis in pandas:

```python
import pandas as pd

df['time'] = pd.to_datetime(df['time'])
df.set_index('time')['v100m[unit="m s-1"]'].resample('MS').mean()
```

### Output 2: csv

This is the format for spreadsheets and most wind analysis software. `merge.write_df_csv` writes the DataFrame under a
[metadata header](#csv-metadata-header) (the node, elevation, requested point and dataset versions):

```python
versions = barra2_dl.download.resolve_variable_versions(variables, domain='AUS-11', freq='1hr')
orog = barra2_dl.merge.read_fixed_fields(cache_dir, 'Demo_AUS-11_fx_orog.csv')['orog[unit="m"]']
barra2_dl.merge.write_df_csv(
    df, 'Demo_AUS-11_1hr_nearest_converted_20230101_20230331.csv',
    domain='AUS-11', freq='1hr', requested=point, orog=orog, versions=versions,
)
```

For a plain file without the header, use pandas: `df.to_csv('Demo.csv', index=False)`. `example_barra2_dl_csv.py` writes
both: the merged frame plain, as `<prefix>_<domain>_<freq>_<node type>_merged_<start>_<end>.csv`, and the converted frame
with the header, as `..._converted_...`.

### Output 3: netCDF

netCDF keeps the units, coordinates and provenance inside the file, and loads lazily, which suits long series. The
netCDF files are about a third the size of the csv files, and each file also carries the node it came from.

The recommended route downloads netCDF4 files (`fileout_type='netcdf4'`) and merges them straight into a CF-style
[xarray](https://xarray.dev) Dataset. It runs alongside the csv route, and both can share one cache folder.

```python
urlfilenames = barra2_dl.download.point_data_urlfilenames(
    BARRA2_URL, variables, point.lat, point.lon, datetime(2023, 1, 1), datetime(2023, 3, 31),
    fileout_prefix='Demo', fileout_type='netcdf4', domain='AUS-11', freq='1hr',
)
results = barra2_dl.download.download_multithread(urlfilenames, cache_dir)
print([result.filename for result in results if result.status == 'failed'])  # if any are listed, run it again

# which dataset version 'latest' was, per variable (a few small requests)
versions = barra2_dl.download.resolve_variable_versions(variables, domain='AUS-11', freq='1hr')

orog = barra2_dl.merge.read_fixed_fields(str(cache_dir), 'Demo_AUS-11_fx_*.nc')['orog[unit="m"]']
ds = barra2_dl.merge.merge_netcdf_to_dataset(
    str(cache_dir), 'Demo_AUS-11_1hr_*.nc', domain='AUS-11', freq='1hr', requested=point, orog=orog, versions=versions
)
ds.to_netcdf('Demo_AUS-11_1hr_nearest_20230101_20230331.nc')
```

`merge_netcdf_to_dataset` derives wind speed and direction from the `ua` and `va` pairs, so no separate convert step is
needed. Units stay as BARRA2 serves them (K, Pa, kg m-2 s-1); convert in xarray if you want other units.

Name the file for the site, as `<prefix>_<domain>_<freq>_<selection>_<start>_<end>.nc`. Each site gets its own file.
See `example_barra2_dl_netcdf.py`.

**From csv files you already have.** If you have a csv cache, `to_dataset` converts the merged and converted DataFrame
into the same Dataset, so you don't need to download again:

```python
ds = barra2_dl.merge.to_dataset(df, domain='AUS-11', freq='1hr', requested=point, orog=orog)
```

Here the units are those in the DataFrame, so a frame passed through `convert_units` gives `degC` and `hPa`.

### netCDF layout

- `time` and a `height` dimension (10, 50, 100, 150, 200, 250 and 1500 m, where downloaded). `ua`, `va`,
  `wind_speed` and `wind_from_direction` are `(time, height)`. The 10 m wind (`uas`/`vas`, `ua10m`/`va10m`) is
  height 10, so `ds.wind_speed.sel(height=[50, 100])` selects heights directly.
- Other variables (`tas`, `ps`, `hurs`, `ta50m` ...) keep their BARRA2 names and units, with the inventory's long name
  and cell methods as attributes.
- `lat` and `lon` are the BARRA2 node; `requested_lat` and `requested_lon` are the site you asked for.
- Global attributes record the domain, frequency, node selection, the BARRA2 dataset version and the download date,
  the node altitude (`orog`), the barra2-dl version, the licence and a reference. The dataset version is not
  pinned: THREDDS serves only the latest, so `barra2_version` records the version that `latest` resolved to when
  you downloaded (for example `v20240516`), per variable and overall, and `downloaded` says when. Without
  `versions` it reads `latest`.

## Choosing the nodes

By default each series comes from the BARRA2 grid node nearest the point (`nearest`). Three other selections download a
small grid of real nodes instead, always as netCDF4 files. The nodes always come from the server's response, never from
arithmetic on the grid spacing. In a project file, set `node_selection` for the first two; giving a site `nodes`, a box or
a `polygon` selects the others. The table shows which outputs each can write.

| Selection | What you get | csv | netCDF |
|---|---|---|---|
| `nearest` (default) | The nearest node | Yes | Yes |
| `average4` | The four nodes around the point, averaged, plus the four node series | Yes | Yes |
| `nodes` | The nodes you choose by their exact latitude and longitude, one series each, and optionally their mean | Yes | Yes |
| `area` | Every node in a box you give, or every node a site boundary overlaps | No | Yes |

### Four-node average

```python
urlfilenames = barra2_dl.download.point_data_urlfilenames(
    BARRA2_URL, variables, point.lat, point.lon, datetime(2023, 1, 1), datetime(2023, 3, 31),
    fileout_prefix='Demo', domain='AUS-11', freq='1hr', node_selection='average4',
)
results = barra2_dl.download.download_multithread(urlfilenames, cache_dir)
print([result.filename for result in results if result.status == 'failed'])  # if any are listed, run it again

ds = barra2_dl.merge.merge_netcdf_to_dataset(
    str(cache_dir), 'Demo_AUS-11_1hr_*.nc', domain='AUS-11', freq='1hr', requested=point,
    node_selection='average4', fixed_pattern='Demo_AUS-11_fx_average4_orog.nc',
)
ds.to_netcdf('Demo_AUS-11_1hr_average4_20230101_20230331.nc')
```

You give one point. The average is of the four grid nodes that surround that point (the node either side of it in
latitude and either side in longitude), weighted by the inverse of each node's distance from it. There is no site
boundary and no averaging over an area: the same point always gives the same four nodes. A point exactly on a node gets
that node's values.

To find those nodes, one small download window is requested per variable-month, a grid spacing (0.11 degrees on
AUS-11, 0.04 on AUST-04) either side of the point. The server returns a grid of real nodes for it, typically 3 x 3.
The window is only how the nodes are fetched: the four that surround the point are used and the others are ignored.

**How the average is made.** Speed and direction are averaged differently, on purpose:

- **Speed** is the weighted mean of each node's own speed (a scalar mean). Averaging the components first would give a
  lower speed wherever the nodes' winds point in different directions, and wind power goes with the cube of speed.
- **Direction** comes from the weighted-mean `ua` and `va` (a vector mean). Averaging bearings directly would fail at
  north, where 350 and 10 degrees would average to 180.
- **`ua` and `va`** are the weighted means, and are written too.

So the averaged `wind_speed` is **not** `hypot(ua, va)`: recomputing speed from the averaged components gives the
lower vector-mean value. The file says which mean each variable is in its `cell_methods` (`node: mean (scalar)` or
`node: mean (vector)`). Scalar variables such as `tas` are plain weighted means. This is the same method NOAA's NDBC
uses for buoy winds, and what Copernicus Marine recommends when both speed and direction matter.

**The four node series** are written beside the average. In the netCDF each averaged variable has a `<name>_node`
twin on a `node` dimension (size 4), with `node_lat`, `node_lon`, `node_distance` (km), `node_weight` and, with
`fixed_pattern`, `node_orog` as coordinates. `lat` and `lon` are the point you asked for, and the `orog` attribute is the
weighted mean. Comparing the node series shows which node best represents the point.

**csv output.** `dataset_to_frames(ds)` returns a DataFrame for the average (key `average4`) and one for each node
(`node1` to `node4`), with the same columns as the csv route. `write_csv` writes each to its own file, with a
[metadata header](#csv-metadata-header):

```python
output_dir = Path('output')
output_dir.mkdir(exist_ok=True)  # the output folder must already exist
paths = barra2_dl.merge.write_csv(ds, output_dir, 'Demo')
# Demo_AUS-11_1hr_average4_20230101_20230331.csv, Demo_AUS-11_1hr_node1_20230101_20230331.csv, ...
```

### Choosing specific nodes

`mapping.nearest_nodes` looks up the nodes around a point so you can choose among them:

```python
from barra2_dl.mapping import LatLonPoint, nearest_nodes

for node in nearest_nodes(LatLonPoint(-23.55, 133.40), 'AUS-11', n=4, cache=cache_dir):
    print(node.lat, node.lon, f'{node.distance_km:.1f} km', node.orog, node.sftlf)
# -23.54 133.36 4.2 km 747.6 100.0
# -23.54 133.47 7.2 km 742.2 100.0
# ...
```

It returns up to 9 `GridNode`s (the 3 x 3 block around the cell holding the point), nearest first, each with the exact
`lat` and `lon` the server holds, `distance_km` from the point, `orog` (m) and `sftlf` (land fraction of the cell, in
percent). A coastal node with a low `sftlf` represents mostly sea. The nodes come from two small requests for the fixed
fields (`orog` and `sftlf`), kept in `<cache>/nodes` so a repeat lookup makes no request; without `cache` nothing is
written. The nearest four are normally, but not always, the four that surround the point.

To download chosen nodes give a site their exact values, copied from the lookup and never worked out by hand (a rounded
value still matches if it is within 0.0001 degrees, but a value that is not a node fails the site and lists the nodes near it):

```toml
[[site]]
name = "mast-b"
lat = -23.55                 # the site the distances are measured from
lon = 133.40
nodes = [[-23.54, 133.36], [-23.54, 133.47]]
node_mean = true             # optional: also write the inverse-distance mean of these nodes
```

The rules for `nodes`, such as how many and how far away, are in the [project-file reference](project-file.md#nodes). The
output has the layout of the four-node average: one csv per node, in the order you gave
them (`<name>_<domain>_<freq>_node1_<dates>.csv`, ...), and the mean (`..._nodes_...`) only with `node_mean`; as netCDF,
one file with a `node` dimension. To compare nodes for a mast, correlate each node and the mean against the mast and pick
by out-of-sample correlation and error. From Python use `download.nodes_data_urlfilenames` and
`merge_netcdf_to_dataset(..., node_selection='nodes', nodes=[...], node_mean=False)`.

### Area

```python
from barra2_dl.mapping import LatLonBBox

box = LatLonBBox(north=-23.4, south=-23.7, east=133.5, west=133.2)
urlfilenames = barra2_dl.download.area_data_urlfilenames(
    box, variables, datetime(2023, 1, 1), datetime(2023, 3, 31), fileout_prefix='Farm', domain='AUS-11', freq='1hr'
)
results = barra2_dl.download.download_multithread(urlfilenames, cache_dir)
print([result.filename for result in results if result.status == 'failed'])  # if any are listed, run it again

ds = barra2_dl.merge.merge_netcdf_to_dataset(
    str(cache_dir), 'Farm_AUS-11_1hr_*.nc', domain='AUS-11', freq='1hr', node_selection='area',
    fixed_pattern='Farm_AUS-11_fx_area_*orog.nc',
)
ds.to_netcdf('Farm_AUS-11_1hr_area_20230101_20230331.nc')
```

The Dataset keeps every node of the box: `lat` and `lon` are dimensions, so the variables are
`(time, height, lat, lon)` and orog is a `(lat, lon)` variable. The server returns the nodes whose grid cell overlaps the
box, so the edge nodes can sit just outside it. An area can't be written as csv.

**Sharing a cache folder.** Point, `average4`, `nodes` and `area` files are named differently (`average4`, `nodes` or `area` and the box
are in the name), so they can share a cache folder. `merge_netcdf_to_dataset` picks only the files of the node
selection you ask for, so a loose pattern such as `Demo_AUS-11_1hr_*.nc` is safe. For the nearest node, read the node
altitude from its exact name (`Demo_AUS-11_fx_orog.nc`), because `read_fixed_fields` reads every file the pattern matches.

## Site boundary

A site can be a polygon outline (a wind-farm or lease boundary) instead of a point or a box. Give a GeoJSON or KML file in
WGS 84 with one polygon, which may have holes:

```toml
[[site]]
name = "farm"
polygon = "farm.geojson"     # relative to the project file
node_mean = true             # optional: also write the area-weighted mean
format = "netcdf"            # a boundary is a grid: netCDF only
```

```python
from barra2_dl.mapping import read_polygon

boundary = read_polygon('farm.geojson')              # or polygon_from_geojson(text), polygon_from_kml(text)
print(boundary.bbox(), boundary.area_km2(), boundary.centroid())
```

**Which nodes.** A node is used when its grid cell (the node plus or minus half the spacing) overlaps the outline, the same
cell NCSS uses to decide which nodes a box returns. `boundary.cell_overlap(lats, lons, spacing)` gives the share of each
cell inside the outline; an outline that only touches a cell's edge does not use it. An outline whose bounding box is
smaller than one grid spacing in both directions uses the one node whose cell holds its centroid (for the four-node average
of that point, make a point site with `node_selection = "average4"`).

**Output.** One netCDF file, `<name>_<domain>_<freq>_area_<start>_<end>.nc`, with the grid of the outline's bounding box
(`lat` and `lon` dimensions). Every variable is missing at the nodes not used, `cell_overlap` and `cell_weight` give the
overlap of each cell and its weight in the mean, and the `boundary_*` attributes record the source file, size, centroid and
how much of the outline lies on the grid. With `node_mean`, every series also has a `<name>_site_mean`: the mean of the used
nodes weighted by overlap area times the cosine of the latitude, by the hybrid method (speed is the mean of the nodes' own
speeds, direction comes from the mean components, so mean speed is not `hypot(ua, va)`). A mean smooths the series, so use the node
series, not the mean, for extremes and gusts.

**What a file may hold**, and the limits on its size, are in the [project-file reference](project-file.md#polygon). The files
downloaded are those of an area download for the bounding box widened by 1% of the grid spacing, so two outlines with the
same box share a cache.

## Re-running and the cache

A file already in the cache folder is not downloaded again, so a re-run resumes. Before any request, every cached
file is checked against what you are asking for:

- a point file (csv or netCDF) must have been requested for the same point, to the 3 decimals the server records;
- an `average4` file must have nodes that surround the point;
- an `area` file must cover the box;
- any file that can't be read (empty, cut short, not csv or netCDF) fails the check.

If a file fails, `CacheMismatchError` lists each one with the location it holds and the one you asked for, and nothing
is downloaded. This happens when you move a site but keep its name, because the filename holds the site name and not the
location. Either rename the site (the `fileout_prefix`) so it gets its own files, or delete the files the error lists
from the cache folder, then run again.

A download is written under a temporary `.part` name and renamed when complete, and an empty response is reported as a
failure, so a run that is stopped part way leaves no file that the next run would trust.

## csv metadata header

`merge.write_csv(ds, folder, prefix)` writes the netCDF route's Dataset as csv, one file per frame, and
`merge.write_df_csv(df, path, ...)` writes the csv route's converted DataFrame under the same header. Each file opens
with `key,value` lines, then a blank line, then the same columns as the csv route:

```text
File,barra2-dl output
Source,"BARRA2 BARRA-R2 reanalysis, Bureau of Meteorology, via NCI THREDDS"
Domain,AUS-11
Time step,1hr
Node selection,nearest
Latitude,-23.54
Longitude,133.36
Elevation,747.6107
Elevation units,m
Requested latitude,-23.5527472
Requested longitude,133.3961111
Distance to node,3.944513246971177
Distance units,km
Time zone,UTC
Time stamp,"instantaneous at the stamp; time-mean variables (pr, rsds) are stamped mid-step"
Dataset versions,"v20231001, v20240516"
Downloaded,2026-12-26
Created by,barra2-dl 0.8.0
License,"CC BY 4.0, Bureau of Meteorology"
References,http://www.bom.gov.au/research/publications/researchreports/BRR-067.pdf
Header lines,22

time,station,latitude[unit="degrees_north"],longitude[unit="degrees_east"],...
```

Latitude and longitude are decimal degrees (south and west negative). Every key is always present, empty when unknown
(for example `Elevation` when no orog file was supplied). For the four-node average the file also has `Node 1` to
`Node 4` lines (position, distance, weight and altitude of each node), `Header lines` is 26, and each node's own file
holds that node's position, distance and altitude.

**Reading it.** `merge.read_csv(path)` returns the frame and the header as a dict. In pandas or other software, skip
the first `Header lines` lines (the count includes the blank line):

```python
path = 'Demo_AUS-11_1hr_nearest_converted_20230101_20230331.csv'  # written in Output 2
frame, header = barra2_dl.merge.read_csv(path)

import pandas as pd

frame = pd.read_csv(path, skiprows=int(header['Header lines']))  # the same frame, without barra2-dl
```

`header=False` writes the bare frame, as the csv route does. Windographer detects and strips a header block like this
on import. Whether it also reads the latitude, longitude and elevation from the header has not been confirmed; if it
doesn't, set them in Windographer's Configure Dataset dialog after importing.

## Progress messages and embedding

The library only logs: it never writes to stdout or configures logging. Its messages go to the `barra2_dl` logger, so
nothing shows until your script or app sets up logging. To see the progress messages, add:

```python
import logging
import sys

logging.basicConfig(stream=sys.stdout, format='%(message)s')
logging.getLogger('barra2_dl').setLevel(logging.INFO)
```

Progress is logged at `INFO`; failed downloads and failed sites at `ERROR`. An app that follows a run shouldn't read the
messages: use the `progress` callback and the returned results (`FileResult` for each file, `SiteResult` or `SiteData` for each site).
An app that isn't written in Python can run the [command line](#command-line) with `--json`.

## Timestamps: :00 and :30

barra2-dl keeps every timestamp exactly as the server returned it, in the cache, the DataFrame, the csv and the
netCDF, for every node selection. It never shifts or resamples.

BARRA2 stamps instantaneous variables (winds, `tas`, `ps`) at the top of the time step, for example 01:00. Variables
averaged over the step (cell methods `time: mean`, such as `pr` and `rsds`) are stamped in the middle of the period they
average, for example 01:30 for 01:00 to 02:00.

- **DataFrame and csv:** downloading both kinds together gives separate :00 and :30 rows, with blanks where a
  variable has no value. Every `wind+density` variable is instantaneous, so this only happens with presets such as
  `environment`.
- **netCDF:** mean variables sit on their own `time_mean` coordinate, with `time_bnds` giving the period each value
  covers, so no rows are padded with blanks. Instantaneous variables use `time`.

If you need one time axis, shift or resample it yourself, after deciding what the average should mean for your
analysis.
