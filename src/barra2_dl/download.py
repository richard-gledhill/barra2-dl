"""This module contains the barra2 download function(s)."""

import calendar
import csv
import difflib
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from importlib.metadata import version
from multiprocessing.pool import ThreadPool
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pandas as pd
import requests
import xarray as xr

from barra2_dl.globals import (
    _BARRA2_URL_BBOX,
    _BARRA2_URL_FX,
    _BARRA2_URL_FX_BBOX,
    BARRA2_DOMAINS,
    BARRA2_FIXED_FREQ,
    BARRA2_FIXED_VARS_AUTO,
    BARRA2_FREQS,
    BARRA2_GRID_SPACING,
    BARRA2_PRESETS,
    BARRA2_URL,
    BARRA2_VAR_ALIASES,
    BARRA2_VAR_INFO,
    BARRA2_VARS,
    FileStatus,
)
from barra2_dl.mapping import LatLonBBox, LatLonPoint, bracket_index

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

__all__ = [
    'CacheMismatchError',
    'FileResult',
    'InventoryChange',
    'InventoryCheckError',
    'ProgressCallback',
    'area_data_urlfilenames',
    'cache_problems',
    'default_workers',
    'download_multithread',
    'download_serial',
    'inventory_changes',
    'list_variables',
    'nodes_data_urlfilenames',
    'point_data_urlfilenames',
    'preset_variables',
    'resolve_variable_versions',
]


# region Constants and types
type URLFilenamePair = tuple[str, str]

# the longest wait before a retry, in seconds; the waits double from 1
_MAX_RETRY_DELAY = 60

# how far a cached point's requested location may differ from the request, in degrees: NCSS writes 3 decimals
_POINT_TOLERANCE = 0.0005
_STATION_PATTERN = re.compile(r'GridPointRequestedAt\[(\d+(?:\.\d+)?)([NS])_(\d+(?:\.\d+)?)([EW])\]')


@dataclass(frozen=True)
class FileResult:
    """What happened to one file of a download: its filename, status, last HTTP status code, attempts and error."""

    filename: str
    status: FileStatus
    status_code: int | None = None
    attempts: int = 0
    error: str | None = None


type ProgressCallback = Callable[[int, int, FileResult], None]


@dataclass(frozen=True)
class InventoryChange:
    """How the server's variables differ from the installed list, for one domain and frequency ('fx': fixed fields).

    Attributes:
        domain: BARRA2 domain, a key of BARRA2_DOMAINS.
        freq: BARRA2 frequency, or 'fx' for the fixed fields.
        added: Variables on the server that this version doesn't list, sorted.
        removed: Variables this version lists that are no longer on the server, sorted.
    """

    domain: str
    freq: str
    added: list[str]
    removed: list[str]

    def __str__(self) -> str:
        """Format as '<domain> <freq>: added <names>; removed <names>'."""
        parts = [
            f'{verb} {", ".join(names)}' for verb, names in (('added', self.added), ('removed', self.removed)) if names
        ]
        return f'{self.domain} {self.freq}: {"; ".join(parts)}'


# endregion


# region Errors
class CacheMismatchError(ValueError):
    """Cached files that don't match the request, or can't be read; raised before any request is made.

    Attributes:
        problems (list[tuple[str, str]]): The (filename, reason) of each failing file.
    """

    def __init__(self, problems: list[tuple[str, str]], folder_path: str | Path) -> None:
        """Build the message listing each failing file and how to fix it."""
        self.problems = problems
        listing = '\n'.join(f'  {name}: {reason}' for name, reason in problems)
        super().__init__(
            f"Cached files don't match the request:\n{listing}\n"
            f'Rename the site (the filename prefix) or delete these files from {folder_path}, then run again.'
        )


class InventoryCheckError(RuntimeError):
    """The server's variable list could not be read, so it can't be compared with the installed one."""


# endregion


