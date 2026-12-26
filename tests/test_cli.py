"""This module contains the barra2_dl.cli test function(s)."""

import json
import logging
import signal
from collections.abc import Iterator
from importlib.metadata import entry_points, version
from pathlib import Path
from typing import Any

import pytest
from fake_ncss import install

import barra2_dl.cli
from barra2_dl.cli import main
from barra2_dl.project import SiteResult, run_site

# region Test helpers
PROJECT = """
[settings]
start = "2023-01-01"
end = "2023-01-31"
preset = "wind"

[[site]]
name = "north"
lat = -23.55
lon = 133.40

[[site]]
name = "south"
lat = -23.55
lon = 133.40
"""


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """Undo the logging set-up of main, which would otherwise outlive the test."""
    root, library = logging.getLogger(), logging.getLogger('barra2_dl')
    handlers, level = root.handlers[:], library.level
    yield
    root.handlers[:] = handlers
    library.setLevel(level)


@pytest.fixture
def project(tmp_path: Path) -> str:
    """A project file with two sites."""
    path = tmp_path / 'project.toml'
    path.write_text(PROJECT, encoding='utf-8')
    return str(path)


def _point(tmp_path: Path, *extra: str) -> list[str]:
    """A point command with its folders under tmp_path."""
    folders = ['--cache', str(tmp_path / 'cache'), '--out', str(tmp_path / 'out')]
    place = ['--lat', '-23.55', '--lon', '133.40', '--start', '2023-01-01', '--end', '2023-01-31']
    return ['point', *place, '--preset', 'wind', *folders, *extra]


# endregion


# region Public API
def test_main_is_the_barra2_dl_command() -> None:
    """Installing the package gives a barra2-dl command that calls main."""
    (command,) = entry_points(group='console_scripts', name='barra2-dl')

    assert command.load() is main


def test_main_version(capsys: pytest.CaptureFixture[str]) -> None:
    """--version prints the installed version."""
    with pytest.raises(SystemExit) as stopped:
        main(['--version'])

    assert stopped.value.code == 0
    assert capsys.readouterr().out == f'barra2-dl {version("barra2-dl")}\n'


def test_main_run_writes_every_site_beside_the_project(
    project: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Run runs each site, prints its status and files on stdout, and shows the progress on stderr."""
    install(monkeypatch)

    code = main(['run', project])

    out, err = capsys.readouterr()
    assert code == 0
    assert 'north: ok' in out
    assert 'south: ok' in out
    assert 'south_run_summary.json' in out
    assert 'downloaded to' in err
    assert 'downloaded to' not in out
    assert len(list((tmp_path / 'output').glob('*.csv'))) == 2


def test_main_run_json_is_the_run_summaries(
    project: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """With --json stdout holds only a list of the run summaries."""
    install(monkeypatch)

    code = main(['run', project, '--json'])

    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data == [
        json.loads((tmp_path / 'output' / f'{name}_run_summary.json').read_text()) for name in ('north', 'south')
    ]


def test_main_quiet_hides_the_progress(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """With --quiet a complete run writes nothing to stderr."""
    install(monkeypatch)

    assert main(_point(tmp_path, '--quiet')) == 0
    assert capsys.readouterr().err == ''


def test_main_point_passes_its_options_to_the_engine(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The options become the site and settings of the run; those left out keep the engine's defaults."""
    install(monkeypatch)

    code = main(
        _point(
            tmp_path,
            '--name',
            'mast',
            '--format',
            'netcdf',
            '--workers',
            '2',
            '--timeout',
            '5',
            '--retries',
            '1',
            '--json',
        )
    )

    (data,) = json.loads(capsys.readouterr().out)
    inputs = data['inputs']
    assert code == 0
    assert (inputs['name'], inputs['format'], inputs['workers'], inputs['preset']) == ('mast', 'netcdf', 2, 'wind')
    assert (inputs['timeout'], inputs['retries']) == (5, 1)
    assert (inputs['domain'], inputs['freq'], inputs['selection']) == ('AUS-11', '1hr', 'nearest')
    assert [Path(path).parent for path in data['outputs']] == [tmp_path / 'out']


@pytest.mark.parametrize(('fail', 'code', 'text'), [('var=ua50m', 3, 'missing: ua50m'), ('thredds', 1, 'No data')])
def test_main_exit_code_of_a_partial_and_a_failed_run(
    fail: str, code: int, text: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Missing files give 3 and a failed site 1, each with its reason."""
    install(monkeypatch, fail)

    assert main(_point(tmp_path)) == code
    assert text in capsys.readouterr().out


def test_main_dry_run_requests_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """--dry-run lists the files as text or JSON, with no request and no folder made."""
    install(monkeypatch, 'thredds')

    assert main(_point(tmp_path, '--dry-run')) == 0
    text = capsys.readouterr().out
    assert main(_point(tmp_path, '--dry-run', '--json')) == 0
    (plan,) = json.loads(capsys.readouterr().out)

    assert f'site: {len(plan["files"])} files, 0 already in the cache' in text
    assert f'{plan["files"][0]["name"]}: to download' in text
    assert plan['site'] == 'site'
    assert plan['files'][0].keys() == {'name', 'url', 'cached', 'problem'}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('dry_run', [[], ['--dry-run']], ids=['run', 'dry-run'])
def test_main_invalid_values_exit_2_with_every_problem(
    dry_run: list[str], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The engine's messages go to stderr and nothing is run."""
    code = main(_point(tmp_path, '--domain', 'AUS-99', '--workers', '0', '--json', *dry_run))

    out, err = capsys.readouterr()
    assert (code, out) == (2, '')
    assert 'AUS-99' in err
    assert 'workers: Use a whole number, at least 1.' in err


def test_main_missing_project_file_exits_2(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """A project file that isn't there is reported, not raised."""
    assert main(['run', str(tmp_path / 'none.toml')]) == 2
    assert 'none.toml' in capsys.readouterr().err


def test_main_ctrl_c_cancels_the_run(
    project: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C cancels the site under way, later sites don't start, the exit code is 130 and the handler is put back."""
    install(monkeypatch)
    before = signal.getsignal(signal.SIGINT)

    def interrupted(*args: Any, **kwargs: Any) -> SiteResult:
        signal.raise_signal(signal.SIGINT)
        return run_site(*args, **kwargs)

    monkeypatch.setattr(barra2_dl.cli, 'run_site', interrupted)

    code = main(['run', project, '--json'])

    out, err = capsys.readouterr()
    assert code == 130
    assert [(site['site'], site['status']) for site in json.loads(out)] == [('north', 'cancelled')]
    assert 'Cancelling' in err
    assert signal.getsignal(signal.SIGINT) is before


# endregion
