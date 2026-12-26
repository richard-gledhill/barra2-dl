"""The barra2-dl command: run a project file or a single point from a terminal or another program."""

import argparse
import json
import logging
import signal
import sys
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib.metadata import version
from types import FrameType
from typing import Any

from barra2_dl.globals import (
    BARRA2_DOWNLOAD_FORMATS,
    BARRA2_FREQS,
    BARRA2_OUTPUT_FORMATS,
    BARRA2_PRESET_DEFAULT,
    BARRA2_PRESETS,
)
from barra2_dl.project import (
    Project,
    ProjectError,
    SitePlan,
    SiteResult,
    load_project,
    plan_site,
    project_from_dict,
    run_site,
    site_result_to_dict,
)

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

__all__ = ['main']


# region Constants and types
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INVALID = 2  # also what argparse uses for a bad command
EXIT_PARTIAL = 3
EXIT_CANCELLED = 130  # the shell convention for Ctrl-C

_POINT_SETTINGS = (
    'start',
    'end',
    'domain',
    'freq',
    'preset',
    'node_selection',
    'format',
    'download',
    'cache',
    'out',
    'workers',
    'timeout',
    'retries',
)
# endregion


# region Public API
def main(argv: Sequence[str] | None = None) -> int:
    """Run the command and return its exit code.

    Results go to stdout and progress to stderr, so --json output can be piped. The exit code is 0 if every site is
    complete, 1 if a site failed, 2 if the command or project is invalid, 3 if a site has missing files and none
    failed, and 130 if the run was cancelled with Ctrl-C.

    Args:
        argv (Sequence[str] | None): The arguments. Default None: those of the process.

    Returns:
        int: The exit code.
    """
    args = _parser().parse_args(argv)
    _log_to_stderr(quiet=args.quiet)
    try:
        project = load_project(args.project) if args.command == 'run' else _point_project(args)
        if args.dry_run:
            _show_plans([plan_site(site, project.settings) for site in project.sites], as_json=args.json)
            return EXIT_OK
    except (ProjectError, OSError) as error:
        print(error, file=sys.stderr)
        return EXIT_INVALID
    return _run(project, as_json=args.json)


# endregion


# region Helpers
def _parser() -> argparse.ArgumentParser:
    """Build the parser. Values are checked by the engine, so a bad one gets the same message as in a project file."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--json', action='store_true', help='write the results to stdout as a JSON list, one per site')
    common.add_argument('--dry-run', action='store_true', help='list the files a run would download, and stop')
    common.add_argument('--quiet', action='store_true', help='show only warnings and errors, not each file')

    parser = argparse.ArgumentParser(prog='barra2-dl', description='Download BARRA2 atmospheric reanalysis data.')
    parser.add_argument('--version', action='version', version=f'barra2-dl {version("barra2-dl")}')
    commands = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')

    run = commands.add_parser('run', parents=[common], help='run every site in a project file')
    run.add_argument('project', help='the project file, e.g. project.toml')

    point = commands.add_parser('point', parents=[common], help='run one point without a project file')
    point.add_argument('--lat', type=float, required=True, help='latitude in degrees, south negative')
    point.add_argument('--lon', type=float, required=True, help='longitude in degrees, west negative')
    point.add_argument('--start', required=True, help='first day, e.g. 2023-01-01')
    point.add_argument('--end', required=True, help='last day, e.g. 2023-01-31')
    point.add_argument('--name', default='site', help='start of the filenames (default: %(default)s)')
    point.add_argument('--domain', help=f'{" or ".join(BARRA2_FREQS)} (default: AUS-11)')
    point.add_argument('--freq', help='1hr, or 20min on AUST-04 (default: 1hr)')
    point.add_argument('--preset', help=f'{", ".join(BARRA2_PRESETS)} (default: {BARRA2_PRESET_DEFAULT})')
    point.add_argument('--node-selection', help='nearest or average4 (default: nearest)')
    point.add_argument('--format', help=f'output format: {" or ".join(BARRA2_OUTPUT_FORMATS)} (default: csv)')
    point.add_argument('--download', help=f'download format: {" or ".join(BARRA2_DOWNLOAD_FORMATS)} (default: netcdf4)')
    point.add_argument('--cache', help='folder for the downloaded files (default: cache)')
    point.add_argument('--out', help='folder for the output and run summary (default: output)')
    point.add_argument('--workers', type=int, help='parallel downloads (default: one fewer than the CPUs)')
    point.add_argument('--timeout', type=float, help='seconds to wait for the server (default: 20)')
    point.add_argument('--retries', type=int, help='retries of a file after a server fault (default: 3)')
    return parser


def _log_to_stderr(*, quiet: bool) -> None:
    """Show the library's messages on stderr."""
    logging.basicConfig(stream=sys.stderr, format='%(message)s', force=True)
    logging.getLogger('barra2_dl').setLevel(logging.WARNING if quiet else logging.INFO)