# region Public API
def point_data_urlfilenames(
    barra2_url: str,
    barra2_vars: list,
    latitude: float | int,
    longitude: float | int,
    start_datetime: str | datetime,
    end_datetime: str | datetime,
    fileout_prefix: str | None = None,
    fileout_type: str | None = None,
    *,
    domain: str = 'AUS-11',
    freq: str = '1hr',
    node_selection: str = 'nearest',
) -> list[URLFilenamePair]:
    """Generate a list of URLs and Filenames for downloading barra2 point data.

    Uses nearest node for each var in barra2_vars for a given time period, or with node_selection='average4' the grid
    of nodes around the site, for merge.merge_netcdf_to_dataset to average.
    List of URLs and filenames can be used to download files.
    URLs and filenames for each month between start and end datetime.
    filenames as f'{fileout_prefix}_{domain}_{freq}_{var}_{time_start[:10]}_{time_end[:10]}.{fileout_type}'
    fileout_type 'csv_file' (the default for the nearest node) downloads csv for merge_csvs_to_df; 'netcdf4' downloads
    netCDF4 (extension nc) for merge.merge_netcdf_to_dataset. Both can share a cache folder.

    Every variable is checked against the inventory BARRA2_VARS before any URL is built. Fixed (fx) fields such as
    orog and sftlf have no time axis, so each gets one request, named f'{fileout_prefix}_{domain}_fx_{var}.csv'.
    The node altitude, orog, is added automatically whenever at least one variable is requested.

    node_selection='average4' makes one small bounding-box request per variable-month around the point, sized from
    BARRA2_GRID_SPACING, only to fetch the real nodes around it. The merge averages the four that surround the point
    with inverse-distance weights and ignores the rest of the response.
    A grid can't be written as csv, so it is always netCDF4, and its filenames carry average4:
    f'{fileout_prefix}_{domain}_{freq}_average4_{var}_{time_start[:10]}_{time_end[:10]}.nc'.

    Args:
        barra2_url (str): BARRA2_URL from barra2_dl.globals, or another template with a {freq} placeholder.
        barra2_vars (list): Use from barra2-dl.globals, a preset from preset_variables, or set explicitly.
            Aliases in BARRA2_VAR_ALIASES (ua10m, va10m) are downloaded under their server name (uas, vas).
        latitude (float |int):  Point latitude.
        longitude (float |int):  Point longitude.
        start_datetime (str | datetime): Used to define start of inclusive download period
        end_datetime (str | datetime): Used to define end of inclusive download period
        fileout_prefix (str | None): Prefix for the filenames, e.g. a location reference. Default none.
        fileout_type (str | None): Download format, 'csv_file' or 'netcdf4'. Default csv_file for the nearest node and
            netcdf4 for average4.
        domain (str): BARRA2 domain, a key of BARRA2_DOMAINS. Default 'AUS-11'.
        freq (str): BARRA2 frequency available for the domain in BARRA2_FREQS. Default '1hr'.
        node_selection (str): 'nearest' (default) or 'average4'. For an area use area_data_urlfilenames.

    Returns:
        point_data_urlfilenamepair(list[URLFilenamePair])

    Raises:
        ValueError: If fileout_type is not 'csv_file' or 'netcdf4' (or is csv with average4), node_selection is not
            'nearest' or 'average4', barra2_url has no {freq} placeholder, the domain and freq are not in BARRA2_FREQS,
            or a variable is not available at that domain and freq.

    Examples:
        >>> from barra2_dl.globals import BARRA2_URL
        >>> pairs = point_data_urlfilenames(
        ...     BARRA2_URL, ['ua10m'], -33.88, 151.18, '2020-01-01', '2020-01-31', 'site',
        ...     domain='AUST-04', freq='20min',
        ... )
        >>> [name for _, name in pairs]
        ['site_AUST-04_20min_uas_20200101_20200131.csv', 'site_AUST-04_fx_orog.csv']
        >>> 'time_end=2020-01-31T23:40:00Z' in pairs[0][0]
        True
        >>> pairs = point_data_urlfilenames(
        ...     BARRA2_URL, ['ua10m'], -33.88, 151.18, '2020-01-01', '2020-01-31', 'site', node_selection='average4',
        ... )
        >>> [name for _, name in pairs]
        ['site_AUS-11_1hr_average4_uas_20200101_20200131.nc', 'site_AUS-11_fx_average4_orog.nc']
        >>> 'north=-33.77&south=-33.99&east=151.29&west=151.07' in pairs[0][0]
        True
    """
    if node_selection not in ('nearest', 'average4'):
        raise ValueError(f'node_selection <{node_selection}> is not supported here; use nearest or average4.')
    fileout_type = _resolve_fileout_type(fileout_type, node_selection)
    # a template filled in for one frequency would build urls that ignore domain and freq
    if '{freq}' not in barra2_url:
        raise ValueError('barra2_url has no {freq} placeholder; pass BARRA2_URL with domain= and freq= instead.')
    _check_domain_freq(domain, freq)
    if node_selection == 'nearest':
        return _build_pairs(
            (barra2_url, _BARRA2_URL_FX),
            {'latitude': latitude, 'longitude': longitude},
            (barra2_vars, domain, freq, '', fileout_type),
            (start_datetime, end_datetime, fileout_prefix),
        )
    spacing = BARRA2_GRID_SPACING[domain]
    box = {
        'north': round(float(latitude) + spacing, 6),
        'south': round(float(latitude) - spacing, 6),
        'east': round(float(longitude) + spacing, 6),
        'west': round(float(longitude) - spacing, 6),
    }
    return _build_pairs(
        (_BARRA2_URL_BBOX, _BARRA2_URL_FX_BBOX),
        box,
        (barra2_vars, domain, freq, 'average4', fileout_type),
        (start_datetime, end_datetime, fileout_prefix),
    )


def area_data_urlfilenames(
    bbox: LatLonBBox,
    barra2_vars: list,
    start_datetime: str | datetime,
    end_datetime: str | datetime,
    fileout_prefix: str | None = None,
    fileout_type: str = 'netcdf4',
    *,
    domain: str = 'AUS-11',
    freq: str = '1hr',
) -> list[URLFilenamePair]:
    """Generate a list of URLs and Filenames for downloading barra2 data for every node in a bounding box.

    One bounding-box request per variable-month returns a (time, lat, lon) grid of real nodes; merge it with
    merge.merge_netcdf_to_dataset(..., node_selection='area'). A grid can't be written as csv, so only netcdf4 is
    supported. NCSS returns the nodes whose grid cell overlaps the box. The box is in the filename so a different area
    has its own cache files:
    f'{fileout_prefix}_{domain}_{freq}_area_n{north}_s{south}_e{east}_w{west}_{var}_{time_start[:10]}_{time_end[:10]}.nc'

    Variables are checked and fixed fields (orog added automatically) handled as in point_data_urlfilenames.

    Args:
        bbox (LatLonBBox): The area, from barra2_dl.mapping.
        barra2_vars (list): A preset from preset_variables, or set explicitly. Aliases are resolved as for points.
        start_datetime (str | datetime): Used to define start of inclusive download period
        end_datetime (str | datetime): Used to define end of inclusive download period
        fileout_prefix (str | None): Prefix for the filenames, e.g. a wind farm reference. Default none.
        fileout_type (str): Download format; only 'netcdf4'.
        domain (str): BARRA2 domain, a key of BARRA2_DOMAINS. Default 'AUS-11'.
        freq (str): BARRA2 frequency available for the domain in BARRA2_FREQS. Default '1hr'.

    Returns:
        list[URLFilenamePair]

    Raises:
        ValueError: If fileout_type is not 'netcdf4', the box is not north of its south and east of its west, the
            domain and freq are not in BARRA2_FREQS, or a variable is not available at that domain and freq.

    Examples:
        >>> from barra2_dl.mapping import LatLonBBox, bracket_index
        >>> box = LatLonBBox(north=-23.4, south=-23.7, east=133.5, west=133.2)
        >>> pairs = area_data_urlfilenames(box, ['ua50m'], '2020-01-01', '2020-01-31', 'farm')
        >>> for _, name in pairs:
        ...     print(name)
        farm_AUS-11_1hr_area_n-23.4_s-23.7_e133.5_w133.2_ua50m_20200101_20200131.nc
        farm_AUS-11_fx_area_n-23.4_s-23.7_e133.5_w133.2_orog.nc
    """
    if fileout_type != 'netcdf4':
        raise ValueError(f'An area is a grid and can only be downloaded as netcdf4, not {fileout_type}.')
    if bbox.north <= bbox.south or bbox.east <= bbox.west:
        raise ValueError(f'Invalid box <{bbox}>: north must be greater than south and east greater than west.')
    _check_domain_freq(domain, freq)
    box = {'north': float(bbox.north), 'south': float(bbox.south), 'east': float(bbox.east), 'west': float(bbox.west)}
    tag = f'area_n{box["north"]:g}_s{box["south"]:g}_e{box["east"]:g}_w{box["west"]:g}'
    return _build_pairs(
        (_BARRA2_URL_BBOX, _BARRA2_URL_FX_BBOX),
        box,
        (barra2_vars, domain, freq, tag, fileout_type),
        (start_datetime, end_datetime, fileout_prefix),
    )


