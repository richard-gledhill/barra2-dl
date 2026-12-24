"""This module contains global or default variables required to download barra2-dl data from thredds.nci.org.au."""

import csv
from datetime import timedelta
from importlib.resources import files
from typing import Literal

__all__ = [
    'BARRA2_DOMAINS',
    'BARRA2_DOWNLOAD_FORMATS',
    'BARRA2_FIXED_FREQ',
    'BARRA2_FIXED_VARS_AUTO',
    'BARRA2_FREQS',
    'BARRA2_GRID_SPACING',
    'BARRA2_INDEX',
    'BARRA2_NODE_SELECTIONS',
    'BARRA2_OUTPUT_FORMATS',
    'BARRA2_PRESETS',
    'BARRA2_PRESET_DEFAULT',
    'BARRA2_URL',
    'BARRA2_VARS',
    'BARRA2_VAR_ALIASES',
    'BARRA2_VAR_INFO',
    'BARRA2_WIND_VARS',
    'DownloadFormat',
    'FileStatus',
    'NodeSelection',
    'OutputFormat',
    'SiteStatus',
]

# Todo from .mapping import LatLonBBox

BARRA2_INDEX = [
    'time',
    'station',
    'latitude[unit="degrees_north"]',
    'longitude[unit="degrees_east"]',
]
"""The columns that identify a row of the downloaded CSVs: time, station, latitude and longitude.

Pass it to `merge_csvs_to_df` to join the per-variable files.
"""

BARRA2_WIND_VARS: list[tuple[str, str, int]] = [
    ('uas', 'vas', 10),
    ('ua50m', 'va50m', 50),
    ('ua100m', 'va100m', 100),
    ('ua150m', 'va150m', 150),
    ('ua200m', 'va200m', 200),
    ('ua250m', 'va250m', 250),
    ('ua1500m', 'va1500m', 1500),
]
"""The height wind pairs, each as (ua, va, height in metres above ground), by BARRA2 server name.

`convert_wind_components` derives a wind speed and direction for each pair found in the data. The names are the same on
every domain and frequency with height winds. uas/vas are the 10 m winds; there is no ua10m/va10m on the server.
"""

BARRA2_VAR_ALIASES = {'ua10m': 'uas', 'va10m': 'vas'}
"""Names barra2-dl accepts in place of a BARRA2 server variable, as {alias: server name}.

You can ask for an alias; it is downloaded under the server name. The converted output uses the alias, so the 10 m wind
is named like the other heights.
"""

BARRA2_DOMAINS = {'AUS-11': 'BARRA-R2', 'AUST-04': 'BARRA-C2'}
"""The supported BARRA2 domains, each with the model that produced it.

A key is what you pass as `domain=`.
"""

BARRA2_FREQS = {
    'AUS-11': {'1hr': timedelta(hours=1)},
    'AUST-04': {'1hr': timedelta(hours=1), '20min': timedelta(minutes=20)},
}
"""The frequencies you can download for each domain, each with its time step.

A frequency is what you pass as `freq=`; 1hr is the default.
"""

BARRA2_FIXED_FREQ = 'fx'
"""The frequency folder of the fixed (time-invariant) fields such as orog and sftlf, which are fetched once per node.

Use it in `BARRA2_VARS` to see which fixed fields a domain has.
"""


def _read_inventory() -> list[dict[str, str]]:
    """Read the BARRA2 variable inventory shipped in barra2_dl/data, built by scripts/build_barra2_inventory.py."""
    text = files('barra2_dl').joinpath('data', 'barra2_variables.csv').read_text(encoding='utf-8')
    return list(csv.DictReader(text.splitlines()))


BARRA2_VARS: dict[tuple[str, str], frozenset[str]] = {}
"""The variables you can download, keyed by (domain, freq). The fixed fields are under (domain, 'fx').

Read from the variable inventory shipped with the package when it is imported.
"""
BARRA2_VAR_INFO: dict[tuple[str, str, str], dict[str, str]] = {}
"""The `units`, `cell_methods` and `long_name` of each variable, keyed by (domain, freq, var).

Read from the variable inventory shipped with the package when it is imported.
"""
for _row in _read_inventory():
    _key = (_row['domain'], _row['freq'])
    BARRA2_VARS[_key] = BARRA2_VARS.get(_key, frozenset()) | {_row['var']}
    BARRA2_VAR_INFO[(*_key, _row['var'])] = {k: _row[k] for k in ('units', 'cell_methods', 'long_name')}

BARRA2_FIXED_VARS_AUTO = ['orog']
"""The fixed fields added to every download, once per node, so you don't need to ask for them.

orog is the altitude of the node.
"""

_WIND = ['uas', 'vas', 'ua50m', 'va50m', 'ua100m', 'va100m', 'ua150m', 'va150m', 'ua200m', 'va200m', 'ua250m', 'va250m']
_DENSITY = ['ps', 'tas', 'ta50m', 'ta100m', 'ta150m', 'ta200m', 'ta250m', 'hurs']
BARRA2_PRESETS = {
    'wind': _WIND,
    'wind+density': _WIND + _DENSITY,
    'wind+stability': _WIND + _DENSITY + ['zmla', 'hfss'],
    'extremes': ['sfcWindmax', 'wsgsmax'],
    'environment': ['pr', 'rsds', 'hurs', 'tas'],
    'site': ['sftlf'],
}
"""Named lists of variables for wind energy assessment. All are available at 1hr on both domains.

- `wind`: ua and va at 10, 50, 100, 150, 200 and 250 m.
- `wind+density`: `wind` with surface pressure, temperatures from 2 to 250 m and humidity, for air density.
- `wind+stability`: `wind+density` with boundary layer height and sensible heat flux.
- `extremes`: maximum wind speed and wind gust.
- `environment`: precipitation, solar radiation, humidity and temperature.
- `site`: land fraction, a fixed field.

Get the list for a domain and frequency with `preset_variables`, which checks that it is available there.
"""