def _point_project(args: argparse.Namespace) -> Project:
    """Build a one-site project from the options of the point command; an option left out keeps the engine's default."""
    settings = {key: value for key in _POINT_SETTINGS if (value := getattr(args, key)) is not None}
    return project_from_dict({'settings': settings, 'site': [{'name': args.name, 'lat': args.lat, 'lon': args.lon}]})


@contextmanager
def _cancel_on_ctrl_c() -> Iterator[threading.Event]:
    """Give an event that the first Ctrl-C sets, so files under way finish; a second Ctrl-C stops at once."""
    cancel = threading.Event()

    def stop(_signal: int, _frame: FrameType | None) -> None:
        cancel.set()
        signal.signal(signal.SIGINT, previous)
        logger.warning('Cancelling: waiting for the files under way. Press Ctrl-C again to stop at once.')

    previous = signal.signal(signal.SIGINT, stop)
    try:
        yield cancel
    finally:
        signal.signal(signal.SIGINT, previous)


def _run(project: Project, *, as_json: bool) -> int:
    """Run the sites in turn, show the results and return the exit code. Sites after a cancelled one don't start."""
    results: list[SiteResult] = []
    with _cancel_on_ctrl_c() as cancel:
        for site in project.sites:
            if cancel.is_set():
                break
            results.append(run_site(site, project.settings, cancel=cancel))
    if as_json:
        _print_json([site_result_to_dict(result) for result in results])
    else:
        for result in results:
            _show_result(result)
    if cancel.is_set():
        return EXIT_CANCELLED
    statuses = {result.status for result in results}
    if 'failed' in statuses:
        return EXIT_FAILED
    return EXIT_PARTIAL if 'partial' in statuses else EXIT_OK


def _show_result(result: SiteResult) -> None:
    """Print a site's status, what is missing or went wrong, and its files."""
    print(f'{result.site}: {result.status}')
    if result.error:
        print(f'  {result.error}')
    if result.missing:
        print(f'  missing: {", ".join(result.missing)}')
    for path in [*result.outputs, result.summary_path]:
        print(f'  {path}')


def _show_plans(plans: list[SitePlan], *, as_json: bool) -> None:
    """Print the files each site would download; cached files that don't match the request are named."""
    if as_json:
        _print_json([_plan_to_dict(plan) for plan in plans])
        return
    for plan in plans:
        cached = sum(file.cached for file in plan.files)
        print(f'{plan.site}: {len(plan.files)} files, {cached} already in the cache')
        for file in plan.files:
            state = file.problem or ('cached' if file.cached else 'to download')
            print(f'  {file.filename}: {state}')


def _plan_to_dict(plan: SitePlan) -> dict[str, Any]:
    """Return a plan as plain data."""
    return {
        'site': plan.site,
        'files': [
            {'name': file.filename, 'url': file.url, 'cached': file.cached, 'problem': file.problem}
            for file in plan.files
        ],
    }


def _print_json(data: list[dict[str, Any]]) -> None:
    """Print plain data as JSON."""
    print(json.dumps(data, indent=2, default=str))


# endregion