def nodes_data_urlfilenames(
    nodes: Sequence[LatLonPoint],
    barra2_vars: list,
    start_datetime: str | datetime,
    end_datetime: str | datetime,
    fileout_prefix: str | None = None,
    *,
    domain: str = 'AUS-11',
    freq: str = '1hr',
) -> list[URLFilenamePair]:
    """Generate a list of URLs and Filenames for downloading barra2 data for chosen nodes.

    One bounding-box request per variable-month returns a (time, lat, lon) grid of real nodes; merge it with
    merge.merge_netcdf_to_dataset(..., node_selection='nodes', nodes=nodes), which picks the chosen nodes out by their
    exact latitude and longitude. The box is the bounding box of the nodes widened by a quarter of the grid spacing on
    every side. That is midway between a node and the edge of its cell, so the box sits off the cell edges (NCSS counts
    a cell touching the north or east of a box but not the south or west) and returns exactly the block of nodes
    between the chosen ones. The box, at 4 decimals, is in the filename so a different choice has its own cache files:
    f'{fileout_prefix}_{domain}_{freq}_nodes_n{north}_s{south}_e{east}_w{west}_{var}_{time_start[:10]}_{time_end[:10]}.nc'

    Variables are checked and fixed fields (orog added automatically) handled as in point_data_urlfilenames. A grid
    can't be written as csv, so the download is always netCDF4.

    Args:
        nodes (Sequence[LatLonPoint]): The exact node latitudes and longitudes, e.g. from mapping.nearest_nodes.
        barra2_vars (list): A preset from preset_variables, or set explicitly. Aliases are resolved as for points.
        start_datetime (str | datetime): Used to define start of inclusive download period
        end_datetime (str | datetime): Used to define end of inclusive download period
        fileout_prefix (str | None): Prefix for the filenames, e.g. a site reference. Default none.
        domain (str): BARRA2 domain, a key of BARRA2_DOMAINS. Default 'AUS-11'.
        freq (str): BARRA2 frequency available for the domain in BARRA2_FREQS. Default '1hr'.

    Returns:
        list[URLFilenamePair]

    Raises:
        ValueError: If there are no nodes, the domain and freq are not in BARRA2_FREQS, or a variable is not available
            at that domain and freq.

    Examples:
        >>> from barra2_dl.mapping import LatLonPoint
        >>> nodes = [LatLonPoint(-23.54, 133.36), LatLonPoint(-23.43, 133.36)]
        >>> pairs = nodes_data_urlfilenames(nodes, ['ua50m'], '2020-01-01', '2020-01-31', 'site')
        >>> pairs[-1][1]
        'site_AUS-11_fx_nodes_n-23.4025_s-23.5675_e133.3875_w133.3325_orog.nc'
        >>> 'north=-23.4025&south=-23.5675&east=133.3875&west=133.3325' in pairs[0][0]
        True
    """
    if not nodes:
        raise ValueError('Give at least one node.')
    _check_domain_freq(domain, freq)
    margin = BARRA2_GRID_SPACING[domain] / 4
    lats, lons = [float(node.lat) for node in nodes], [float(node.lon) for node in nodes]
    box = {
        'north': round(max(lats) + margin, 6),
        'south': round(min(lats) - margin, 6),
        'east': round(max(lons) + margin, 6),
        'west': round(min(lons) - margin, 6),
    }
    tag = f'nodes_n{box["north"]:.4f}_s{box["south"]:.4f}_e{box["east"]:.4f}_w{box["west"]:.4f}'
    return _build_pairs(
        (_BARRA2_URL_BBOX, _BARRA2_URL_FX_BBOX),
        box,
        (barra2_vars, domain, freq, tag, 'netcdf4'),
        (start_datetime, end_datetime, fileout_prefix),
    )


def preset_variables(
    preset: str,
    domain: str = 'AUS-11',
    freq: str = '1hr',
) -> list[str]:
    """Return the variables of a named preset, checked for the domain and frequency.

    Presets are defined in BARRA2_PRESETS for 1hr data on both domains. At an opt-in frequency such as AUST-04
    20min some variables may not exist; then the preset is rejected rather than downloaded in part.

    Args:
        preset (str): A key of BARRA2_PRESETS, e.g. 'wind+density' (BARRA2_PRESET_DEFAULT).
        domain (str): BARRA2 domain, a key of BARRA2_DOMAINS. Default 'AUS-11'.
        freq (str): BARRA2 frequency available for the domain in BARRA2_FREQS. Default '1hr'.

    Returns:
        list[str]: The preset's variables, ready for point_data_urlfilenames.

    Raises:
        ValueError: If the preset is unknown, the domain and freq are not supported, or the preset needs variables
            that are not available at that domain and freq.

    Examples:
        >>> preset_variables('wind', 'AUST-04', '20min')[:4]
        ['uas', 'vas', 'ua50m', 'va50m']
    """
    if preset not in BARRA2_PRESETS:
        raise ValueError(f'Unknown preset <{preset}>. Presets: {", ".join(BARRA2_PRESETS)}.')
    _check_domain_freq(domain, freq)

    available = BARRA2_VARS[(domain, freq)] | BARRA2_VARS[(domain, BARRA2_FIXED_FREQ)]
    missing = [var for var in BARRA2_PRESETS[preset] if var not in available]
    if missing:
        usable = [name for name, variables in BARRA2_PRESETS.items() if set(variables) <= available]
        message = (
            f'Preset <{preset}> needs {", ".join(missing)}, which are not available at {domain} {freq}; '
            f'they are available at 1hr. Presets available at {domain} {freq}: {", ".join(usable)}.'
        )
        logger.error(message)
        raise ValueError(message)
    return list(BARRA2_PRESETS[preset])


