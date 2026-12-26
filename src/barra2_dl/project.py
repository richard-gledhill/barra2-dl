"""The engine: a project file or a form becomes sites and settings, and run_site turns each site into output files."""

import hashlib
import json
import logging
import math
import re
import threading
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, cast

import pandas as pd
import xarray as xr

from barra2_dl.convert import convert_wind_components
from barra2_dl.download import (
    CacheMismatchError,
    FileResult,
    ProgressCallback,
    area_data_urlfilenames,
    cache_problems,
    default_workers,
    download_multithread,
    nodes_data_urlfilenames,
    point_data_urlfilenames,
    preset_variables,
    resolve_variable_versions,
)
from barra2_dl.globals import (
    BARRA2_DOWNLOAD_FORMATS,
    BARRA2_FREQS,
    BARRA2_GRID_SPACING,
    BARRA2_INDEX,
    BARRA2_NODE_SELECTIONS,
    BARRA2_OUTPUT_FORMATS,
    BARRA2_PRESET_DEFAULT,
    BARRA2_PRESETS,
    BARRA2_URL,
    DownloadFormat,
    NodeSelection,
    OutputFormat,
    SiteStatus,
)
from barra2_dl.mapping import (
    BoundaryFileError,
    LatLonBBox,
    LatLonPoint,
    Polygon,
    distance_km,
    polygon_from_geojson,
    read_polygon,
)
from barra2_dl.merge import (
    merge_csvs_to_df,
    merge_netcdf_to_dataset,
    read_fixed_fields,
    to_dataset,
    write_csv,
    write_df_csv,
)

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

__all__ = [
    'PlannedFile',
    'Problem',
    'Project',
    'ProjectError',
    'Settings',
    'Site',
    'SiteData',
    'SitePlan',
    'SiteResult',
    'fetch_site',
    'load_project',
    'plan_site',
    'project_from_dict',
    'project_to_dict',
    'run_site',
    'site_from_dict',
    'site_result_to_dict',
    'validate',
]


# region Constants and types
SCHEMA_VERSION = 1

# the level each outcome's message is logged at
_STATUS_LOG_LEVELS = {
    'ok': logging.INFO,
    'cancelled': logging.INFO,
    'partial': logging.WARNING,
    'failed': logging.ERROR,
}

# the settings a site may override; the others belong to the whole project
_SITE_SETTINGS = ('domain', 'freq', 'preset', 'node_selection', 'format', 'download', 'start', 'end')
_PROJECT_SETTINGS = ('cache', 'out', 'workers', 'timeout', 'retries')
_TEXT_SETTINGS = ('domain', 'freq', 'preset', 'node_selection', 'format', 'download')
_POINT_KEYS = ('lat', 'lon')
_BOX_KEYS = ('north', 'south', 'east', 'west')
# a node of the 3 x 3 block nearest_nodes returns is up to this many grid spacings from the point
_NODE_REACH = 1.5
_MAX_NODES = 9
# a boundary whose bounding box covers more grid nodes than this is refused; a 1 GW wind farm needs about 10 to 150
_MAX_BOUNDARY_NODES = 2500
_SITE_NAME = re.compile(r'[A-Za-z0-9._-]+')
# the variable and month in a series filename, e.g. demo_AUS-11_1hr_ua50m_20230201_20230228.nc
_SERIES_FILE = re.compile(r'_(?P<var>[A-Za-z0-9]+)_(?P<year>\d{4})(?P<month>\d{2})\d{2}_\d{8}\.(?:nc|csv)$')
_FIXED_FILE = re.compile(r'_(?P<var>[A-Za-z0-9]+)\.(?:nc|csv)$')


@dataclass(frozen=True)
class Settings:
    """What a run does, for the whole project and as the default for each site.

    Attributes:
        start: First day to download, inclusive.
        end: Last day to download, inclusive.
        domain: BARRA2 domain, a key of BARRA2_DOMAINS.
        freq: BARRA2 frequency available for the domain in BARRA2_FREQS.
        preset: A key of BARRA2_PRESETS.
        node_selection: 'nearest' or 'average4' for a point site; a box site is always 'area' and a site with nodes
            is always 'nodes'.
        format: The output, 'csv' or 'netcdf'.
        download: The download format, 'netcdf4' (default) or 'csv' (a nearest-node point site with csv output).
        cache: Folder for the downloaded files.
        out: Folder for the outputs and run summaries.
        workers: Parallel downloads. None (default) is download.default_workers() on the machine that runs it.
        timeout: Seconds to wait for the server on each request.
        retries: How many times to retry a file after a timeout, connection error, server error or empty response.
    """

    start: date
    end: date
    domain: str = 'AUS-11'
    freq: str = '1hr'
    preset: str = BARRA2_PRESET_DEFAULT
    node_selection: NodeSelection = 'nearest'
    format: OutputFormat = 'csv'
    download: DownloadFormat = 'netcdf4'
    cache: Path = Path('cache')
    out: Path = Path('output')
    workers: int | None = None
    timeout: float = 20
    retries: int = 3


@dataclass(frozen=True)
class Site:
    """A place to get data for: a point or a box, with any settings it overrides.

    Attributes:
        name: Becomes the filename prefix, so only letters, digits, dot, underscore and hyphen.
        point: The site, for a nearest-node or four-node-average download.
        bbox: The box, for an area download. Exactly one of point, bbox and polygon is set.
        overrides: Settings this site changes, keys from the site-overridable settings.
        nodes: Chosen nodes for a point site, as the exact latitude and longitude from mapping.nearest_nodes. A site
            with nodes is a 'nodes' download of those nodes, in this order.
        node_mean: With nodes, also write the inverse-distance weighted mean of the chosen nodes; with a polygon, the
            mean of the nodes it uses, weighted by cell overlap.
        polygon: A boundary read from a GeoJSON or KML file, for an area download of the nodes whose cell it overlaps.
    """

    name: str
    point: LatLonPoint | None = None
    bbox: LatLonBBox | None = None
    overrides: dict[str, Any] = field(default_factory=dict)
    nodes: list[LatLonPoint] | None = None
    node_mean: bool = False
    polygon: Polygon | None = None


@dataclass(frozen=True)
class Project:
    """The settings, the sites, and the file they came from if any."""

    settings: Settings
    sites: list[Site]
    path: Path | None = None