BARRA2_PRESET_DEFAULT = 'wind+density'
"""The name of the preset to use when you have no preference."""

BARRA2_GRID_SPACING = {'AUS-11': 0.11, 'AUST-04': 0.04}
"""The grid spacing of each domain in degrees (about 11 km and 4 km).

It sizes the download window around a point for the four-node average. The nodes themselves always come from the
server's response, so don't compute node positions from it.
"""

BARRA2_NODE_SELECTIONS = ('nearest', 'average4', 'area', 'nodes')
"""The ways of choosing the nodes for a site.

- `nearest`: the nearest node to the point.
- `average4`: the average of the four nodes around the point.
- `area`: every node in a box you give (netCDF only).
- `nodes`: nodes you choose by their exact latitude and longitude (netCDF only).
"""

# How close, in degrees, a chosen node's latitude and longitude must be to a node of the grid to name it. Far below the
# smallest spacing (0.04), so no two nodes are confused, and enough to forgive a value rounded by hand.
_BARRA2_NODE_TOLERANCE = 1e-4

# The share of a grid cell a boundary must cover for the node to be used, so a boundary that only touches a cell
# edge does not use it
_BARRA2_OVERLAP_MIN = 1e-9

BARRA2_OUTPUT_FORMATS = ('csv', 'netcdf')
"""What `run_site` can write: CSV files or a netCDF file."""

BARRA2_DOWNLOAD_FORMATS = ('netcdf4', 'csv')
"""The formats `run_site` can request its downloads in."""

type NodeSelection = Literal['nearest', 'average4', 'area', 'nodes']
"""A way of choosing nodes, one of `BARRA2_NODE_SELECTIONS`."""
type OutputFormat = Literal['csv', 'netcdf']
"""An output format, one of `BARRA2_OUTPUT_FORMATS`."""
type DownloadFormat = Literal['netcdf4', 'csv']
"""A download format, one of `BARRA2_DOWNLOAD_FORMATS`."""
type FileStatus = Literal['downloaded', 'skipped', 'failed', 'cancelled']
"""What happened to one file of a download. 'skipped' means it was already on disk."""
type SiteStatus = Literal['ok', 'partial', 'failed', 'cancelled']
"""How the run for one site ended. 'partial' means the output was written but some files are missing."""

# Reference url:
# https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUST-04/BOM/ERA5/
# historical/hres/BARRA-C2/v1/20min/ua50m/latest/
# ua50m_AUST-04_ERA5_historical_hres_BOM_BARRA-C2_v1_20min_202001-202001.nc?
# var=ua50m&latitude=-33.88&longitude=151.18
# &time_start=2020-01-01T00:00:00Z&time_end=2020-01-31T23:40:00Z&timeStride=&vertCoord=&accept=csv
BARRA2_URL = (
    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/{domain}/BOM/ERA5'
    '/historical/hres/{model}/v1/{freq}/{var}/latest/'
    '{var}_{domain}_ERA5_historical_hres_BOM_{model}_v1_{freq}_{year}{month:02d}-{year}{month:02d}.nc'
    '?var={var}&latitude={latitude}&longitude={longitude}'
    '&time_start={time_start_str}&time_end={time_end_str}'
    '&timeStride=&vertCoord='
    '&accept={fileout_type}'
)
"""The THREDDS NetCDF Subset Service url of a point time series, for any domain and frequency.

Pass it as `barra2_url` to `point_data_urlfilenames`, which fills in the placeholders.
"""

# Fixed (fx) fields have one file per domain, with no month in the name and no time range
# Reference url:
# https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/
# fx/orog/latest/orog_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1.nc?
# var=orog&latitude=-33.88&longitude=151.18&accept=csv
_BARRA2_URL_FX = (
    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/{domain}/BOM/ERA5'
    '/historical/hres/{model}/v1/fx/{var}/latest/'
    '{var}_{domain}_ERA5_historical_hres_BOM_{model}_v1.nc'
    '?var={var}&latitude={latitude}&longitude={longitude}'
    '&accept={fileout_type}'
)

# Bounding-box (grid) requests return a (time, lat, lon) grid of real nodes, as netCDF4 only. NCSS returns the
# nodes whose grid cell overlaps the box, so a box of one grid spacing either side of a site returns a 3 x 3 grid.
# Reference url:
# https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/
# 1hr/ua50m/latest/ua50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202301-202301.nc?
# var=ua50m&north=-23.44&south=-23.66&east=133.51&west=133.29&horizStride=1
# &time_start=2023-01-01T00:00:00Z&time_end=2023-01-31T23:00:00Z&accept=netcdf4
_BARRA2_URL_BBOX = (
    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/{domain}/BOM/ERA5'
    '/historical/hres/{model}/v1/{freq}/{var}/latest/'
    '{var}_{domain}_ERA5_historical_hres_BOM_{model}_v1_{freq}_{year}{month:02d}-{year}{month:02d}.nc'
    '?var={var}&north={north}&south={south}&east={east}&west={west}&horizStride=1'
    '&time_start={time_start_str}&time_end={time_end_str}'
    '&accept={fileout_type}'
)

# The same for a fixed (fx) field, which has no time range
_BARRA2_URL_FX_BBOX = (
    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/{domain}/BOM/ERA5'
    '/historical/hres/{model}/v1/fx/{var}/latest/'
    '{var}_{domain}_ERA5_historical_hres_BOM_{model}_v1.nc'
    '?var={var}&north={north}&south={south}&east={east}&west={west}&horizStride=1'
    '&accept={fileout_type}'
)