def list_variables(
    domain: str | None = None,
    freq: str | None = None,
    search: str | None = None,
    preset: str | None = None,
) -> pd.DataFrame:
    """List the variables that can be downloaded, from the inventory shipped with barra2-dl.

    The list is as it was when the installed version was built; no request is made to the server. With no arguments
    it is the full list, including the fixed (fx) fields such as orog. Each argument only narrows it.
    ua10m and va10m are not listed: they are aliases of uas and vas, which downloads accept too.

    A preset is listed even where only some of its variables are available, as at AUST-04 20min. Use preset_variables
    to check that the whole preset can be downloaded.

    Args:
        domain (str | None): BARRA2 domain, a key of BARRA2_DOMAINS. Default all domains.
        freq (str | None): A frequency in BARRA2_FREQS, or 'fx' for the fixed fields. Default all of them.
        search (str | None): Plain text to find in the variable name or long name, ignoring case. Default no filter.
        preset (str | None): A key of BARRA2_PRESETS, to list only its variables. The variable of 'site' is a fixed
            field, listed under the freq 'fx'. Default no filter.

    Returns:
        pd.DataFrame: A new frame with columns domain, freq, var, units, cell_methods and long_name. It has no rows
            if nothing matches.

    Raises:
        ValueError: If the domain, freq or preset is unknown, or the domain doesn't have the freq.

    Examples:
        >>> list_variables().columns.tolist()
        ['domain', 'freq', 'var', 'units', 'cell_methods', 'long_name']
        >>> list_variables('AUS-11', '1hr', search='GUST')['var'].tolist()
        ['wsgsmax']
        >>> list_variables('AUS-11', '1hr', preset='extremes')['var'].tolist()
        ['sfcWindmax', 'wsgsmax']
    """
    if domain is not None and domain not in BARRA2_DOMAINS:
        raise ValueError(f'Unknown domain <{domain}>. Domains: {", ".join(BARRA2_DOMAINS)}.')
    if freq is not None:
        domains = list(BARRA2_DOMAINS) if domain is None else [domain]
        freqs = [*dict.fromkeys(f for d in domains for f in BARRA2_FREQS[d]), BARRA2_FIXED_FREQ]
        if freq not in freqs:
            at_domain = '' if domain is None else f' at {domain}'
            raise ValueError(f'Unknown freq <{freq}>{at_domain}. Frequencies: {", ".join(freqs)}.')
    if preset is not None and preset not in BARRA2_PRESETS:
        raise ValueError(f'Unknown preset <{preset}>. Presets: {", ".join(BARRA2_PRESETS)}.')

    table = pd.DataFrame(
        [{'domain': d, 'freq': f, 'var': var, **info} for (d, f, var), info in BARRA2_VAR_INFO.items()],
        columns=['domain', 'freq', 'var', 'units', 'cell_methods', 'long_name'],
    )
    if domain is not None:
        table = table[table['domain'] == domain]
    if freq is not None:
        table = table[table['freq'] == freq]
    if search is not None:
        found = [table[column].str.contains(search, case=False, regex=False) for column in ('var', 'long_name')]
        table = table[found[0] | found[1]]
    if preset is not None:
        table = table[table['var'].isin(BARRA2_PRESETS[preset])]
    return table.reset_index(drop=True)


def inventory_changes(*, timeout: float = 60) -> list[InventoryChange]:
    """Compare the variables BARRA2 serves now with the list this version of barra2-dl was built with.

    One small request is made to the THREDDS catalogue for each domain and frequency in BARRA2_FREQS, and for each
    domain's fixed fields. It only reports: the installed list (BARRA2_VARS) doesn't change, and an added variable can
    be downloaded once a barra2-dl release lists it. Nothing else in the library calls this. Only names are
    compared, not units or descriptions.

    Args:
        timeout (float): Seconds to wait for the server on each request. Default 60.

    Returns:
        list[InventoryChange]: One entry per domain and frequency that differs, empty if the list is up to date.

    Raises:
        InventoryCheckError: If the server can't be reached or a catalogue lists no variables.
    """
    changes = []
    with _new_session() as session:
        for (domain, freq), listed in BARRA2_VARS.items():
            served = _server_variables(domain, freq, session, timeout)
            if served != listed:
                changes.append(InventoryChange(domain, freq, sorted(served - listed), sorted(listed - served)))
    return changes


def resolve_variable_versions(
    barra2_vars: list,
    domain: str = 'AUS-11',
    freq: str = '1hr',
    *,
    timeout: float = 20,
) -> dict[str, str]:
    """Look up the dataset version that 'latest' resolves to for each variable, for recording in the output.

    THREDDS serves only 'latest', but each file's attributes name the version it holds (variable_version, e.g.
    'v20240516'). One small OPeNDAP attribute request is made per variable; a variable that can't be resolved is
    recorded as 'latest' and logged. Versions differ between variables, so the result is a dict.

    Args:
        barra2_vars (list): Variables as given to point_data_urlfilenames; aliases (ua10m) are resolved to server names.
        domain (str): BARRA2 domain, a key of BARRA2_DOMAINS. Default 'AUS-11'.
        freq (str): BARRA2 frequency available for the domain in BARRA2_FREQS. Default '1hr'.
        timeout (float): Seconds to wait for the server on each request. Default 20.

    Returns:
        dict[str, str]: The version of each variable under its server name, e.g. {'ua50m': 'v20240516'}. The node
        altitude orog is included.

    Raises:
        ValueError: If the domain and freq are not in BARRA2_FREQS.
    """
    _check_domain_freq(domain, freq)
    server_vars = list(dict.fromkeys(BARRA2_VAR_ALIASES.get(var, var) for var in barra2_vars))
    variables = list(dict.fromkeys([*server_vars, *(BARRA2_FIXED_VARS_AUTO if server_vars else [])]))
    fixed_available = BARRA2_VARS[(domain, BARRA2_FIXED_FREQ)]

    with _thread_sessions() as session, ThreadPool(min(4, max(1, len(variables)))) as pool:

        def look_up(var: str) -> str:
            return _lookup_version(var, domain, freq, var in fixed_available, session(), timeout)

        found = pool.map(look_up, variables)
    return dict(zip(variables, found, strict=True))