@dataclass(frozen=True)
class Problem:
    """One fault: the site (None for a project-wide setting), the key, and what to change."""

    site: str | None
    key: str
    message: str

    def __str__(self) -> str:
        """Format as 'site <name>, key: message'."""
        where = f'site <{self.site}>' if self.site else 'settings'
        return f'{where}, {self.key}: {self.message}'


@dataclass(frozen=True)
class PlannedFile:
    """A file a run would download: its name, url, whether it is already cached, and why a cached file fails."""

    filename: str
    url: str
    cached: bool
    problem: str | None = None


@dataclass(frozen=True)
class SitePlan:
    """The files a run of one site would download, and which are already in the cache."""

    site: str
    files: list[PlannedFile]


@dataclass(frozen=True)
class SiteResult:
    """The outcome of one site's run; site_result_to_dict is its run summary.

    Attributes:
        site: The site name.
        status: 'ok', 'partial' (output written, some files missing), 'failed' or 'cancelled'.
        outputs: The files written, empty if failed or cancelled.
        summary_path: The run summary file, written for every outcome.
        files: The result of every file.
        missing: The variable-months and fixed fields that could not be downloaded, e.g. 'ua50m 2023-02'.
        error: What went wrong when status is 'failed', else None.
        inputs: The site and its effective settings, as written to the summary.
        started: When the run began, UTC.
        finished: When it ended, UTC.
        variable_versions: The dataset version of each variable.
        nodes: The requested and actual node for each node used, with its distance and altitude.
    """

    site: str
    status: SiteStatus
    outputs: list[Path]
    summary_path: Path
    files: list[FileResult]
    missing: list[str]
    error: str | None
    inputs: dict[str, Any]
    started: datetime
    finished: datetime
    variable_versions: dict[str, str] = field(default_factory=dict)
    nodes: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class SiteData:
    """One site's merged data in memory, from fetch_site; site_result_to_dict describes it as it does a SiteResult.

    Attributes:
        site: The site name.
        status: 'ok', 'partial' (some files missing), 'failed' or 'cancelled'.
        dataset: The merged data, or None if failed or cancelled. merge.dataset_to_frames turns a point site's into
            DataFrames.
        files: The result of every file.
        missing: The variable-months and fixed fields that could not be downloaded, e.g. 'ua50m 2023-02'.
        error: What went wrong when status is 'failed', else None.
        inputs: The site and its effective settings.
        started: When the run began, UTC.
        finished: When it ended, UTC.
        variable_versions: The dataset version of each variable.
        nodes: The requested and actual node for each node used, with its distance and altitude.
    """

    site: str
    status: SiteStatus
    dataset: xr.Dataset | None
    files: list[FileResult]
    missing: list[str]
    error: str | None
    inputs: dict[str, Any]
    started: datetime
    finished: datetime
    variable_versions: dict[str, str] = field(default_factory=dict)
    nodes: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class _Merged:
    """A site's merged data, and what the csv download route needs to write its frame unchanged."""

    dataset: xr.Dataset
    frame: pd.DataFrame | None = None
    orog: float | None = None


# endregion


# region Errors
class ProjectError(ValueError):
    """The project, a site or the settings are invalid; raised before any request, listing every problem.

    Attributes:
        problems (list[Problem]): One per fault, each with its site and key.
    """

    def __init__(self, problems: list[Problem]) -> None:
        """Build the message listing each problem."""
        self.problems = problems
        super().__init__('Invalid project:\n' + '\n'.join(f'  {problem}' for problem in problems))


# endregion


# region Public API
def load_project(path: str | Path) -> Project:
    """Read and validate a TOML project file: a [settings] table and one [[site]] table per site.

    Relative cache and out folders are relative to the file's folder. See project_from_dict for the keys.

    Args:
        path (str | Path): The project file.

    Returns:
        Project: The validated settings and sites.

    Raises:
        ProjectError: If the file isn't valid TOML or any setting or site is invalid; every problem is listed.
        FileNotFoundError: If the file doesn't exist.
    """
    file = Path(path)
    try:
        data = tomllib.loads(file.read_text(encoding='utf-8'))
    except tomllib.TOMLDecodeError as error:
        raise ProjectError([Problem(None, 'file', f'{file.name} is not valid TOML: {error}')]) from None
    return replace(project_from_dict(data, file.parent), path=file)


def project_from_dict(data: Mapping[str, Any], base_dir: str | Path = '.') -> Project:
    """Build a Project from plain data, as a project file or a form gives it, checking everything at once.

    The data has a 'settings' table (keys of Settings; start and end are required, as ISO dates or dates) and a 'site'
    list of tables. A site has a name and either lat and lon or north, south, east and west, and may override domain,
    freq, preset, node_selection, format, download, start and end. A point site may also give nodes, a list of
    [lat, lon] pairs (exact values from mapping.nearest_nodes), and node_mean. A site may give polygon, the path of a
    GeoJSON or KML boundary relative to base_dir or a GeoJSON
    feature, instead of a point or box. Unknown keys are errors.

    Args:
        data (Mapping[str, Any]): The parsed project.
        base_dir (str | Path): Relative cache and out folders are relative to this.

    Returns:
        Project: The validated settings and sites.

    Raises:
        ProjectError: If anything is invalid; every problem is listed with its site and key.
    """
    problems: list[Problem] = []
    for key in sorted(set(data) - {'settings', 'site'}):
        problems.append(Problem(None, key, 'Unknown table. A project has [settings] and [[site]] tables only.'))
    settings_data = data.get('settings', {})
    if not isinstance(settings_data, Mapping):
        problems.append(Problem(None, 'settings', 'Must be a table.'))
        settings_data = {}
    settings = _settings_from_dict(settings_data, Path(base_dir), problems)
    site_data = data.get('site', [])
    if not isinstance(site_data, list) or not site_data:
        problems.append(Problem(None, 'site', 'Add at least one [[site]] table.'))
        site_data = []
    sites = [
        _site_from_dict(item, settings, problems, Path(base_dir)) for item in site_data if isinstance(item, Mapping)
    ]
    if len(sites) != len(site_data):
        problems.append(Problem(None, 'site', 'Every site must be a table.'))
    for name in sorted({site.name for site in sites if [other.name for other in sites].count(site.name) > 1}):
        problems.append(Problem(name, 'name', 'Site names must be unique, because the name is the filename prefix.'))
    # a faulty project-wide setting is reported once, not once for every site that inherits it
    inherited = _value_problems(settings)
    problems += [Problem(None, key, message) for key, message in inherited]
    for site in sites:
        problems += [
            problem
            for problem in validate(settings, site)
            if (problem.key, problem.message) not in inherited or problem.key in site.overrides
        ]
    if problems:
        raise ProjectError(problems)
    return Project(settings, sites)