def download_serial(
    urlfilenames: list[URLFilenamePair],
    folder_path: str | Path,
    *,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
    timeout: float = 20,
    retries: int = 3,
) -> list[FileResult]:
    """Download all files from urls in list of URLFilenamePairs and save it as folder_path/filename, using a loop.

    A file already in folder_path is skipped. A failed file is retried (see retries), then reported in its
    result and logged, never raised, so one bad month doesn't stop the rest.

    Args:
        urlfilenames (list[URLFilenamePair]): A list of URLFilenamePair of the files to be downloaded.
        folder_path (str | Path): The path where the file should be saved.
        progress (ProgressCallback | None): Called as progress(done, total, result) once per file, in order.
        cancel (threading.Event | None): Once set, no new request starts and the files not yet attempted come back as
            cancelled.
        timeout (float): Seconds to wait for the server to connect, and between bytes of its response. Default 20.
        retries (int): How many times to retry a file after a timeout, connection error, server error (5xx) or empty
            response, waiting 1, 2, 4... seconds (at most 60) before each. 0 turns retries off. Default 3.

    Returns:
        list[FileResult]: One result per input, in input order.

    Raises:
        CacheMismatchError: If a file already in folder_path holds another location than the url requests, or can't be
            read. Raised before any request, with every failing file listed.
        ValueError: If timeout is not above 0 or retries is below 0.

    References:
        https://opensourceoptions.com/use-python-to-download-multiple-files-or-urls-in-parallel/
        https://medium.com/towards-data-science/use-python-to-download-multiple-files-or-urls-in-parallel-1759da9d6535
    """
    _check_request_options(timeout, retries)
    _check_cache(urlfilenames, folder_path)
    # download multiple files in loop
    t0 = time.time()
    with _thread_sessions() as session:
        fetch = partial(
            _fetch, folder_path=folder_path, cancel=cancel, session=session, timeout=timeout, retries=retries
        )
        results = _collect(map(fetch, urlfilenames), len(urlfilenames), progress)
    logger.info(f'Download time: <{time.time() - t0}>')
    return results


def default_workers() -> int:
    """Return the number of parallel downloads used when none is given: one fewer than the CPUs, and at least 1.

    It is worked out each time it is called, on the machine doing the downloading.

    Returns:
        int: The number of workers.
    """
    return max(1, (os.cpu_count() or 1) - 1)


def download_multithread(
    urlfilenames: list[URLFilenamePair],
    folder_path: str | Path,
    *,
    workers: int | None = None,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
    timeout: float = 20,
    retries: int = 3,
) -> list[FileResult]:
    """Download all files from urls in list of URLFilenamePairs and save it as folder_path/filename, using multithread.

    As download_serial, with a pool of workers threads. progress is called from the calling thread, not the workers.

    Args:
        urlfilenames (list[URLFilenamePair]): A list of URLFilenamePair of the files to be downloaded.
        folder_path (str | Path): The path where the file should be saved.
        workers (int): Number of parallel downloads, at least 1. Default None: default_workers(), one fewer
            than the CPUs of the machine it runs on.
        progress (ProgressCallback | None): Called as progress(done, total, result) once per file, in order.
        cancel (threading.Event | None): Once set, no new request starts, the files not yet attempted come back as
            cancelled, and requests already under way finish.
        timeout (float): Seconds to wait for the server to connect, and between bytes of its response. Default 20.
        retries (int): How many times to retry a file after a timeout, connection error, server error (5xx) or empty
            response, waiting 1, 2, 4... seconds (at most 60) before each. 0 turns retries off. Default 3.

    Returns:
        list[FileResult]: One result per input, in input order.

    Raises:
        CacheMismatchError: If a file already in folder_path holds another location than the url requests, or can't be
            read. Raised before any request, with every failing file listed.
        ValueError: If timeout is not above 0 or retries is below 0.

    References:
        https://opensourceoptions.com/use-python-to-download-multiple-files-or-urls-in-parallel/
        https://medium.com/towards-data-science/use-python-to-download-multiple-files-or-urls-in-parallel-1759da9d6535
    """
    _check_request_options(timeout, retries)
    _check_cache(urlfilenames, folder_path)
    # download multiple files in parallel
    t0 = time.time()
    pool_size = max(1, default_workers() if workers is None else workers)
    with _thread_sessions() as session, ThreadPool(pool_size) as pool:
        fetch = partial(
            _fetch, folder_path=folder_path, cancel=cancel, session=session, timeout=timeout, retries=retries
        )
        results = _collect(pool.imap(fetch, urlfilenames), len(urlfilenames), progress)
    logger.info(f'Download time: <{time.time() - t0}>')
    return results


def cache_problems(urlfilenames: list[URLFilenamePair], folder_path: str | Path) -> list[tuple[str, str]]:
    """Return the (filename, reason) of each cached file that doesn't match its url or can't be read.

    Nothing is requested, changed or logged. A file that isn't in the folder isn't a problem. This is what the
    downloads check before any request, and what a plan of a run shows beforehand.

    Args:
        urlfilenames (list[URLFilenamePair]): The files a run would download.
        folder_path (str | Path): The cache folder.

    Returns:
        list[tuple[str, str]]: One pair per failing file, empty if the cache is fine.
    """
    folder = Path(folder_path)
    return [
        (filename, problem)
        for url, filename in urlfilenames
        if (folder / filename).is_file() and (problem := _cached_file_problem(folder / filename, url))
    ]