def project_to_dict(project: Project) -> dict[str, Any]:
    """Return a Project as plain data, the inverse of project_from_dict (json.dumps can write it).

    Dates are ISO strings and folders are strings, as they were given (a relative folder stays relative to the
    base_dir it is read with). A polygon is a GeoJSON feature whose properties hold its source, so the data does not
    depend on a boundary file still existing. workers is left out when it is None, so another machine uses its own
    default. project.path is not part of the data.

    Args:
        project (Project): The settings and sites.

    Returns:
        dict[str, Any]: A 'settings' table and a 'site' list, ready for project_from_dict.

    Examples:
        >>> settings = Settings(date(2023, 1, 1), date(2023, 1, 31))
        >>> data = project_to_dict(Project(settings, [Site('a', LatLonPoint(-23.5, 133.4))]))
        >>> data['settings']['start'], data['site'][0]
        ('2023-01-01', {'name': 'a', 'lat': -23.5, 'lon': 133.4})
    """
    settings = project.settings
    return {
        'settings': {
            **{key: getattr(settings, key) for key in _TEXT_SETTINGS},
            'start': settings.start.isoformat(),
            'end': settings.end.isoformat(),
            'cache': str(settings.cache),
            'out': str(settings.out),
            'timeout': settings.timeout,
            'retries': settings.retries,
            **({} if settings.workers is None else {'workers': settings.workers}),
        },
        'site': [_site_to_dict(site) for site in project.sites],
    }


def site_from_dict(data: Mapping[str, Any], settings: Settings, base_dir: str | Path = '.') -> Site:
    """Build one validated Site from plain data, as a form gives it.

    Args:
        data (Mapping[str, Any]): The site's keys: name, lat and lon, north, south, east and west, or
            polygon (a file path or a Polygon), and any overrides.
        settings (Settings): The project settings the site is checked against.
        base_dir (str | Path): A relative polygon file is relative to this folder.

    Returns:
        Site: The site.

    Raises:
        ProjectError: If the site is invalid; every problem is listed.
    """
    problems: list[Problem] = []
    site = _site_from_dict(data, settings, problems, Path(base_dir))
    problems += validate(settings, site)
    if problems:
        raise ProjectError(problems)
    return site


def validate(settings: Settings, site: Site) -> list[Problem]:
    """Return every problem with a site run under the settings, empty if it is fine to run.

    A form calls this to mark fields; run_site calls it before any request. Each message says what to change.

    Args:
        settings (Settings): The project settings.
        site (Site): The site, with any overrides.

    Returns:
        list[Problem]: One per fault.
    """
    problems: list[Problem] = []

    def add(key: str, message: str) -> None:
        problems.append(Problem(site.name, key, message))

    if not _SITE_NAME.fullmatch(site.name):
        add('name', 'Use letters, digits, dot, underscore and hyphen only: the name becomes the filename prefix.')
    for key in sorted(set(site.overrides) - set(_SITE_SETTINGS)):
        add(key, f'A site cannot override this. Overridable: {", ".join(_SITE_SETTINGS)}.')
    places = [site.point, site.bbox, site.polygon]
    if site.nodes is not None and all(place is None for place in places):
        add('lat/lon', 'A site with nodes also needs lat and lon: the site the distances are measured from.')
    elif sum(place is not None for place in places) != 1:
        add('lat/lon', 'Give one place: lat and lon, a box, or a polygon.')
    if site.bbox is not None and not (site.bbox.north > site.bbox.south and site.bbox.east > site.bbox.west):
        add('north/south/east/west', 'north must be greater than south and east greater than west.')
    effective = _effective(site, settings)
    problems += [Problem(site.name, key, message) for key, message in _setting_problems(effective, site)]
    problems += [Problem(site.name, key, message) for key, message in _node_problems(effective, site)]
    problems += [Problem(site.name, key, message) for key, message in _polygon_problems(effective, site)]
    return problems


def plan_site(site: Site, settings: Settings) -> SitePlan:
    """List the files a run of the site would download and which are already cached, without any request.

    A cached file that doesn't match the request (a moved site that kept its name) is listed with its problem, as
    download would refuse it.

    Args:
        site (Site): The site.
        settings (Settings): The project settings.

    Returns:
        SitePlan: One entry per file, in download order.

    Raises:
        ProjectError: If the site or settings are invalid.
    """
    effective = _checked(site, settings)
    urlfilenames = _urlfilenames(site, effective)
    problems = dict(cache_problems(urlfilenames, effective.cache))
    return SitePlan(
        site.name,
        [
            PlannedFile(
                filename,
                url,
                (effective.cache / filename).is_file() and filename not in problems,
                problems.get(filename),
            )
            for url, filename in urlfilenames
        ],
    )