# endregion


# region Helpers
def _resolve_fileout_type(fileout_type: str | None, node_selection: str) -> str:
    """Return the download format: csv_file for the nearest node and netcdf4 for a grid, unless given; reject others."""
    grid = node_selection != 'nearest'
    fileout_type = fileout_type or ('netcdf4' if grid else 'csv_file')
    if fileout_type not in ('csv_file', 'netcdf4'):
        logger.error(f'Unsupported fileout_type: {fileout_type}')
        raise ValueError(f'{fileout_type} is currently not supported.')
    if grid and fileout_type != 'netcdf4':
        raise ValueError(f'{node_selection} downloads a grid, which can only be netcdf4, not {fileout_type}.')
    return fileout_type


def _build_pairs(
    templates: tuple[str, str],
    location: dict[str, float | int],
    request: tuple[list, str, str, str, str],
    period: tuple[str | datetime, str | datetime, str | None],
) -> list[URLFilenamePair]:
    """Build the (url, filename) pairs: one per variable-month, then one per fixed field.

    templates are the series and fixed-field url templates; location the fields they take for the site or box;
    request the variables, domain, freq, the filename tag for a grid ('' for a point) and the fileout_type; period the
    start, end and filename prefix.
    """
    series_template, fixed_template = templates
    barra2_vars, domain, freq, tag, fileout_type = request
    start_datetime, end_datetime, fileout_prefix = period
    fileout_ext = {'csv_file': 'csv', 'netcdf4': 'nc'}[fileout_type]
    model = BARRA2_DOMAINS[domain]
    step = BARRA2_FREQS[domain][freq]
    tag_part = f'{tag}_' if tag else ''
    prefix_part = '' if fileout_prefix is None else f'{fileout_prefix}_'

    # resolve aliases to server names, dropping repeats such as uas and ua10m
    server_vars = list(dict.fromkeys(BARRA2_VAR_ALIASES.get(var, var) for var in barra2_vars))

    # split the time series from the fixed fields, and reject anything the server doesn't have, before any URL
    fixed_available = BARRA2_VARS[(domain, BARRA2_FIXED_FREQ)]
    series_vars = [var for var in server_vars if var not in fixed_available]
    _check_variables(series_vars, domain, freq)
    fixed_vars = (
        list(dict.fromkeys([*BARRA2_FIXED_VARS_AUTO, *(var for var in server_vars if var in fixed_available)]))
        if server_vars
        else []
    )

    pairs: list[URLFilenamePair] = []

    # each variable is saved in a separate url, and each BARRA2 file is saved by month
    for var in series_vars:
        for date in _list_months(start_datetime, end_datetime, freq='MS'):
            # the month ends one time step before the next month
            time_end = date + timedelta(days=calendar.monthrange(date.year, date.month)[1]) - step
            url = series_template.format(
                domain=domain,
                model=model,
                freq=freq,
                var=var,
                year=date.year,
                month=date.month,
                time_start_str=date.isoformat() + 'Z',
                time_end_str=time_end.isoformat() + 'Z',
                fileout_type=fileout_type,
                **location,
            )
            # the filename includes domain and freq so different runs can share a cache folder
            pairs.append(
                (
                    url,
                    f'{prefix_part}{domain}_{freq}_{tag_part}{var}'
                    f'_{date.strftime("%Y%m%d")}_{time_end.strftime("%Y%m%d")}.{fileout_ext}',
                )
            )

    # fixed fields have one file per domain, so one request each with no time range
    for var in fixed_vars:
        url = fixed_template.format(domain=domain, model=model, var=var, fileout_type=fileout_type, **location)
        pairs.append((url, f'{prefix_part}{domain}_{BARRA2_FIXED_FREQ}_{tag_part}{var}.{fileout_ext}'))

    return pairs


def _check_domain_freq(domain: str, freq: str) -> None:
    """Raise ValueError if the domain and freq are not a supported combination in BARRA2_FREQS."""
    if freq not in BARRA2_FREQS.get(domain, {}):
        supported = ', '.join(f'{d} {f}' for d, freqs in BARRA2_FREQS.items() for f in freqs)
        logger.error(f'Unsupported domain and freq: {domain} {freq}')
        raise ValueError(f'{domain} {freq} is not supported. Supported: {supported}.')


def _check_variables(variables: list[str], domain: str, freq: str) -> None:
    """Raise ValueError naming any time-series variable not in the inventory for the domain and freq."""
    unknown = [var for var in variables if var not in BARRA2_VARS[(domain, freq)]]
    if not unknown:
        return
    message = f'Not available at {domain} {freq}: {", ".join(unknown)}.'
    at_hourly = [var for var in unknown if freq != '1hr' and var in BARRA2_VARS[(domain, '1hr')]]
    if at_hourly:
        message += f' Available at 1hr: {", ".join(at_hourly)}.'
    # a variable that only needs another frequency isn't a typo, so no other name is suggested for it
    message += _suggest_variables([var for var in unknown if var not in at_hourly], domain, freq)
    message += f" See list_variables('{domain}', '{freq}')."
    message += ' If BARRA2 added it recently, inventory_changes() compares this list with the server.'
    logger.error(message)
    raise ValueError(message)


def _suggest_variables(unknown: list[str], domain: str, freq: str) -> str:
    """Return a sentence naming the close matches of each unknown variable, or '' if none has one."""
    available = BARRA2_VARS[(domain, freq)]
    names = [*available, *(alias for alias, var in BARRA2_VAR_ALIASES.items() if var in available)]
    # five, not difflib's three: heights tie on similarity, and three would drop ua100m as a match for ua120m
    matches = {var: difflib.get_close_matches(var, names, n=5) for var in unknown}
    listing = '; '.join(f'{var} -> {", ".join(close)}' for var, close in matches.items() if close)
    return f' Close matches: {listing}.' if listing else ''