def fetch_site(
    site: Site,
    settings: Settings,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> SiteData:
    """Download and merge the data for one site and return it in memory, without writing an output or run summary.

    This is run_site without its files: the same downloads, checks and merge. The downloaded files are still kept in
    settings.cache, so a repeat call reuses them. settings.out is not used, and a box or polygon site needs no
    format='netcdf'. A failure of the site is returned, not raised.

    Args:
        site (Site): The site.
        settings (Settings): The project settings.
        progress (ProgressCallback | None): Called as progress(done, total, result) once per file.
        cancel (threading.Event | None): Set it to stop new requests; the status is then cancelled.

    Returns:
        SiteData: The outcome, with the merged Dataset if there is one.

    Raises:
        ProjectError: If the site or settings are invalid, before any request.
    """
    if site.bbox is not None or site.polygon is not None:  # format only chooses the file, and an area can't be csv
        settings = replace(settings, format='netcdf')
        site = replace(site, overrides={key: value for key, value in site.overrides.items() if key != 'format'})
    data, _ = _fetch(site, _run_settings(site, settings), progress, cancel)
    _log_outcome(data.site, data.status, data.error)
    return data


def run_site(
    site: Site,
    settings: Settings,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> SiteResult:
    """Download, merge and write the output for one site, and write its run summary.

    The downloads are netCDF4 unless a nearest-node point site has download='csv', which takes the csv route. Output is
    <name>_<domain>_<freq>_<selection>_<start>_<end>.nc, or csv files with the metadata header, beside
    <name>_run_summary.json. A failure of the site is returned, not raised, so a loop over sites carries on; the
    gaps of a partial run are in missing. A cancelled run writes only the summary.

    Args:
        site (Site): The site.
        settings (Settings): The project settings.
        progress (ProgressCallback | None): Called as progress(done, total, result) once per file.
        cancel (threading.Event | None): Set it to stop new requests; the result is cancelled.

    Returns:
        SiteResult: The outcome; site_result_to_dict is the run summary written to summary_path.

    Raises:
        ProjectError: If the site or settings are invalid, before any request.
    """
    effective = _run_settings(site, settings)
    effective.out.mkdir(parents=True, exist_ok=True)
    data, merged = _fetch(site, effective, progress, cancel)
    status, error, outputs = data.status, data.error, list[Path]()
    if merged is not None:
        try:
            outputs = _write_outputs(site, effective, merged, data.variable_versions)
        except (ValueError, OSError, KeyError) as problem:
            status, error = 'failed', f'{type(problem).__name__}: {problem}'
    result = SiteResult(
        site=data.site,
        status=status,
        outputs=outputs,
        summary_path=effective.out / f'{site.name}_run_summary.json',
        files=data.files,
        missing=data.missing,
        error=error,
        inputs=data.inputs,
        started=data.started,
        finished=datetime.now(UTC),
        variable_versions=data.variable_versions,
        nodes=data.nodes,
    )
    result.summary_path.write_text(json.dumps(site_result_to_dict(result), indent=2, default=str), encoding='utf-8')
    _log_outcome(result.site, result.status, result.error)
    return result


def site_result_to_dict(result: SiteResult | SiteData) -> dict[str, Any]:
    """Return the result as the run summary: plain data that json.dumps writes, the same for any interface.

    Args:
        result (SiteResult | SiteData): From run_site, or from fetch_site, whose outputs are empty and whose dataset is
            left out.

    Returns:
        dict[str, Any]: schema_version, site, status, error, inputs, package_version, started and finished (UTC),
        variable_versions, files, missing, outputs and nodes.
    """
    return {
        'schema_version': SCHEMA_VERSION,
        'site': result.site,
        'status': result.status,
        'error': result.error,
        'inputs': result.inputs,
        'package_version': version('barra2-dl'),
        'started': result.started.isoformat(),
        'finished': result.finished.isoformat(),
        'variable_versions': result.variable_versions,
        'files': [
            {
                'name': file.filename,
                'status': file.status,
                'status_code': file.status_code,
                'attempts': file.attempts,
                'error': file.error,
            }
            for file in result.files
        ],
        'missing': result.missing,
        'outputs': [str(path) for path in result.outputs] if isinstance(result, SiteResult) else [],
        'nodes': result.nodes,
    }


# endregion


# region Helpers
def _run_settings(site: Site, settings: Settings) -> Settings:
    """Return the site's checked settings with the number of workers fixed, so the summary records the number used."""
    effective = _checked(site, settings)
    return effective if effective.workers is not None else replace(effective, workers=default_workers())


def _log_outcome(site: str, status: SiteStatus, error: str | None) -> None:
    """Log a site's final status at the level it calls for."""
    logger.log(_STATUS_LOG_LEVELS[status], f'<{site}> {status}' + (f': {error}' if error else ''))


def _fetch(
    site: Site, settings: Settings, progress: ProgressCallback | None, cancel: threading.Event | None
) -> tuple[SiteData, _Merged | None]:
    """Download and merge one site's files. The settings are the site's, checked; the _Merged is None without data."""
    data = SiteData(
        site=site.name,
        status='failed',
        dataset=None,
        files=[],
        missing=[],
        error=None,
        inputs=_inputs(site, settings),
        started=datetime.now(UTC),
        finished=datetime.now(UTC),
    )

    def finish(**changes: Any) -> SiteData:
        return replace(data, finished=datetime.now(UTC), **changes)

    settings.cache.mkdir(parents=True, exist_ok=True)
    urlfilenames = _urlfilenames(site, settings)
    try:
        files = download_multithread(
            urlfilenames,
            settings.cache,
            workers=settings.workers,
            progress=progress,
            cancel=cancel,
            timeout=settings.timeout,
            retries=settings.retries,
        )
    except CacheMismatchError as error:
        refused = [FileResult(name, 'failed', error=reason) for name, reason in error.problems]
        return finish(error=str(error), files=refused, missing=[_label(result.filename) for result in refused]), None
    missing = [_label(result.filename) for result in files if result.status == 'failed']
    data = replace(data, files=files, missing=missing)
    if any(result.status == 'cancelled' for result in files):
        return finish(status='cancelled'), None
    if not any(result.status in ('downloaded', 'skipped') and _SERIES_FILE.search(result.filename) for result in files):
        return finish(error='No data files could be downloaded; see the file results.'), None
    try:
        variables = preset_variables(settings.preset, settings.domain, settings.freq)
        versions = resolve_variable_versions(variables, settings.domain, settings.freq, timeout=settings.timeout)
        data = replace(data, variable_versions=versions)
        merged = _merge(site, settings, urlfilenames, versions)
        data = replace(data, nodes=_nodes(merged.dataset, _selection(site, settings)))
    except (ValueError, OSError, KeyError) as error:
        return finish(error=f'{type(error).__name__}: {error}'), None
    if site.polygon is not None:
        attrs = merged.dataset.attrs
        extra = {'sub_cell': bool(attrs['boundary_sub_cell']), 'covered': attrs['boundary_covered']}
        data = replace(data, inputs=data.inputs | extra)
    if site.point is not None:
        reach = _NODE_REACH if site.nodes is not None else 1.0
        spacing = BARRA2_GRID_SPACING[settings.domain]
        problem = _location_problem(merged.dataset, site.point, spacing, reach)
        if problem:
            return finish(error=problem), None
    return finish(status='partial' if missing else 'ok', dataset=merged.dataset), merged


def _settings_from_dict(data: Mapping[str, Any], base_dir: Path, problems: list[Problem]) -> Settings:
    """Build Settings from a [settings] table, adding to problems; a bad value falls back to the default."""
    known = (*_SITE_SETTINGS, *_PROJECT_SETTINGS)
    for key in sorted(set(data) - set(known)):
        problems.append(Problem(None, key, f'Unknown setting. Known: {", ".join(known)}.'))
    values: dict[str, Any] = {}
    for key in _TEXT_SETTINGS:
        if key in data:
            _put_text(values, key, data[key], None, problems)
    for key in ('start', 'end'):
        if key not in data:
            problems.append(Problem(None, key, 'Required: a date such as "2023-01-31".'))
            values[key] = date(1970, 1, 1)
        else:
            values[key] = _put_date(data[key], None, key, problems) or date(1970, 1, 1)
    values |= _project_values(data, base_dir, problems)
    return Settings(**values)


def _project_values(data: Mapping[str, Any], base_dir: Path, problems: list[Problem]) -> dict[str, Any]:
    """Return the project-wide settings from a [settings] table, adding to problems."""
    values: dict[str, Any] = {'cache': base_dir / Settings.cache, 'out': base_dir / Settings.out}
    for key in ('cache', 'out'):
        if key in data:
            if isinstance(data[key], str):
                values[key] = base_dir / data[key]
            else:
                problems.append(Problem(None, key, 'Must be a folder path in quotes.'))
    for key, kind, message in (
        ('workers', int, 'Must be a whole number.'),
        ('timeout', int | float, 'Must be a number of seconds.'),
        ('retries', int, 'Must be a whole number.'),
    ):
        if key in data:
            if isinstance(data[key], kind) and not isinstance(data[key], bool):
                values[key] = data[key]
            else:
                problems.append(Problem(None, key, message))
    return values


def _site_from_dict(
    data: Mapping[str, Any], settings: Settings, problems: list[Problem], base_dir: Path = Path()
) -> Site:
    """Build a Site from a [[site]] table, adding to problems; settings is only for the defaults of a bad override."""
    name = data.get('name')
    if not isinstance(name, str):
        problems.append(Problem(None, 'name', 'Every site needs a name, in quotes.'))
        name = '(unnamed)'
    known = ('name', *_POINT_KEYS, *_BOX_KEYS, 'nodes', 'node_mean', 'polygon', *_SITE_SETTINGS)
    for key in sorted(set(data) - set(known)):
        problems.append(Problem(name, key, f'Unknown key. Known: {", ".join(known)}.'))
    point = _geometry(data, _POINT_KEYS, name, problems)
    box = _geometry(data, _BOX_KEYS, name, problems)
    overrides: dict[str, Any] = {}
    for key in _TEXT_SETTINGS:
        if key in data:
            _put_text(overrides, key, data[key], name, problems)
    for key in ('start', 'end'):
        if key in data and (parsed := _put_date(data[key], name, key, problems)):
            overrides[key] = parsed
    node_mean = data.get('node_mean', False)
    if not isinstance(node_mean, bool):
        problems.append(Problem(name, 'node_mean', 'Must be true or false.'))
        node_mean = False
    return Site(
        name,
        LatLonPoint(*point) if point else None,
        LatLonBBox(*box) if box else None,
        overrides,
        _nodes_from_data(data['nodes'], name, problems) if 'nodes' in data else None,
        node_mean,
        _polygon_from_data(data['polygon'], base_dir, name, problems) if 'polygon' in data else None,
    )


def _nodes_from_data(value: object, name: str, problems: list[Problem]) -> list[LatLonPoint] | None:
    """Return the nodes of a site from a list of [lat, lon] pairs, or None with a problem added if it isn't one."""
    message = 'Give each node as [lat, lon] in degrees, copied from nearest_nodes.'
    if not isinstance(value, list) or not all(isinstance(pair, list) and len(pair) == 2 for pair in value):
        problems.append(Problem(name, 'nodes', message))
        return None
    nodes: list[LatLonPoint] = []
    for pair in value:
        if not all(isinstance(number, int | float) and not isinstance(number, bool) for number in pair):
            problems.append(Problem(name, 'nodes', message))
            return None
        try:
            nodes.append(LatLonPoint(*pair))
        except ValueError as error:
            problems.append(Problem(name, 'nodes', f'{error}. {message}'))
            return None
    return nodes


def _geometry(
    data: Mapping[str, Any], keys: tuple[str, ...], name: str, problems: list[Problem]
) -> tuple[float, ...] | None:
    """Return the numbers of a point or box, or None if absent or invalid (problems then says why)."""
    present = [key for key in keys if key in data]
    if not present:
        return None
    missing = [key for key in keys if key not in data]
    if missing:
        problems.append(Problem(name, '/'.join(keys), f'Also give {", ".join(missing)}.'))
        return None
    values = [data[key] for key in keys]
    if not all(isinstance(value, int | float) and not isinstance(value, bool) for value in values):
        problems.append(Problem(name, '/'.join(keys), 'Must be numbers in degrees.'))
        return None
    try:
        if keys == _POINT_KEYS:
            LatLonPoint(*values)
        else:
            LatLonBBox(*values)
    except ValueError as error:
        problems.append(Problem(name, '/'.join(keys), str(error)))
        return None
    return tuple(float(value) for value in values)


def _put_text(values: dict[str, Any], key: str, value: object, site: str | None, problems: list[Problem]) -> None:
    """Store a text setting in values, or add a problem if it isn't text."""
    if isinstance(value, str):
        values[key] = value
    else:
        problems.append(Problem(site, key, 'Must be text in quotes.'))


def _put_date(value: object, site: str | None, key: str, problems: list[Problem]) -> date | None:
    """Return a date from a TOML date or an ISO string, or add a problem and return None."""
    try:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return date.fromisoformat(value)
    except ValueError:
        pass
    problems.append(Problem(site, key, 'Must be a date such as "2023-01-31".'))
    return None


def _setting_problems(settings: Settings, site: Site) -> list[tuple[str, str]]:
    """Return the (key, message) of each problem with the settings as the site would run them."""
    return _value_problems(settings) + _combination_problems(settings, site)


def _value_problems(settings: Settings) -> list[tuple[str, str]]:
    """Return the (key, message) of each setting that is not one of the allowed values."""
    problems: list[tuple[str, str]] = []
    if settings.freq not in BARRA2_FREQS.get(settings.domain, {}):
        key = 'freq' if settings.domain in BARRA2_FREQS else 'domain'
        supported = ', '.join(f'{domain} {freq}' for domain, freqs in BARRA2_FREQS.items() for freq in freqs)
        problems.append((key, f'{settings.domain} {settings.freq} is not supported. Supported: {supported}.'))
    elif settings.preset not in BARRA2_PRESETS:
        problems.append(('preset', f'Unknown preset. Presets: {", ".join(BARRA2_PRESETS)}.'))
    else:
        try:
            preset_variables(settings.preset, settings.domain, settings.freq)
        except ValueError as error:
            problems.append(('preset', str(error)))
    if settings.node_selection not in BARRA2_NODE_SELECTIONS or settings.node_selection in ('area', 'nodes'):
        problems.append(
            (
                'node_selection',
                'Use nearest or average4; a box site is an area and a site with nodes is a nodes download, '
                'automatically.',
            )
        )
    if settings.format not in BARRA2_OUTPUT_FORMATS:
        problems.append(('format', f'Use one of: {", ".join(BARRA2_OUTPUT_FORMATS)}.'))
    if settings.download not in BARRA2_DOWNLOAD_FORMATS:
        problems.append(('download', f'Use one of: {", ".join(BARRA2_DOWNLOAD_FORMATS)}.'))
    if settings.start > settings.end:
        problems.append(('start', 'start must not be after end.'))
    return problems + _request_problems(settings)


def _request_problems(settings: Settings) -> list[tuple[str, str]]:
    """Return the (key, message) of each faulty setting for how files are requested."""
    problems: list[tuple[str, str]] = []
    if settings.workers is not None and settings.workers < 1:
        problems.append(('workers', 'Use a whole number, at least 1.'))
    if not 0 < settings.timeout < math.inf:
        problems.append(('timeout', 'Use a number of seconds above 0.'))
    if settings.retries < 0:
        problems.append(('retries', 'Use a whole number, 0 or more.'))
    return problems


def _combination_problems(settings: Settings, site: Site) -> list[tuple[str, str]]:
    """Return the (key, message) of each combination of site and settings that cannot run."""
    problems: list[tuple[str, str]] = []
    selection = _selection(site, settings)
    if site.bbox is not None and site.overrides.get('node_selection', 'area') != 'area':
        problems.append(('node_selection', 'A box site is an area download; remove node_selection or use a point.'))
    if selection == 'area' and settings.format == 'csv' and site.polygon is None:
        problems.append(('format', 'An area is a grid and cannot be written as csv; set format = "netcdf".'))
    if settings.download == 'csv' and (site.bbox is not None or selection != 'nearest' or settings.format != 'csv'):
        problems.append(
            ('download', 'The csv download is for a nearest-node point site with csv output; use netcdf4 otherwise.')
        )
    return problems


def _node_problems(settings: Settings, site: Site) -> list[tuple[str, str]]:
    """Return the (key, message) of each problem with the chosen nodes of a site, and with node_mean without nodes."""
    problems: list[tuple[str, str]] = []
    if site.nodes is None:
        if site.node_mean and site.polygon is None:
            problems.append(('node_mean', 'node_mean applies to a site with nodes or a polygon.'))
        return problems
    if site.polygon is not None:
        problems.append(('polygon', 'Nodes belong to a point site; remove nodes, or remove polygon.'))
    if site.overrides.get('node_selection') in ('nearest', 'average4'):
        problems.append(('node_selection', 'A site with nodes is a nodes download; remove node_selection.'))
    if site.bbox is not None:
        problems.append(('nodes', 'Nodes belong to a point site; remove nodes, or use lat and lon.'))
    if not 1 <= len(site.nodes) <= _MAX_NODES:
        problems.append(
            (
                'nodes',
                f'Give 1 to {_MAX_NODES} nodes: the 3 x 3 block around the site is the most nearest_nodes returns.',
            )
        )
    first_seen: dict[tuple[float, float], int] = {}
    reach = _NODE_REACH * BARRA2_GRID_SPACING.get(settings.domain, 0.0)
    for number, node in enumerate(site.nodes, start=1):
        key = (float(node.lat), float(node.lon))
        if key in first_seen:
            problems.append(('nodes', f'Node {number} repeats node {first_seen[key]}.'))
        first_seen.setdefault(key, number)
        if (
            site.point is not None
            and reach
            and (
                abs(key[0] - float(site.point.lat)) > reach + 1e-9 or abs(key[1] - float(site.point.lon)) > reach + 1e-9
            )
        ):
            problems.append(
                (
                    'nodes',
                    f'Node {number} is too far from the site (more than {_NODE_REACH} grid spacings). '
                    'Choose from nearest_nodes.',
                )
            )
    return problems


def _polygon_problems(settings: Settings, site: Site) -> list[tuple[str, str]]:
    """Return the (key, message) of each problem with the boundary of a site beyond what reading it checked."""
    if site.polygon is None:
        return []
    problems: list[tuple[str, str]] = []
    if site.overrides.get('node_selection') in ('nearest', 'average4'):
        problems.append(('node_selection', 'A polygon site is an area download; remove node_selection.'))
    if settings.format == 'csv':
        problems.append(('format', 'A boundary is a grid and cannot be written as csv; set format = "netcdf".'))
    spacing = BARRA2_GRID_SPACING.get(settings.domain)
    if spacing:
        box = site.polygon.bbox()
        count = max(1, math.ceil((box.north - box.south) / spacing)) * max(
            1, math.ceil((box.east - box.west) / spacing)
        )
        if count > _MAX_BOUNDARY_NODES:
            problems.append(
                (
                    'polygon',
                    f'This boundary covers about {count:,} grid nodes; the limit is {_MAX_BOUNDARY_NODES:,}. '
                    'Use a smaller boundary.',
                )
            )
    return problems


def _selection(site: Site, settings: Settings) -> str:
    """Return the node selection a site runs: area for a box or polygon, nodes for chosen nodes, else the setting."""
    if site.bbox is not None or site.polygon is not None:
        return 'area'
    return 'nodes' if site.nodes is not None else settings.node_selection


def _effective(site: Site, settings: Settings) -> Settings:
    """Return the settings with the site's overrides applied."""
    return replace(settings, **{key: value for key, value in site.overrides.items() if key in _SITE_SETTINGS})


def _checked(site: Site, settings: Settings) -> Settings:
    """Return the site's effective settings, or raise ProjectError listing every problem."""
    problems = validate(settings, site)
    if problems:
        raise ProjectError(problems)
    return _effective(site, settings)


def _urlfilenames(site: Site, settings: Settings) -> list[tuple[str, str]]:
    """Return the (url, filename) pairs for the site: netCDF4 unless the csv download is chosen."""
    variables = preset_variables(settings.preset, settings.domain, settings.freq)
    period = (settings.start.isoformat(), settings.end.isoformat())
    if site.polygon is not None:
        return area_data_urlfilenames(
            _widened(site.polygon.bbox(), BARRA2_GRID_SPACING[settings.domain]),
            variables,
            *period,
            site.name,
            domain=settings.domain,
            freq=settings.freq,
        )
    if site.nodes is not None:
        return nodes_data_urlfilenames(
            site.nodes, variables, *period, site.name, domain=settings.domain, freq=settings.freq
        )
    if site.bbox is not None:
        return area_data_urlfilenames(
            site.bbox, variables, *period, site.name, domain=settings.domain, freq=settings.freq
        )
    point = cast(LatLonPoint, site.point)  # validate has checked that exactly one of point and bbox is set
    return point_data_urlfilenames(
        BARRA2_URL,
        variables,
        point.lat,
        point.lon,
        *period,
        site.name,
        'csv_file' if settings.download == 'csv' else 'netcdf4',
        domain=settings.domain,
        freq=settings.freq,
        node_selection=settings.node_selection,
    )


def _widened(box: LatLonBBox, spacing: float) -> LatLonBBox:
    """Return the box widened by 1% of the grid spacing on every side, so no edge sits on a cell edge."""
    margin = spacing / 100
    return LatLonBBox(
        north=min(90.0, round(float(box.north) + margin, 6)),
        south=max(-90.0, round(float(box.south) - margin, 6)),
        east=min(180.0, round(float(box.east) + margin, 6)),
        west=max(-180.0, round(float(box.west) - margin, 6)),
    )


def _site_to_dict(site: Site) -> dict[str, Any]:
    """Return a Site as the keys of a [[site]] table; keys at their default are left out."""
    data: dict[str, Any] = {'name': site.name}
    if site.point is not None:
        data |= {'lat': float(site.point.lat), 'lon': float(site.point.lon)}
    if site.bbox is not None:
        data |= {key: float(getattr(site.bbox, key)) for key in _BOX_KEYS}
    data |= {key: value.isoformat() if isinstance(value, date) else value for key, value in site.overrides.items()}
    if site.nodes is not None:
        data['nodes'] = [[float(node.lat), float(node.lon)] for node in site.nodes]
    if site.node_mean:
        data['node_mean'] = True
    if site.polygon is not None:
        data['polygon'] = _polygon_feature(site.polygon)
    return data


def _polygon_feature(polygon: Polygon) -> dict[str, Any]:
    """Return a Polygon as a GeoJSON feature (longitude then latitude, closed rings) that records its source."""
    rings = [[[lon, lat] for lat, lon in ring] for ring in (polygon.exterior, *polygon.holes)]
    return {
        'type': 'Feature',
        'properties': {'source': polygon.source},
        'geometry': {'type': 'Polygon', 'coordinates': [[*ring, ring[0]] for ring in rings]},
    }


def _polygon_from_data(value: object, base_dir: Path, name: str, problems: list[Problem]) -> Polygon | None:
    """Return the boundary of a site from a Polygon or the path of a file, or None with a problem added."""
    if isinstance(value, Polygon):
        return value
    if isinstance(value, Mapping):
        properties = value.get('properties')
        source = properties.get('source', '') if isinstance(properties, Mapping) else ''
        try:
            return polygon_from_geojson(json.dumps(value), str(source))
        except (TypeError, BoundaryFileError) as error:
            problems.append(Problem(name, 'polygon', f'Cannot read the GeoJSON polygon: {error}'))
            return None
    if not isinstance(value, str):
        problems.append(Problem(name, 'polygon', 'Give the path of a GeoJSON or KML file, in quotes.'))
        return None
    try:
        return read_polygon(base_dir / value)
    except (OSError, BoundaryFileError) as error:
        problems.append(Problem(name, 'polygon', f'Cannot read {value}: {error}'))
        return None


def _label(filename: str) -> str:
    """Name a file for the missing list: 'ua50m 2023-02' for a series file, 'orog' for a fixed field."""
    series = _SERIES_FILE.search(filename)
    if series:
        return f'{series["var"]} {series["year"]}-{series["month"]}'
    fixed = _FIXED_FILE.search(filename)
    return fixed['var'] if fixed else filename


def _polygon_summary(polygon: Polygon) -> dict[str, Any]:
    """Describe a boundary for the summary: where it came from, its size, and a hash that shows when it changed."""
    box = polygon.bbox()
    return {
        'source': polygon.source,
        'vertices': len(polygon.exterior) + sum(len(hole) for hole in polygon.holes),
        'holes': len(polygon.holes),
        'bbox': {
            'north': float(box.north),
            'south': float(box.south),
            'east': float(box.east),
            'west': float(box.west),
        },
        'area_km2': polygon.area_km2(),
        'sha256': hashlib.sha256(repr((polygon.exterior, polygon.holes)).encode()).hexdigest(),
    }


def _inputs(site: Site, settings: Settings) -> dict[str, Any]:
    """Describe the site and its effective settings for the summary, as plain data."""
    place: dict[str, Any] = {}
    if site.point is not None:
        place = {'lat': float(site.point.lat), 'lon': float(site.point.lon)}
    if site.bbox is not None:
        box = site.bbox
        place = {'north': float(box.north), 'south': float(box.south), 'east': float(box.east), 'west': float(box.west)}
    if site.polygon is not None:
        place = {'polygon': _polygon_summary(site.polygon)}
    return {
        'name': site.name,
        **place,
        'selection': _selection(site, settings),
        **(
            {'nodes': [[float(node.lat), float(node.lon)] for node in site.nodes], 'node_mean': site.node_mean}
            if site.nodes is not None
            else {'node_mean': site.node_mean}
            if site.polygon is not None
            else {}
        ),
        'domain': settings.domain,
        'freq': settings.freq,
        'preset': settings.preset,
        'format': settings.format,
        'download': settings.download,
        'start': settings.start.isoformat(),
        'end': settings.end.isoformat(),
        'cache': str(settings.cache),
        'out': str(settings.out),
        'workers': settings.workers,
        'timeout': settings.timeout,
        'retries': settings.retries,
    }


def _merge(site: Site, settings: Settings, urlfilenames: list[tuple[str, str]], versions: dict[str, str]) -> _Merged:
    """Merge the site's cached files into one Dataset."""
    pattern = f'{site.name}_{settings.domain}_{settings.freq}_*'
    cache = str(settings.cache)
    selection = _selection(site, settings)
    requested = cast(LatLonPoint, site.point)  # box sites are never the csv download; their requested point is unused
    if settings.download == 'csv':
        orog = read_fixed_fields(cache, f'{site.name}_{settings.domain}_fx_orog.csv').get('orog[unit="m"]')
        frame = convert_wind_components(merge_csvs_to_df(cache, f'{pattern}.csv', BARRA2_INDEX))
        ds = to_dataset(
            frame, domain=settings.domain, freq=settings.freq, requested=requested, orog=orog, versions=versions
        )
        return _Merged(ds, frame, orog)
    fixed = next((name for _, name in urlfilenames if '_fx_' in name and '_orog.' in name), None)
    orog = None
    if selection == 'nearest' and fixed:
        orog = read_fixed_fields(cache, fixed).get('orog[unit="m"]')
    ds = merge_netcdf_to_dataset(
        cache,
        f'{pattern}.nc',
        domain=settings.domain,
        freq=settings.freq,
        requested=requested,
        orog=orog,
        node_selection=selection,
        versions=versions,
        fixed_pattern=fixed if selection != 'nearest' else None,
        nodes=site.nodes,
        node_mean=site.node_mean,
        polygon=site.polygon,
    )
    return _Merged(ds)


def _write_outputs(site: Site, settings: Settings, merged: _Merged, versions: dict[str, str]) -> list[Path]:
    """Write the merged data in the chosen format and return the files."""
    dates = f'{settings.start.strftime("%Y%m%d")}_{settings.end.strftime("%Y%m%d")}'
    stem = f'{site.name}_{settings.domain}_{settings.freq}_{_selection(site, settings)}_{dates}'
    if merged.frame is not None and site.point is not None:
        path = write_df_csv(
            merged.frame,
            settings.out / f'{stem}.csv',
            domain=settings.domain,
            freq=settings.freq,
            requested=site.point,
            orog=merged.orog,
            versions=versions,
        )
        return [path]
    if settings.format == 'csv':
        return write_csv(merged.dataset, settings.out, site.name)
    path = settings.out / f'{stem}.nc'
    merged.dataset.to_netcdf(path)
    return [path]


def _location_problem(ds: xr.Dataset, requested: LatLonPoint, spacing: float, reach: float = 1.0) -> str | None:
    """Return why the merged nodes aren't around the requested point (further than reach grid spacings), or None."""
    if 'node_lat' in ds:
        lats, lons = list(map(float, ds['node_lat'].to_numpy())), list(map(float, ds['node_lon'].to_numpy()))
    else:
        lats, lons = [float(ds['lat'])], [float(ds['lon'])]
    limit = 'one grid spacing' if reach == 1 else f'{reach:g} grid spacings'
    for lat, lon in zip(lats, lons, strict=True):
        if abs(lat - float(requested.lat)) > reach * spacing or abs(lon - float(requested.lon)) > reach * spacing:
            return (
                f'The node at {lat:.3f}, {lon:.3f} is more than {limit} ({spacing}) from the requested point '
                f'{float(requested.lat):.3f}, {float(requested.lon):.3f}; the cached data may be for another location.'
            )
    return None


def _nodes(ds: xr.Dataset, selection: str) -> list[dict[str, Any]]:
    """Describe the nodes in a Dataset: requested and actual position, distance and altitude, or an area's extent."""
    if selection == 'area' and 'cell_weight' in ds:
        centroid = (float(ds.attrs['boundary_centroid_lat']), float(ds.attrs['boundary_centroid_lon']))
        orog = ds.get('orog')
        return [
            {
                'lat': float(lat),
                'lon': float(lon),
                'overlap': float(ds['cell_overlap'].sel(lat=lat, lon=lon)),
                'weight': float(ds['cell_weight'].sel(lat=lat, lon=lon)),
                'orog': float(orog.sel(lat=lat, lon=lon)) if orog is not None else None,
                'distance_km': float(distance_km(*centroid, lat, lon)),
            }
            for lat in ds['lat'].to_numpy()
            for lon in ds['lon'].to_numpy()
            if float(ds['cell_weight'].sel(lat=lat, lon=lon)) > 0
        ]
    if selection == 'area':
        orog = ds.get('orog')
        return [
            {
                'count': int(ds.sizes['lat'] * ds.sizes['lon']),
                'orog_min': float(orog.min()) if orog is not None else None,
                'orog_max': float(orog.max()) if orog is not None else None,
            }
        ]
    requested = (float(ds['requested_lat']), float(ds['requested_lon']))
    if 'node' in ds.dims:
        return [
            {
                'requested_lat': requested[0],
                'requested_lon': requested[1],
                'lat': float(ds['node_lat'][k]),
                'lon': float(ds['node_lon'][k]),
                'distance_km': float(ds['node_distance'][k]),
                'weight': float(ds['node_weight'][k]) if 'node_weight' in ds else None,
                'orog': float(ds['node_orog'][k]) if 'node_orog' in ds else None,
                'node': k + 1,
            }
            for k in range(ds.sizes['node'])
        ]
    lat, lon = float(ds['lat']), float(ds['lon'])
    return [
        {
            'requested_lat': requested[0],
            'requested_lon': requested[1],
            'lat': lat,
            'lon': lon,
            'distance_km': float(distance_km(*requested, lat, lon)),
            'orog': float(ds.attrs['orog']) if 'orog' in ds.attrs else None,
        }
    ]


# endregion