def _check_request_options(timeout: float, retries: int) -> None:
    """Raise ValueError if the timeout or the number of retries can't be used."""
    if not 0 < timeout < float('inf'):
        raise ValueError(f'timeout must be a number of seconds above 0; got {timeout}.')
    if retries < 0:
        raise ValueError(f'retries must be 0 or more; got {retries}.')


def _new_session() -> requests.Session:
    """Return a session, which reuses its connection and tells the server that barra2-dl is asking."""
    session = requests.Session()
    session.headers['User-Agent'] = f'barra2-dl/{version("barra2-dl")}'
    return session


@contextmanager
def _thread_sessions() -> Iterator[Callable[[], requests.Session]]:
    """Give a function that returns the calling thread's own session; every session is closed at the end.

    requests doesn't promise that a session can be shared between threads.
    """
    local = threading.local()
    opened: list[requests.Session] = []

    def session() -> requests.Session:
        if not hasattr(local, 'session'):
            local.session = _new_session()
            opened.append(local.session)
        found: requests.Session = local.session
        return found

    try:
        yield session
    finally:
        for each in opened:
            each.close()


def _server_variables(domain: str, freq: str, session: requests.Session, timeout: float = 60) -> set[str]:
    """Return the variables in the THREDDS catalogue of one domain and frequency ('fx' for the fixed fields)."""
    folder = BARRA2_URL.split('/{var}/', 1)[0].replace('/ncss/grid/', '/catalog/')
    url = folder.format(domain=domain, model=BARRA2_DOMAINS[domain], freq=freq) + '/catalog.xml'
    try:
        response = session.get(url, timeout=timeout)
    except requests.RequestException as error:
        raise InventoryCheckError(f'Could not reach the BARRA2 catalogue of {domain} {freq}: {error}') from error
    if response.status_code != 200:
        raise InventoryCheckError(
            f'Could not read the BARRA2 catalogue of {domain} {freq}. Status code: {response.status_code}'
        )
    # the catalogue also lists licence and readme entries
    titles = re.findall(r'xlink:title="([A-Za-z0-9]+)"', response.text)
    variables = set(titles) - {'Licence', 'Readme'}
    if not variables:
        raise InventoryCheckError(f'The BARRA2 catalogue of {domain} {freq} lists no variables.')
    return variables


def _lookup_version(var: str, domain: str, freq: str, fixed: bool, session: requests.Session, timeout: float) -> str:
    """Return the variable_version attribute of one variable's file (any month), or 'latest' if it can't be read."""
    template = _BARRA2_URL_FX if fixed else BARRA2_URL
    url = template.split('?', 1)[0].replace('/ncss/grid/', '/dodsC/')
    url = url.format(domain=domain, model=BARRA2_DOMAINS[domain], freq=freq, var=var, year=2020, month=1) + '.das'
    try:
        response = session.get(url, timeout=timeout)
    except requests.RequestException as error:
        logger.warning(f'Could not resolve the version of <{var}>: {error}')
        return 'latest'
    found = re.search(r'variable_version "([^"]+)"', response.text) if response.status_code == 200 else None
    if found is None:
        logger.warning(f'Could not resolve the version of <{var}>; recorded as latest.')
        return 'latest'
    return found.group(1)


def _list_months(
    start_datetime: str | datetime,
    end_datetime: str | datetime,
    freq: str = 'MS',
) -> list:
    """Generate a list of months between the given start and end datetime.

    This function converts the provided start and end datetime to datetime objects,
    validates them, and then generates a list of dates at the specified frequency
    between the start and end datetime. The month containing start_datetime is always
    included, so the range begins on the first day of that month.

    Args:
        start_datetime (str or datetime-like): The start datetime for generating dates.
        end_datetime (str or datetime-like): The end datetime for generating dates.
        freq (str): The frequency string representing the interval between dates.
                    Default is 'MS' (Month Start).

    Returns:
        list: A list of dates from start to end at the given frequency.

    Raises:
        ValueError: If the provided start_datetime or end_datetime are not valid datetime-like objects.
    """
    try:
        pd.to_datetime(start_datetime)
    except ValueError as error:
        raise ValueError(f'Invalid start_datetime provided: {error}') from None

    try:
        pd.to_datetime(end_datetime)
    except ValueError as error:
        raise ValueError(f'Invalid end_datetime provided: {error}') from None

    # date_range with a month-start freq skips the start month when start is mid-month, so begin on its first day
    first_of_start_month = pd.Timestamp(start_datetime).normalize().replace(day=1)
    return pd.date_range(start=first_of_start_month, end=end_datetime, freq=freq).tolist()


def _fetch(
    urlfilename: URLFilenamePair,
    *,
    folder_path: str | Path,
    cancel: threading.Event | None,
    session: Callable[[], requests.Session],
    timeout: float,
    retries: int,
) -> FileResult:
    """Download one file unless the run was cancelled, in which case say so without a request."""
    url, filename = urlfilename
    if cancel is not None and cancel.is_set():
        return FileResult(filename, 'cancelled')
    return _download_file(url, filename, folder_path, session=session(), timeout=timeout, retries=retries)


def _collect(results: Iterable[FileResult], total: int, progress: ProgressCallback | None) -> list[FileResult]:
    """Gather the results as they arrive, in input order, calling progress(done, total, result) for each."""
    collected: list[FileResult] = []
    for result in results:
        collected.append(result)
        if progress is not None:
            progress(len(collected), total, result)
    return collected


def _download_file(
    url: str,
    file_name: str,
    folder_path: str | Path,
    *,
    session: requests.Session,
    timeout: float = 20,
    retries: int = 3,
) -> FileResult:
    """Download the file from the url and save it as folder_path/filename.

    An existing file is skipped. A timeout, connection error, server error (5xx) or empty response is retried after
    1, 2, 4... seconds, at most _MAX_RETRY_DELAY; any other status (404 included) is not retried. The final
    failure is logged as an error and returned in the result, never raised. The response is written to <file_name>.part
    and renamed, so the final name only ever holds a complete response.

    Args:
        url (str): The URL of the file to be downloaded.
        file_name (str): The name to save the downloaded file.
        folder_path (str | Path): The path where the file should be saved.
        session (requests.Session): The session to make the requests with.
        timeout (float): Seconds to wait for the server.
        retries (int): How many times to retry.

    Returns:
        FileResult: downloaded, skipped or failed, with the last status code, the attempts made and any error.

    Raises:
        FileNotFoundError: If folder does not exist.
    """
    folder = Path(folder_path)
    folder_file = folder / file_name

    # Check if the folder exists
    if not folder.exists():
        logger.error(f'{folder_path} does not exist.')
        raise FileNotFoundError(f'The folder {folder_path} does not exist. Create folder first.')

    # Check if the file already exists else download the url to the file
    if folder_file.exists():
        logger.info(f'<{file_name}> already exists in the folder <{folder_path}>. File not downloaded.')
        return FileResult(file_name, 'skipped')

    status_code: int | None = None
    error = ''
    attempt = 0
    while True:
        attempt += 1
        try:
            response = session.get(url, timeout=timeout)
        except requests.RequestException as exception:
            status_code, error, retry = None, f'{type(exception).__name__}: {exception}', True
        else:
            status_code = response.status_code
            if status_code == 200 and response.content:
                # the final name only ever holds a complete response: write beside it, then rename
                part_file = folder / f'{file_name}.part'
                part_file.write_bytes(response.content)
                part_file.replace(folder_file)
                logger.info(f'<{file_name}> downloaded to <{folder_path}>')
                return FileResult(file_name, 'downloaded', status_code, attempt)
            error = 'The response was empty.' if status_code == 200 else f'Status code: {status_code}'
            retry = status_code == 200 or status_code >= 500
        if not retry or attempt > retries:
            break
        time.sleep(min(2 ** (attempt - 1), _MAX_RETRY_DELAY))
    logger.error(f'<{file_name}> Failed to download. {error}')
    return FileResult(file_name, 'failed', status_code, attempt, error)


def _check_cache(urlfilenames: list[URLFilenamePair], folder_path: str | Path) -> None:
    """Raise CacheMismatchError, before any request, if a cached file doesn't match its url or can't be read."""
    problems = cache_problems(urlfilenames, folder_path)
    for filename, problem in problems:
        logger.error(f'<{filename}> {problem}')
    if problems:
        raise CacheMismatchError(problems, folder_path)


def _cached_file_problem(path: Path, url: str) -> str | None:
    """Return why the cached file doesn't match the request in url, or None if it does.

    The request is the location in the url query: a point (latitude, longitude) or a box (north, south, east, west).
    A url with neither isn't a BARRA2 request and isn't checked.
    """
    query = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
    try:
        if {'latitude', 'longitude'} <= query.keys():
            requested = (float(query['latitude']), float(query['longitude']))
            holds = _csv_point(path) if query.get('accept') == 'csv_file' else _netcdf_point(path)
            return _point_problem(holds, requested)
        if {'north', 'south', 'east', 'west'} <= query.keys():
            box = {key: float(query[key]) for key in ('north', 'south', 'east', 'west')}
            with xr.open_dataset(path) as ds:
                return _grid_problem(ds, box, '_average4_' in path.name)
    except (OSError, ValueError, KeyError, IndexError, csv.Error):
        return "can't be read"
    return None


def _csv_point(path: Path) -> tuple[float, float]:
    """Return the requested (lat, lon) in the station column of a point csv, reading only its first two lines."""
    with path.open(newline='', encoding='utf-8') as file:
        reader = csv.reader(file)
        header, first_row = next(reader, []), next(reader, [])
    return _parse_station(first_row[header.index('station')])


def _netcdf_point(path: Path) -> tuple[float, float]:
    """Return the requested (lat, lon) in station_description of a point netCDF."""
    with xr.open_dataset(path) as ds:
        value = ds['station_description'].values.flat[0]
    return _parse_station(value.decode() if isinstance(value, bytes) else str(value))


def _parse_station(station: str) -> tuple[float, float]:
    """Return (lat, lon) from 'GridPointRequestedAt[23.550S_133.400E]', south and west negative."""
    found = _STATION_PATTERN.fullmatch(station)
    if found is None:
        raise ValueError(f'No requested location in <{station}>.')
    lat, lat_hemisphere, lon, lon_hemisphere = found.groups()
    return float(lat) * (-1 if lat_hemisphere == 'S' else 1), float(lon) * (-1 if lon_hemisphere == 'W' else 1)


def _point_problem(holds: tuple[float, float], requested: tuple[float, float]) -> str | None:
    """Return the mismatch of a cached point's requested location, or None within _POINT_TOLERANCE."""
    # longitudes are compared on -180 to 180, since AUS-11 reaches 207.39 E
    wrap = [(lon + 180) % 360 - 180 for lon in (holds[1], requested[1])]
    lon_difference = abs((wrap[0] - wrap[1] + 180) % 360 - 180)
    if abs(holds[0] - requested[0]) <= _POINT_TOLERANCE and lon_difference <= _POINT_TOLERANCE:
        return None
    return f'holds {holds[0]:.3f}, {holds[1]:.3f}; requested {requested[0]:.3f}, {requested[1]:.3f}'


def _grid_problem(ds: xr.Dataset, box: dict[str, float], average4: bool) -> str | None:
    """Return why a cached grid doesn't serve the box, or None. average4 serves the box centre, an area the box."""
    if average4:
        centre = ((box['north'] + box['south']) / 2, (box['east'] + box['west']) / 2)
        try:
            bracket_index(np.sort(ds['lat'].values), centre[0])
            bracket_index(np.sort(ds['lon'].values), centre[1])
        except ValueError:
            return f"its nodes don't surround {centre[0]:.3f}, {centre[1]:.3f}"
        return None
    covers = (
        ds.attrs['geospatial_lat_min'] <= box['south']
        and ds.attrs['geospatial_lat_max'] >= box['north']
        and ds.attrs['geospatial_lon_min'] <= box['west']
        and ds.attrs['geospatial_lon_max'] >= box['east']
    )
    return None if covers else "doesn't cover the box"


# endregion
