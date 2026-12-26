"""This module contains the barra2.download test function(s)."""

import io
import logging
import os
import re
import shutil
import threading
from datetime import datetime
from importlib.metadata import version
from multiprocessing.pool import ThreadPool
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests
import xarray as xr
from pandas import Timestamp

import barra2_dl.download
import barra2_dl.globals
from barra2_dl.globals import (
    _BARRA2_URL_FX,
    BARRA2_DOMAINS,
    BARRA2_FIXED_FREQ,
    BARRA2_FREQS,
    BARRA2_PRESET_DEFAULT,
    BARRA2_PRESETS,
    BARRA2_URL,
    BARRA2_VAR_INFO,
    BARRA2_VARS,
    BARRA2_WIND_VARS,
)
from barra2_dl.mapping import LatLonBBox, LatLonPoint

# region Test helpers
# Tests that hit the real THREDDS server are opt-in: set BARRA2_LIVE=1 to run them.
live_network = pytest.mark.skipif(not os.environ.get('BARRA2_LIVE'), reason='live network test; set BARRA2_LIVE=1')

# every (domain, freq) barra2-dl can download
DOMAIN_FREQS = [(domain, freq) for domain, freqs in BARRA2_FREQS.items() for freq in freqs]

# a few 50 m variables, to keep the download tests small
VARS_50M = ['ua50m', 'va50m', 'ta50m']

# every variable named in the wind table, and ta50m, which must exist on every (domain, freq)
LISTED_VARS = sorted({name for entry in BARRA2_WIND_VARS for name in entry[:2]} | {'ta50m'})


class _FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code: int = 200, content: bytes = b'time,ua50m\n1,2.0\n') -> None:
        self.status_code = status_code
        self.content = content

    @property
    def text(self) -> str:
        """The content decoded as text."""
        return self.content.decode()


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Replace time.sleep so retries don't wait; the list collects the delays asked for."""
    delays: list[float] = []
    monkeypatch.setattr(barra2_dl.download.time, 'sleep', delays.append)
    return delays


def _script_get(monkeypatch: pytest.MonkeyPatch, replies: list[_FakeResponse | Exception]) -> list[str]:
    """Replace Session.get with one that gives each reply in turn (raising an exception), then repeats the last."""
    requested: list[str] = []

    def _get(url: str, **_kwargs: object) -> _FakeResponse:
        requested.append(url)
        reply = replies[min(len(requested), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(requests.Session, 'get', staticmethod(_get))
    return requested


@pytest.fixture
def fake_get(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace requests.Session.get with a recorder returning a 200 response; the list collects requested URLs."""
    requested: list[str] = []

    def _get(url: str, **_kwargs: object) -> _FakeResponse:
        requested.append(url)
        return _FakeResponse()

    monkeypatch.setattr(requests.Session, 'get', staticmethod(_get))
    return requested


DATA_DIR = Path(__file__).parent / 'data'
# the location the fixtures in tests/data were requested for
FIXTURE_LAT, FIXTURE_LON = -23.55, 133.40


def _seed_cache(folder: Path, pairs: list[tuple[str, str]]) -> None:
    """Copy the matching tests/data fixture into folder under each pair's filename, where one exists."""
    for _, name in pairs:
        # fixtures cover 3 days; the pairs name whole months, and an area's box is part of its filename
        source = re.sub(r'_\d{8}_\d{8}', '_20230101_20230103', name)
        source = re.sub(r'_area_n[^_]+_s[^_]+_e[^_]+_w[^_]+_', '_average4_', source)
        if (DATA_DIR / source).exists():
            (folder / name).write_bytes((DATA_DIR / source).read_bytes())


def _point_pairs(lat: float, lon: float, fileout_type: str = 'csv_file') -> list[tuple[str, str]]:
    """The nearest-node urlfilenames for tas at the given point, named as the fixtures are."""
    return barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['tas'], lat, lon, '2023-01-01', '2023-01-03', 'fixture', fileout_type
    )


def _average4_pairs(lat: float, lon: float) -> list[tuple[str, str]]:
    """The average4 urlfilenames for tas around the given point, named as the grid fixtures are."""
    return barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['tas'], lat, lon, '2023-01-01', '2023-01-03', 'grid', node_selection='average4'
    )


def _area_pairs(box: LatLonBBox) -> list[tuple[str, str]]:
    """The area urlfilenames for tas in the box, with the grid prefix of the fixtures."""
    return barra2_dl.download.area_data_urlfilenames(box, ['tas'], '2023-01-01', '2023-01-03', 'grid')


def _snapshot(folder: Path) -> dict[str, bytes]:
    """The name and bytes of every file in folder."""
    return {path.name: path.read_bytes() for path in folder.iterdir()}


# endregion


# region Errors
# region CacheMismatchError
def test_cache_mismatch_error_message_lists_files_and_fix() -> None:
    """The message names each file and reason, and says how to fix it; problems holds the pairs."""
    error = barra2_dl.download.CacheMismatchError(
        [('a.csv', 'holds 1, 2; requested 3, 4'), ('b.nc', "can't be read")], 'cache'
    )

    assert error.problems == [('a.csv', 'holds 1, 2; requested 3, 4'), ('b.nc', "can't be read")]
    assert 'a.csv: holds 1, 2; requested 3, 4' in str(error)
    assert "b.nc: can't be read" in str(error)
    assert str(error).endswith(
        'Rename the site (the filename prefix) or delete these files from cache, then run again.'
    )
    assert isinstance(error, ValueError)


# endregion
# endregion


# region Public API
# region point_data_urlfilenames
def test_point_data_urlfilenames_mid_month_start() -> None:
    """A mid-month start date still downloads the file for the start month."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL,
        ['ua50m'],
        -23.5527472,
        133.3961111,
        datetime(2023, 1, 15),
        datetime(2023, 2, 10),
        'demo',
    )
    assert [filename for _, filename in urlfilenames] == [
        'demo_AUS-11_1hr_ua50m_20230101_20230131.csv',
        'demo_AUS-11_1hr_ua50m_20230201_20230228.csv',
        'demo_AUS-11_fx_orog.csv',
    ]


@pytest.mark.parametrize(
    (
        'barra2_url',
        'barra2_vars',
        'latitude',
        'longitude',
        'start_datetime',
        'end_datetime',
        'fileout_prefix',
        'expected',
    ),
    [
        (
            BARRA2_URL,
            VARS_50M,
            LatLonPoint(-23.5527472, 133.3961111).lat,
            LatLonPoint(-23.5527472, 133.3961111).lon,
            datetime.strptime('2023-01-01T00:00:00Z', '%Y-%m-%dT%H:%M:%SZ'),
            datetime.strptime('2023-03-31T23:00:00Z', '%Y-%m-%dT%H:%M:%SZ'),
            'demo',
            [
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ua50m/latest/ua50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202301-202301.nc?var=ua50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-01-01T00:00:00Z&time_end=2023-01-31T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_ua50m_20230101_20230131.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ua50m/latest/ua50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202302-202302.nc?var=ua50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-02-01T00:00:00Z&time_end=2023-02-28T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_ua50m_20230201_20230228.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ua50m/latest/ua50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202303-202303.nc?var=ua50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-03-01T00:00:00Z&time_end=2023-03-31T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_ua50m_20230301_20230331.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/va50m/latest/va50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202301-202301.nc?var=va50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-01-01T00:00:00Z&time_end=2023-01-31T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_va50m_20230101_20230131.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/va50m/latest/va50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202302-202302.nc?var=va50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-02-01T00:00:00Z&time_end=2023-02-28T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_va50m_20230201_20230228.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/va50m/latest/va50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202303-202303.nc?var=va50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-03-01T00:00:00Z&time_end=2023-03-31T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_va50m_20230301_20230331.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ta50m/latest/ta50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202301-202301.nc?var=ta50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-01-01T00:00:00Z&time_end=2023-01-31T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_ta50m_20230101_20230131.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ta50m/latest/ta50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202302-202302.nc?var=ta50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-02-01T00:00:00Z&time_end=2023-02-28T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_ta50m_20230201_20230228.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/1hr/ta50m/latest/ta50m_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1_1hr_202303-202303.nc?var=ta50m&latitude=-23.5527472&longitude=133.3961111&time_start=2023-03-01T00:00:00Z&time_end=2023-03-31T23:00:00Z&timeStride=&vertCoord=&accept=csv_file',
                    'demo_AUS-11_1hr_ta50m_20230301_20230331.csv',
                ),
                (
                    'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUS-11/BOM/ERA5/historical/hres/BARRA-R2/v1/fx/orog/latest/orog_AUS-11_ERA5_historical_hres_BOM_BARRA-R2_v1.nc?var=orog&latitude=-23.5527472&longitude=133.3961111&accept=csv_file',
                    'demo_AUS-11_fx_orog.csv',
                ),
            ],
        ),
    ],
)
def test_point_data_urlfilenames(
    barra2_url: str,
    barra2_vars: list[str],
    latitude: float,
    longitude: float,
    start_datetime: datetime,
    end_datetime: datetime,
    fileout_prefix: str,
    expected: list[tuple[str, str]],
) -> None:
    """Test with parametrization."""
    assert (
        barra2_dl.download.point_data_urlfilenames(
            barra2_url,
            barra2_vars,
            latitude,
            longitude,
            start_datetime,
            end_datetime,
            fileout_prefix,
        )
        == expected
    )


def test_point_data_urlfilenames_unsupported_fileout_type() -> None:
    """Only csv_file and netcdf4 downloads are supported."""
    with pytest.raises(ValueError, match='not supported'):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', fileout_type='netcdf3'
        )


def test_point_data_urlfilenames_leap_february() -> None:
    """February in a leap year runs to the 29th."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -23.5, 133.4, '2024-02-01', '2024-02-29', 'demo'
    )

    assert [name for _, name in urlfilenames] == [
        'demo_AUS-11_1hr_ua50m_20240201_20240229.csv',
        'demo_AUS-11_fx_orog.csv',
    ]
    assert 'time_end=2024-02-29T23:00:00Z' in urlfilenames[0][0]


def test_point_data_urlfilenames_no_variables() -> None:
    """No variables means no downloads."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, [], -23.5, 133.4, '2023-01-01', '2023-03-31', 'demo'
    )

    assert urlfilenames == []


def test_point_data_urlfilenames_aust04_urls() -> None:
    """AUST-04 produces BARRA-C2 URLs."""
    (url, _), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['va50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', domain='AUST-04'
    )

    assert '/AUST-04/' in url
    assert 'BARRA-C2' in url
    assert 'va50m_AUST-04' in url


def test_point_data_urlfilenames_aust04_20min() -> None:
    """AUST-04 20-minute data uses the 20min folder and ends each month at 23:40."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -33.88, 151.18, '2020-01-01', '2020-01-31', 'site', domain='AUST-04', freq='20min'
    )

    assert urlfilenames == [
        (
            'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUST-04/BOM/ERA5/historical/hres/BARRA-C2/v1/20min/ua50m/latest/ua50m_AUST-04_ERA5_historical_hres_BOM_BARRA-C2_v1_20min_202001-202001.nc?var=ua50m&latitude=-33.88&longitude=151.18&time_start=2020-01-01T00:00:00Z&time_end=2020-01-31T23:40:00Z&timeStride=&vertCoord=&accept=csv_file',
            'site_AUST-04_20min_ua50m_20200101_20200131.csv',
        ),
        (
            'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUST-04/BOM/ERA5/historical/hres/BARRA-C2/v1/fx/orog/latest/orog_AUST-04_ERA5_historical_hres_BOM_BARRA-C2_v1.nc?var=orog&latitude=-33.88&longitude=151.18&accept=csv_file',
            'site_AUST-04_fx_orog.csv',
        ),
    ]


@pytest.mark.parametrize(('domain', 'freq'), [('AUS-11', '20min'), ('AUS-22', '1hr'), ('AUST-04', 'day')])
def test_point_data_urlfilenames_unsupported_domain_freq(domain: str, freq: str) -> None:
    """A domain and frequency that barra2-dl does not support is rejected before any URL is built."""
    with pytest.raises(
        ValueError, match=re.escape('is not supported. Supported: AUS-11 1hr, AUST-04 1hr, AUST-04 20min')
    ):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', domain=domain, freq=freq
        )


def test_point_data_urlfilenames_filenames_differ_by_domain_and_freq() -> None:
    """The same variable and period give a different cache file per domain and frequency."""
    names = {
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', domain=domain, freq=freq
        )[0][1]
        for domain, freq in DOMAIN_FREQS
    }

    assert len(names) == len(DOMAIN_FREQS)


def test_point_data_urlfilenames_alias_downloads_server_name() -> None:
    """ua10m/va10m are downloaded as uas/vas."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua10m', 'va10m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo'
    )

    assert [name for _, name in urlfilenames] == [
        'demo_AUS-11_1hr_uas_20230101_20230131.csv',
        'demo_AUS-11_1hr_vas_20230101_20230131.csv',
        'demo_AUS-11_fx_orog.csv',
    ]
    assert all('ua10m' not in url and 'va10m' not in url for url, _ in urlfilenames)


def test_point_data_urlfilenames_alias_and_server_name_download_once() -> None:
    """Asking for uas and its alias ua10m downloads one file per month."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['uas', 'ua10m'], -23.5, 133.4, '2023-01-01', '2023-02-28', 'demo'
    )

    assert [name for _, name in urlfilenames] == [
        'demo_AUS-11_1hr_uas_20230101_20230131.csv',
        'demo_AUS-11_1hr_uas_20230201_20230228.csv',
        'demo_AUS-11_fx_orog.csv',
    ]


@pytest.mark.parametrize(
    'url',
    [BARRA2_URL.replace('{domain}', 'AUS-11').replace('{model}', 'BARRA-R2').replace('{freq}', '1hr'), _BARRA2_URL_FX],
    ids=['pre-filled', 'fixed-field'],
)
def test_point_data_urlfilenames_rejects_a_template_without_freq(url: str) -> None:
    """A template with no {freq} placeholder would ignore domain and freq, so it is refused."""
    with pytest.raises(ValueError, match=r'pass BARRA2_URL with domain= and freq='):
        barra2_dl.download.point_data_urlfilenames(url, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo')


@live_network
@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
@pytest.mark.parametrize('var', LISTED_VARS)
def test_point_data_urlfilenames_variables_are_served(var: str, domain: str, freq: str) -> None:
    """Every listed wind variable and default variable is served on every supported domain and frequency."""
    (url, _), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, [var], -33.88, 151.18, '2020-01-01', '2020-01-31', 'live', domain=domain, freq=freq
    )

    assert requests.get(url, timeout=120).status_code == 200


@live_network
def test_point_data_urlfilenames_20min_has_three_steps_per_hour() -> None:
    """A 20-minute download has a value every 20 minutes through to 23:40 on the last day."""
    (url, _), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -33.88, 151.18, '2020-01-01', '2020-01-31', 'live', domain='AUST-04', freq='20min'
    )

    times = pd.read_csv(io.StringIO(requests.get(url, timeout=120).text))['time']

    assert len(times) == 31 * 24 * 3
    assert times.iloc[-1] == '2020-01-31T23:40:00Z'


def test_point_data_urlfilenames_default_prefix() -> None:
    """Without a prefix the filenames start with the domain."""
    pairs = barra2_dl.download.point_data_urlfilenames(BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31')

    assert [name for _, name in pairs] == ['AUS-11_1hr_ua50m_20230101_20230131.csv', 'AUS-11_fx_orog.csv']


def test_point_data_urlfilenames_unknown_variable() -> None:
    """A variable the server doesn't have is rejected before any URL is built."""
    with pytest.raises(ValueError, match=re.escape('Not available at AUS-11 1hr: ua20m, notavar.')):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, ['ua50m', 'ua20m', 'notavar'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo'
        )


@pytest.mark.parametrize(
    ('variables', 'domain', 'freq', 'message'),
    [
        (
            ['ua120m'],
            'AUS-11',
            '1hr',
            'Not available at AUS-11 1hr: ua120m. Close matches: ua120m -> ua10m, ua250m, ua200m, ua150m, ua100m. '
            "See list_variables('AUS-11', '1hr'). "
            'If BARRA2 added it recently, inventory_changes() compares this list with the server.',
        ),
        (
            ['notavar'],
            'AUS-11',
            '1hr',
            "Not available at AUS-11 1hr: notavar. See list_variables('AUS-11', '1hr'). "
            'If BARRA2 added it recently, inventory_changes() compares this list with the server.',
        ),
        (
            ['ps'],
            'AUST-04',
            '20min',
            "Not available at AUST-04 20min: ps. Available at 1hr: ps. See list_variables('AUST-04', '20min'). "
            'If BARRA2 added it recently, inventory_changes() compares this list with the server.',
        ),
    ],
)
def test_point_data_urlfilenames_unknown_variable_suggests_names(
    variables: list[str], domain: str, freq: str, message: str
) -> None:
    """The error suggests close names, leaves out what only needs 1hr, and points to list_variables."""
    with pytest.raises(ValueError) as caught:
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, variables, -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', domain=domain, freq=freq
        )

    assert str(caught.value) == message


def test_point_data_urlfilenames_unknown_variables_each_get_matches() -> None:
    """Each unknown name gets its own close matches."""
    with pytest.raises(ValueError, match=r'Close matches: ua120m -> [^;]*ua100m[^;]*; va120m -> [^;]*va100m'):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, ['ua120m', 'va120m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo'
        )


def test_point_data_urlfilenames_variable_missing_at_20min_points_to_1hr() -> None:
    """The variables ps and hurs aren't published at 20min; the error names them and says they exist at 1hr."""
    with pytest.raises(
        ValueError, match=re.escape('Not available at AUST-04 20min: ps, hurs. Available at 1hr: ps, hurs.')
    ):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL,
            ['ua50m', 'ps', 'hurs'],
            -33.88,
            151.18,
            '2020-01-01',
            '2020-01-31',
            'demo',
            domain='AUST-04',
            freq='20min',
        )


def test_point_data_urlfilenames_orog_once_per_node() -> None:
    """Every point download includes exactly one orog request, after the monthly files."""
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, BARRA2_PRESETS[BARRA2_PRESET_DEFAULT], -23.5, 133.4, '2023-01-01', '2023-03-31', 'demo'
    )
    names = [name for _, name in urlfilenames]

    assert names.count('demo_AUS-11_fx_orog.csv') == 1
    assert names[-1] == 'demo_AUS-11_fx_orog.csv'
    assert len(names) == len(BARRA2_PRESETS[BARRA2_PRESET_DEFAULT]) * 3 + 1


def test_point_data_urlfilenames_sftlf_only_on_request() -> None:
    """The land fraction sftlf is downloaded once, with the site preset, and never without it."""
    without = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo'
    )
    with_site = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m', *BARRA2_PRESETS['site']], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo'
    )

    assert not any('sftlf' in name for _, name in without)
    assert [name for _, name in with_site][-2:] == ['demo_AUS-11_fx_orog.csv', 'demo_AUS-11_fx_sftlf.csv']


def test_point_data_urlfilenames_fixed_field_url_has_no_time_range() -> None:
    """Fixed fields use the fx file, with no month and no time range."""
    (url, name), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['sftlf'], -33.88, 151.18, '2023-01-01', '2023-03-31', 'site', domain='AUST-04'
    )

    assert name == 'site_AUST-04_fx_orog.csv'
    assert url == (
        'https://thredds.nci.org.au/thredds/ncss/grid/ob53/output/reanalysis/AUST-04/BOM/ERA5/historical/hres/'
        'BARRA-C2/v1/fx/orog/latest/orog_AUST-04_ERA5_historical_hres_BOM_BARRA-C2_v1.nc'
        '?var=orog&latitude=-33.88&longitude=151.18&accept=csv_file'
    )


@live_network
@pytest.mark.parametrize('domain', BARRA2_DOMAINS)
def test_point_data_urlfilenames_orog_is_served(domain: str) -> None:
    """The fx point request returns one orog value as CSV."""
    url, _ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -33.88, 151.18, '2020-01-01', '2020-01-31', 'live', domain=domain
    )[-1]

    df = pd.read_csv(io.StringIO(requests.get(url, timeout=120).text))

    assert len(df) == 1
    assert 'orog[unit="m"]' in df.columns


def test_point_data_urlfilenames_netcdf4_names_and_urls() -> None:
    """netCDF4 downloads ask for accept=netcdf4 and are cached as .nc, including the orog fixed field."""
    pairs = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', fileout_type='netcdf4'
    )

    assert [name for _, name in pairs] == ['demo_AUS-11_1hr_ua50m_20230101_20230131.nc', 'demo_AUS-11_fx_orog.nc']
    assert all(url.endswith('accept=netcdf4') for url, _ in pairs)


def test_point_data_urlfilenames_csv_and_netcdf4_share_a_cache_without_clashing() -> None:
    """The same request as csv and as netCDF4 differs only in extension, so both can sit in one cache folder."""
    args = (BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo')
    csv_names = [name for _, name in barra2_dl.download.point_data_urlfilenames(*args)]
    nc_names = [name for _, name in barra2_dl.download.point_data_urlfilenames(*args, fileout_type='netcdf4')]

    assert [Path(name).stem for name in csv_names] == [Path(name).stem for name in nc_names]
    assert set(csv_names).isdisjoint(nc_names)


@live_network
def test_point_data_urlfilenames_netcdf4_is_served() -> None:
    """The netCDF4 point request returns a netCDF4 (HDF5) file."""
    (url, _), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -33.88, 151.18, '2020-01-01', '2020-01-31', 'live', fileout_type='netcdf4'
    )

    response = requests.get(url, timeout=120)

    assert response.status_code == 200
    assert response.content[1:4] == b'HDF'


def test_point_data_urlfilenames_average4_requests_a_box_around_the_site() -> None:
    """The four-node average is one bounding-box request per variable-month, a grid spacing either side of the site."""
    pairs = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -23.55, 133.40, '2023-01-01', '2023-01-31', 'demo', node_selection='average4'
    )

    url, name = pairs[0]
    assert name == 'demo_AUS-11_1hr_average4_ua50m_20230101_20230131.nc'
    assert 'north=-23.44&south=-23.66&east=133.51&west=133.29&horizStride=1' in url
    assert 'latitude=' not in url
    assert url.endswith('accept=netcdf4')
    assert 'time_start=2023-01-01T00:00:00Z&time_end=2023-01-31T23:00:00Z' in url


def test_point_data_urlfilenames_average4_box_follows_the_domain_grid_spacing() -> None:
    """AUST-04 nodes are 0.04 degrees apart, so its box is smaller."""
    (url, _), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL,
        ['ua50m'],
        -33.88,
        151.18,
        '2020-01-01',
        '2020-01-31',
        'demo',
        domain='AUST-04',
        node_selection='average4',
    )

    assert 'north=-33.84&south=-33.92&east=151.22&west=151.14' in url


def test_point_data_urlfilenames_average4_orog_is_requested_for_the_same_box() -> None:
    """The automatic orog is a bounding-box request with no time range, cached under the average4 name."""
    pairs = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['ua50m'], -23.55, 133.40, '2023-01-01', '2023-01-31', 'demo', node_selection='average4'
    )

    url, name = pairs[-1]
    assert name == 'demo_AUS-11_fx_average4_orog.nc'
    assert '/fx/orog/' in url
    assert 'north=-23.44&south=-23.66&east=133.51&west=133.29' in url
    assert 'time_start' not in url


def test_point_data_urlfilenames_average4_cannot_be_csv() -> None:
    """A grid doesn't fit csv, so asking for it is an error rather than a silent switch."""
    with pytest.raises(ValueError, match='netcdf4'):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL,
            ['ua50m'],
            -23.5,
            133.4,
            '2023-01-01',
            '2023-01-31',
            'demo',
            fileout_type='csv_file',
            node_selection='average4',
        )


def test_point_data_urlfilenames_average4_names_do_not_clash_with_the_nearest_node() -> None:
    """Nearest and average4 downloads for the same site and period can share a cache folder."""
    args = (BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo')
    nearest = {name for _, name in barra2_dl.download.point_data_urlfilenames(*args, fileout_type='netcdf4')}
    average = {name for _, name in barra2_dl.download.point_data_urlfilenames(*args, node_selection='average4')}

    assert nearest.isdisjoint(average)


@pytest.mark.parametrize('node_selection', ['area', 'average9'])
def test_point_data_urlfilenames_unsupported_node_selection(node_selection: str) -> None:
    """A point request is for the nearest node or the four-node average; an area has its own function."""
    with pytest.raises(ValueError, match='node_selection'):
        barra2_dl.download.point_data_urlfilenames(
            BARRA2_URL, ['ua50m'], -23.5, 133.4, '2023-01-01', '2023-01-31', 'demo', node_selection=node_selection
        )


@live_network
@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
def test_point_data_urlfilenames_average4_box_returns_nodes_around_the_site(
    domain: str, freq: str, tmp_path: Path
) -> None:
    """The live bounding-box response holds real nodes on both sides of the site, so the four can be picked."""
    (url, _), *_ = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL,
        ['ua50m'],
        -33.88,
        151.18,
        '2020-01-01',
        '2020-01-02',
        'live',
        domain=domain,
        freq=freq,
        node_selection='average4',
    )
    response = requests.get(url, timeout=120)
    (tmp_path / 'grid.nc').write_bytes(response.content)

    with xr.open_dataset(tmp_path / 'grid.nc') as grid:
        lats, lons = grid['lat'].to_numpy(), grid['lon'].to_numpy()

    assert response.status_code == 200
    assert lats.min() <= -33.88 <= lats.max()
    assert lons.min() <= 151.18 <= lons.max()
    assert lats.size >= 2
    assert lons.size >= 2


# endregion


# region area_data_urlfilenames
BOX = LatLonBBox(north=-23.4, south=-23.7, east=133.5, west=133.2)


@pytest.mark.parametrize(
    'box',
    [
        LatLonBBox(north=-23.7, south=-23.4, east=133.5, west=133.2),
        LatLonBBox(north=-23.4, south=-23.7, east=133.2, west=133.5),
        LatLonBBox(north=-23.4, south=-23.4, east=133.5, west=133.2),
    ],
    ids=['north below south', 'east left of west', 'no height'],
)
def test_area_data_urlfilenames_box_the_wrong_way_round(box: LatLonBBox) -> None:
    """A box that is inside out, or has no height or width, is rejected before any URL is built."""
    with pytest.raises(ValueError, match='north must be greater than south and east greater than west'):
        barra2_dl.download.area_data_urlfilenames(box, ['ua50m'], '2023-01-01', '2023-01-31', 'farm')


def test_area_data_urlfilenames_requests_the_box_with_the_box_in_the_name() -> None:
    """One bounding-box request per variable-month for the given box, with the box in the cache filename."""
    pairs = barra2_dl.download.area_data_urlfilenames(BOX, ['ua50m'], '2023-01-01', '2023-02-28', 'farm')

    assert [name for _, name in pairs] == [
        'farm_AUS-11_1hr_area_n-23.4_s-23.7_e133.5_w133.2_ua50m_20230101_20230131.nc',
        'farm_AUS-11_1hr_area_n-23.4_s-23.7_e133.5_w133.2_ua50m_20230201_20230228.nc',
        'farm_AUS-11_fx_area_n-23.4_s-23.7_e133.5_w133.2_orog.nc',
    ]
    assert 'north=-23.4&south=-23.7&east=133.5&west=133.2&horizStride=1' in pairs[0][0]
    assert all(url.endswith('accept=netcdf4') for url, _ in pairs)


def test_area_data_urlfilenames_different_boxes_have_different_cache_files() -> None:
    """Changing the box must not reuse the previous box's cached files."""
    other = LatLonBBox(north=-23.4, south=-23.7, east=133.6, west=133.2)
    first = barra2_dl.download.area_data_urlfilenames(BOX, ['ua50m'], '2023-01-01', '2023-01-31', 'farm')
    second = barra2_dl.download.area_data_urlfilenames(other, ['ua50m'], '2023-01-01', '2023-01-31', 'farm')

    assert {name for _, name in first}.isdisjoint(name for _, name in second)


def test_area_data_urlfilenames_resolves_aliases_and_domain_and_freq() -> None:
    """Aliases are downloaded under server names, and the 20-minute month ends at 23:40."""
    (url, name), *_ = barra2_dl.download.area_data_urlfilenames(
        BOX, ['ua10m'], '2020-01-01', '2020-01-31', 'farm', domain='AUST-04', freq='20min'
    )

    assert '_20min_area_' in name
    assert '/uas/' in url
    assert 'time_end=2020-01-31T23:40:00Z' in url


def test_area_data_urlfilenames_cannot_be_csv() -> None:
    """A grid doesn't fit csv."""
    with pytest.raises(ValueError, match='netcdf4'):
        barra2_dl.download.area_data_urlfilenames(
            BOX, ['ua50m'], '2023-01-01', '2023-01-31', 'farm', fileout_type='csv_file'
        )


def test_area_data_urlfilenames_unknown_variable_and_freq() -> None:
    """Variables and the domain and frequency are validated before any URL is built."""
    with pytest.raises(ValueError, match='Not available'):
        barra2_dl.download.area_data_urlfilenames(BOX, ['ua999m'], '2023-01-01', '2023-01-31', 'farm')
    with pytest.raises(ValueError, match='not supported'):
        barra2_dl.download.area_data_urlfilenames(BOX, ['ua50m'], '2023-01-01', '2023-01-31', 'farm', freq='20min')


@live_network
def test_area_data_urlfilenames_box_returns_a_grid(tmp_path: Path) -> None:
    """The live response for a box is a (time, lat, lon) grid covering it."""
    (url, _), *_ = barra2_dl.download.area_data_urlfilenames(BOX, ['ua50m'], '2023-01-01', '2023-01-02', 'live')
    response = requests.get(url, timeout=120)
    (tmp_path / 'grid.nc').write_bytes(response.content)

    with xr.open_dataset(tmp_path / 'grid.nc') as grid:
        dims = grid['ua50m'].dims
        lats = grid['lat'].to_numpy()

    assert response.status_code == 200
    assert dims == ('time', 'lat', 'lon')
    # nodes whose grid cell overlaps the box are returned, so the edge nodes can sit just inside or outside it
    assert -23.76 < lats.min() < -23.6
    assert -23.5 < lats.max() < -23.35


# endregion


# region nodes_data_urlfilenames
NODES = [LatLonPoint(-23.54, 133.36), LatLonPoint(-23.43, 133.36)]


def test_nodes_data_urlfilenames_requests_the_nodes_box_a_quarter_spacing_off_the_nodes() -> None:
    """One bounding-box request per variable-month; the box is the nodes' box widened by a quarter spacing."""
    pairs = barra2_dl.download.nodes_data_urlfilenames(NODES, ['ua50m'], '2023-01-01', '2023-02-28', 'site')

    assert [name for _, name in pairs] == [
        'site_AUS-11_1hr_nodes_n-23.4025_s-23.5675_e133.3875_w133.3325_ua50m_20230101_20230131.nc',
        'site_AUS-11_1hr_nodes_n-23.4025_s-23.5675_e133.3875_w133.3325_ua50m_20230201_20230228.nc',
        'site_AUS-11_fx_nodes_n-23.4025_s-23.5675_e133.3875_w133.3325_orog.nc',
    ]
    assert 'north=-23.4025&south=-23.5675&east=133.3875&west=133.3325&horizStride=1' in pairs[0][0]
    assert all(url.endswith('accept=netcdf4') for url, _ in pairs)


def test_nodes_data_urlfilenames_one_node_gets_a_box_inside_its_cell() -> None:
    """A single node gets a box of half a spacing across, centred on it: inside its cell, off every cell edge."""
    pairs = barra2_dl.download.nodes_data_urlfilenames(NODES[:1], ['ua50m'], '2023-01-01', '2023-01-31', 'site')

    assert 'north=-23.5125&south=-23.5675&east=133.3875&west=133.3325' in pairs[0][0]


def test_nodes_data_urlfilenames_a_different_choice_has_different_cache_files() -> None:
    """Changing the nodes must not reuse the previous choice's cached files."""
    first = barra2_dl.download.nodes_data_urlfilenames(NODES, ['ua50m'], '2023-01-01', '2023-01-31', 'site')
    second = barra2_dl.download.nodes_data_urlfilenames(NODES[:1], ['ua50m'], '2023-01-01', '2023-01-31', 'site')

    assert {name for _, name in first}.isdisjoint(name for _, name in second)


def test_nodes_data_urlfilenames_uses_the_domain_spacing() -> None:
    """On AUST-04 the box is widened by a quarter of 0.04, and the 20-minute month ends at 23:40."""
    (url, name), *_ = barra2_dl.download.nodes_data_urlfilenames(
        NODES[:1], ['ua10m'], '2020-01-01', '2020-01-31', 'site', domain='AUST-04', freq='20min'
    )

    assert '_20min_nodes_n-23.5300_s-23.5500_e133.3700_w133.3500_uas_' in name
    assert 'time_end=2020-01-31T23:40:00Z' in url


def test_nodes_data_urlfilenames_needs_a_node() -> None:
    """An empty choice is an error."""
    with pytest.raises(ValueError, match='at least one node'):
        barra2_dl.download.nodes_data_urlfilenames([], ['ua50m'], '2023-01-01', '2023-01-31', 'site')


def test_nodes_data_urlfilenames_unknown_variable_and_freq() -> None:
    """Variables and the domain and frequency are validated before any URL is built."""
    with pytest.raises(ValueError, match='Not available'):
        barra2_dl.download.nodes_data_urlfilenames(NODES, ['ua999m'], '2023-01-01', '2023-01-31', 'site')
    with pytest.raises(ValueError, match='not supported'):
        barra2_dl.download.nodes_data_urlfilenames(NODES, ['ua50m'], '2023-01-01', '2023-01-31', 'site', freq='20min')


def test_nodes_data_urlfilenames_cached_files_pass_the_cache_check(tmp_path: Path) -> None:
    """The files a nodes box returns cover the box, so RFC-007's check accepts them from the cache."""
    pairs = barra2_dl.download.nodes_data_urlfilenames(NODES, ['ua50m'], '2023-01-01', '2023-01-31', 'site')
    fixed_url, fixed_name = pairs[-1]
    # the superset fixture holds the nodes of the 5 x 5 block, whose extent covers this box
    shutil.copy(DATA_DIR / 'ncss_box_superset.nc', tmp_path / fixed_name)

    assert barra2_dl.download.cache_problems([(fixed_url, fixed_name)], tmp_path) == []


# endregion


# region preset_variables
@pytest.mark.parametrize('domain', BARRA2_DOMAINS)
@pytest.mark.parametrize('preset', BARRA2_PRESETS)
def test_preset_variables_default_frequency(preset: str, domain: str) -> None:
    """Every preset resolves at the 1hr default on both domains."""
    assert barra2_dl.download.preset_variables(preset, domain) == BARRA2_PRESETS[preset]


def test_preset_variables_wind_at_20min() -> None:
    """The wind preset works at AUST-04 20min."""
    assert barra2_dl.download.preset_variables('wind', 'AUST-04', '20min') == BARRA2_PRESETS['wind']


def test_preset_variables_default_preset_at_20min_points_to_wind() -> None:
    """wind+density at 20min fails naming ps and hurs, says they exist at 1hr, and offers the wind preset."""
    with pytest.raises(ValueError, match=r'needs ps, hurs.*available at 1hr.*Presets available at AUST-04 20min: wind'):
        barra2_dl.download.preset_variables(BARRA2_PRESET_DEFAULT, 'AUST-04', '20min')


@pytest.mark.parametrize(('preset', 'missing'), [('extremes', 'sfcWindmax'), ('environment', 'pr, rsds, hurs')])
def test_preset_variables_partial_presets_at_20min(preset: str, missing: str) -> None:
    """Presets only partly published at 20min are rejected, never downloaded in part."""
    with pytest.raises(ValueError, match=re.escape(f'needs {missing}, which are not available at AUST-04 20min')):
        barra2_dl.download.preset_variables(preset, 'AUST-04', '20min')


def test_preset_variables_unknown_preset() -> None:
    """An unknown preset name lists the presets."""
    with pytest.raises(ValueError, match=re.escape('Unknown preset <windy>. Presets: wind, wind+density')):
        barra2_dl.download.preset_variables('windy')


def test_preset_variables_unsupported_freq() -> None:
    """A frequency the domain doesn't have is rejected."""
    with pytest.raises(ValueError, match='AUS-11 20min is not supported'):
        barra2_dl.download.preset_variables('wind', 'AUS-11', '20min')


def test_preset_variables_returns_a_copy() -> None:
    """Changing the returned list doesn't change the preset."""
    barra2_dl.download.preset_variables('wind').append('ps')

    assert 'ps' not in BARRA2_PRESETS['wind']


# endregion


# region list_variables
LIST_COLUMNS = ['domain', 'freq', 'var', 'units', 'cell_methods', 'long_name']


def _keys(table: pd.DataFrame) -> list[tuple[str, str, str]]:
    """The (domain, freq, var) of each row, in order."""
    return list(table[['domain', 'freq', 'var']].itertuples(index=False, name=None))


def test_list_variables_full_list_equals_the_inventory() -> None:
    """With no arguments every variable is listed, fixed fields included, in the shipped order."""
    table = barra2_dl.download.list_variables()

    assert list(table.columns) == LIST_COLUMNS
    assert list(table.index) == list(range(len(BARRA2_VAR_INFO)))
    assert _keys(table) == list(BARRA2_VAR_INFO)
    info = table[['units', 'cell_methods', 'long_name']].to_dict('records')
    assert info == list(BARRA2_VAR_INFO.values())


@pytest.mark.parametrize(
    ('domain', 'freq'),
    [
        ('AUS-11', None),
        ('AUST-04', None),
        (None, '1hr'),
        (None, '20min'),
        (None, BARRA2_FIXED_FREQ),
        ('AUS-11', '1hr'),
        ('AUST-04', '20min'),
        ('AUS-11', BARRA2_FIXED_FREQ),
    ],
)
def test_list_variables_filters(domain: str | None, freq: str | None) -> None:
    """The domain and frequency each narrow the list, and the index starts again at 0."""
    table = barra2_dl.download.list_variables(domain, freq)

    expected = [key for key in BARRA2_VAR_INFO if domain in (None, key[0]) and freq in (None, key[1])]
    assert expected
    assert _keys(table) == expected
    assert list(table.index) == list(range(len(expected)))


@pytest.mark.parametrize(
    ('search', 'var'),
    [('wsgs', 'wsgsmax'), ('WSGS', 'wsgsmax'), ('of gust', 'wsgsmax'), ('oF GuSt', 'wsgsmax')],
)
def test_list_variables_search_name_and_description(search: str, var: str) -> None:
    """The search matches the name or the long name, ignoring case."""
    assert barra2_dl.download.list_variables('AUS-11', '1hr', search=search)['var'].tolist() == [var]


@pytest.mark.parametrize('search', ['notavar', 'ua.0m', '['])
def test_list_variables_search_is_plain_text_and_may_match_nothing(search: str) -> None:
    """A search is not a regex; no match gives an empty frame that still has the columns."""
    table = barra2_dl.download.list_variables('AUS-11', '1hr', search=search)

    assert table.empty
    assert list(table.columns) == LIST_COLUMNS


@pytest.mark.parametrize(
    ('domain', 'freq', 'message'),
    [
        ('AUS-22', None, 'Unknown domain <AUS-22>. Domains: AUS-11, AUST-04.'),
        (None, '3hr', 'Unknown freq <3hr>. Frequencies: 1hr, 20min, fx.'),
        ('AUS-11', '20min', 'Unknown freq <20min> at AUS-11. Frequencies: 1hr, fx.'),
    ],
)
def test_list_variables_invalid_arguments(domain: str | None, freq: str | None, message: str) -> None:
    """An unknown domain or frequency names the valid choices."""
    with pytest.raises(ValueError, match=re.escape(message)):
        barra2_dl.download.list_variables(domain, freq)


@pytest.mark.parametrize('preset', BARRA2_PRESETS)
def test_list_variables_preset_lists_its_variables(preset: str) -> None:
    """A preset gives exactly its own variables, fixed fields included, and the index starts again at 0."""
    table = barra2_dl.download.list_variables('AUS-11', preset=preset)

    assert set(table['var']) == set(BARRA2_PRESETS[preset])
    assert list(table.index) == list(range(len(table)))


def test_list_variables_preset_combines_with_the_other_filters() -> None:
    """The preset narrows what the domain, frequency and search leave."""
    table = barra2_dl.download.list_variables('AUS-11', '1hr', search='ua', preset='wind')

    assert table['var'].tolist() == ['ua100m', 'ua150m', 'ua200m', 'ua250m', 'ua50m', 'uas']


def test_list_variables_preset_lists_only_what_is_available() -> None:
    """A preset with variables missing at a frequency is listed without them, not refused."""
    table = barra2_dl.download.list_variables('AUST-04', '20min', preset='wind+density')

    assert set(BARRA2_PRESETS['wind+density']) - set(table['var']) == {'ps', 'hurs'}


def test_list_variables_preset_of_a_fixed_field() -> None:
    """The site preset is a fixed field, so it is under fx and not 1hr."""
    assert barra2_dl.download.list_variables('AUS-11', 'fx', preset='site')['var'].tolist() == ['sftlf']
    assert barra2_dl.download.list_variables('AUS-11', '1hr', preset='site').empty


def test_list_variables_unknown_preset() -> None:
    """An unknown preset names the valid ones."""
    with pytest.raises(ValueError, match=re.escape('Unknown preset <winds>. Presets: wind, wind+density,')):
        barra2_dl.download.list_variables(preset='winds')


def test_list_variables_returns_a_new_frame() -> None:
    """Editing the result changes neither the inventory nor the next call."""
    table = barra2_dl.download.list_variables()
    key = _keys(table)[0]
    units = BARRA2_VAR_INFO[key]['units']

    table.loc[0, 'units'] = 'edited'

    assert BARRA2_VAR_INFO[key]['units'] == units
    assert barra2_dl.download.list_variables().loc[0, 'units'] == units


# endregion


# region inventory_changes
CATALOGUE_LINK = '<catalogRef xlink:title="{}" xlink:href="x"/>'


def _serve_catalogues(monkeypatch: pytest.MonkeyPatch, served: dict[tuple[str, str], set[str]]) -> list[str]:
    """Serve a catalogue of each (domain, freq), with the licence and readme entries; the list collects the urls."""
    requested: list[str] = []

    def _get(url: str, **_kwargs: object) -> _FakeResponse:
        requested.append(url)
        found = re.search(r'/reanalysis/([^/]+)/.*/v1/([^/]+)/catalog\.xml$', url)
        assert found
        titles = [*served[(found.group(1), found.group(2))], 'Licence', 'Readme', 'Licence for BARRA2']
        return _FakeResponse(200, ''.join(CATALOGUE_LINK.format(title) for title in titles).encode())

    monkeypatch.setattr(requests.Session, 'get', staticmethod(_get))
    return requested


def test_inventory_changes_is_empty_when_the_lists_match(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server serving exactly the installed list gives no changes, from one catalogue per domain and frequency."""
    requested = _serve_catalogues(monkeypatch, {key: set(names) for key, names in BARRA2_VARS.items()})

    assert barra2_dl.download.inventory_changes() == []
    assert len(requested) == len(BARRA2_VARS) == len(DOMAIN_FREQS) + len(BARRA2_DOMAINS)
    assert requested[0].startswith('https://thredds.nci.org.au/thredds/catalog/ob53/output/reanalysis/')


def test_inventory_changes_reports_added_and_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the domain and frequency that differ are reported, with both directions, and the installed list is kept."""
    before = {key: set(names) for key, names in BARRA2_VARS.items()}
    served = {key: set(names) for key, names in BARRA2_VARS.items()}
    served[('AUS-11', '1hr')] = (served[('AUS-11', '1hr')] - {'ua50m'}) | {'zz9', 'newvar'}
    served[('AUST-04', BARRA2_FIXED_FREQ)] |= {'newfixed'}
    _serve_catalogues(monkeypatch, served)

    changes = barra2_dl.download.inventory_changes()

    assert sorted(map(str, changes)) == [
        'AUS-11 1hr: added newvar, zz9; removed ua50m',
        'AUST-04 fx: added newfixed',
    ]
    assert before == BARRA2_VARS


@pytest.mark.parametrize(
    ('reply', 'message'),
    [
        (requests.ConnectionError('offline'), 'Could not reach the BARRA2 catalogue'),
        (_FakeResponse(503, b'busy'), 'Status code: 503'),
        (_FakeResponse(200, CATALOGUE_LINK.format('Licence').encode()), 'lists no variables'),
    ],
    ids=['unreachable', 'status', 'empty'],
)
def test_inventory_changes_raises_when_the_server_list_cannot_be_read(
    reply: _FakeResponse | Exception, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server fault is reported as one, not as every variable having been removed."""
    _script_get(monkeypatch, [reply])

    with pytest.raises(barra2_dl.download.InventoryCheckError, match=message):
        barra2_dl.download.inventory_changes()


@live_network
def test_inventory_matches_server() -> None:
    """The checked-in inventory lists the same variables as the THREDDS catalogue. The scheduled workflow runs this."""
    changes = '\n'.join(map(str, barra2_dl.download.inventory_changes()))

    assert not changes, f'Run scripts/build_barra2_inventory.py and review the diff. BARRA2 has changed:\n{changes}'


# endregion


# region resolve_variable_versions
def _das_text(version: str) -> str:
    """An OPeNDAP .das response carrying the given variable_version."""
    return f'Attributes {{ NC_GLOBAL {{ String variable_version "{version}"; }} }}'


def test_resolve_variable_versions_reads_each_variables_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each variable (and the automatic orog) gets the version its own file reports; aliases resolve to server names."""
    versions = {'uas': 'v20231001', 'ua50m': 'v20240516', 'orog': 'v20231001'}

    def _get(url: str, **_kwargs: object) -> _FakeResponse:
        found = re.search(r'/([A-Za-z0-9]+)_AUS-11_ERA5', url)
        assert found
        return _FakeResponse(200, _das_text(versions[found.group(1)]).encode())

    monkeypatch.setattr(requests.Session, 'get', staticmethod(_get))

    result = barra2_dl.download.resolve_variable_versions(['ua10m', 'ua50m'], 'AUS-11', '1hr')

    assert result == versions


def test_resolve_variable_versions_asks_the_opendap_attributes(fake_get: list[str]) -> None:
    """Versions come from the small OPeNDAP .das request, not a data download."""
    barra2_dl.download.resolve_variable_versions(['ua50m'], 'AUST-04', '20min')

    assert all('/dodsC/' in url and url.endswith('.nc.das') for url in fake_get)
    assert any('/20min/ua50m/' in url for url in fake_get)
    assert any('/fx/orog/' in url for url in fake_get)


@pytest.mark.parametrize('failure', ['status', 'text', 'error'])
def test_resolve_variable_versions_falls_back_to_latest(failure: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A variable whose version can't be read is recorded as latest."""

    def _get(url: str, **_kwargs: object) -> _FakeResponse:
        if failure == 'error':
            raise requests.ConnectionError('offline')
        if failure == 'status':
            return _FakeResponse(404, b'')
        return _FakeResponse(200, b'no such attribute')

    monkeypatch.setattr(requests.Session, 'get', staticmethod(_get))

    assert barra2_dl.download.resolve_variable_versions(['ua50m']) == {'ua50m': 'latest', 'orog': 'latest'}


def test_resolve_variable_versions_without_variables_is_empty(fake_get: list[str]) -> None:
    """No variables means nothing to resolve, not even the automatic orog."""
    assert barra2_dl.download.resolve_variable_versions([]) == {}
    assert fake_get == []


def test_resolve_variable_versions_unsupported_freq() -> None:
    """An unsupported domain and frequency is rejected."""
    with pytest.raises(ValueError, match='not supported'):
        barra2_dl.download.resolve_variable_versions(['ua50m'], 'AUS-11', '20min')


@live_network
@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
def test_resolve_variable_versions_live(domain: str, freq: str) -> None:
    """The server reports a dated version such as v20240516 for the winds and the node altitude."""
    result = barra2_dl.download.resolve_variable_versions(['ua50m', 'va50m'], domain, freq)

    assert set(result) == {'ua50m', 'va50m', 'orog'}
    assert all(re.fullmatch(r'v\d{8}', version) for version in result.values())


# endregion


# region download_serial
@live_network
@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
def test_download_serial(domain: str, freq: str, tmp_path: Path) -> None:
    """Three months of the 50 m variables download from every supported domain and frequency."""
    download_folder = tmp_path / 'cache'
    download_folder.mkdir()
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL,
        VARS_50M,
        LatLonPoint(-23.5527472, 133.3961111).lat,
        LatLonPoint(-23.5527472, 133.3961111).lon,
        datetime(2023, 1, 1),
        datetime(2023, 3, 31),
        'live',
        domain=domain,
        freq=freq,
    )

    barra2_dl.download.download_serial(urlfilenames, download_folder)

    for item in [item[1] for item in urlfilenames]:
        filename = download_folder / os.path.basename(item)
        assert filename.exists()


def test_download_serial_offline(fake_get: list[str], tmp_path: Path) -> None:
    """Every pair is fetched in order and saved, without touching the network."""
    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(3)]

    barra2_dl.download.download_serial(urlfilenames, tmp_path)

    assert fake_get == [url for url, _ in urlfilenames]
    assert sorted(p.name for p in tmp_path.iterdir()) == ['file_0.csv', 'file_1.csv', 'file_2.csv']


def test_download_serial_cancel_mid_run_stops_new_requests(fake_get: list[str], tmp_path: Path) -> None:
    """Setting cancel from progress stops the next request; the files not yet tried come back cancelled."""
    cancel = threading.Event()
    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(4)]

    results = barra2_dl.download.download_serial(
        urlfilenames,
        tmp_path,
        progress=lambda done, _total, _result: cancel.set() if done == 2 else None,
        cancel=cancel,
    )

    assert [result.status for result in results] == ['downloaded', 'downloaded', 'cancelled', 'cancelled']
    assert fake_get == [url for url, _ in urlfilenames[:2]]


def test_download_serial_empty_list(fake_get: list[str], tmp_path: Path) -> None:
    """An empty list downloads nothing."""
    barra2_dl.download.download_serial([], tmp_path)

    assert fake_get == []


# endregion


# region request options
class _SessionLog:
    """Records each request's session, timeout and User-Agent, and how many sessions were closed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, reply: _FakeResponse) -> None:
        self.sessions: list[requests.Session] = []
        self.timeouts: list[object] = []
        self.closed: list[requests.Session] = []

        def _get(session: requests.Session, _url: str, *, timeout: float) -> _FakeResponse:
            self.sessions.append(session)
            self.timeouts.append(timeout)
            return reply

        monkeypatch.setattr(requests.Session, 'get', _get)
        monkeypatch.setattr(requests.Session, 'close', lambda session: self.closed.append(session))


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_download_passes_the_timeout_and_retries(
    download: str, monkeypatch: pytest.MonkeyPatch, sleeps: list[float], tmp_path: Path
) -> None:
    """Every attempt uses the timeout given, and the file is tried once more than the retries given."""
    log = _SessionLog(monkeypatch, _FakeResponse(503, b'busy'))

    (result,) = getattr(barra2_dl.download, download)([('https://x.test/a', 'a.csv')], tmp_path, timeout=5, retries=1)

    assert (result.status, result.attempts) == ('failed', 2)
    assert log.timeouts == [5, 5]
    assert sleeps == [1]


def test_download_no_retries(monkeypatch: pytest.MonkeyPatch, sleeps: list[float], tmp_path: Path) -> None:
    """retries=0 makes one attempt."""
    _script_get(monkeypatch, [_FakeResponse(503, b'busy')])

    (result,) = barra2_dl.download.download_serial([('https://x.test/a', 'a.csv')], tmp_path, retries=0)

    assert (result.attempts, sleeps) == (1, [])


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
@pytest.mark.parametrize('options', [{'timeout': 0}, {'timeout': float('inf')}, {'retries': -1}], ids=str)
def test_download_rejects_unusable_request_options(
    options: dict[str, float], download: str, fake_get: list[str], tmp_path: Path
) -> None:
    """A timeout or retry count that can't work is refused before any request."""
    with pytest.raises(ValueError, match=next(iter(options))):
        getattr(barra2_dl.download, download)([('https://x.test/a', 'a.csv')], tmp_path, **options)

    assert fake_get == []


def test_download_serial_reuses_one_identified_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """All files share a session, which names barra2-dl and its version to the server and is closed at the end."""
    log = _SessionLog(monkeypatch, _FakeResponse())

    barra2_dl.download.download_serial([(f'https://x.test/{i}', f'{i}.csv') for i in range(3)], tmp_path)

    assert len(log.sessions) == 3
    assert len(set(map(id, log.sessions))) == 1
    assert log.sessions[0].headers['User-Agent'] == f'barra2-dl/{version("barra2-dl")}'
    assert log.closed == log.sessions[:1]


def test_download_multithread_gives_each_worker_its_own_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two workers that are busy at the same time use two sessions, and both are closed."""
    log = _SessionLog(monkeypatch, _FakeResponse())
    both_busy = threading.Barrier(2, timeout=10)
    recorded_get = requests.Session.get

    def _get(session: requests.Session, url: str, **options: Any) -> requests.Response:
        both_busy.wait()
        return recorded_get(session, url, **options)

    monkeypatch.setattr(requests.Session, 'get', _get)

    barra2_dl.download.download_multithread(
        [(f'https://x.test/{i}', f'{i}.csv') for i in range(2)], tmp_path, workers=2
    )

    assert len(set(map(id, log.sessions))) == 2
    assert set(map(id, log.closed)) == set(map(id, log.sessions))


def test_resolve_variable_versions_and_inventory_changes_pass_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lookups take a timeout too."""
    log = _SessionLog(monkeypatch, _FakeResponse(200, b'<catalogRef xlink:title="ua50m"/>'))

    barra2_dl.download.resolve_variable_versions(['ua50m'], timeout=7)
    barra2_dl.download.inventory_changes(timeout=7)

    assert set(log.timeouts) == {7}


# endregion


# region download_multithread
@live_network
@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
def test_download_multithread(domain: str, freq: str, tmp_path: Path) -> None:
    """Three months of the 50 m variables download from every supported domain and frequency."""
    download_folder = tmp_path / 'cache'
    download_folder.mkdir()
    urlfilenames = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL,
        VARS_50M,
        LatLonPoint(-23.5527472, 133.3961111).lat,
        LatLonPoint(-23.5527472, 133.3961111).lon,
        datetime(2023, 1, 1),
        datetime(2023, 3, 31),
        'live',
        domain=domain,
        freq=freq,
    )

    barra2_dl.download.download_multithread(urlfilenames, download_folder)

    for item in [item[1] for item in urlfilenames]:
        filename = download_folder / os.path.basename(item)
        assert filename.exists()


@pytest.mark.parametrize(('cpus', 'expected'), [(12, 11), (2, 1), (1, 1), (None, 1)])
def test_default_workers_follows_the_cpu_count(
    cpus: int | None, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default is worked out from the machine when called; one CPU, or an unknown count, gives one worker."""
    monkeypatch.setattr(os, 'cpu_count', lambda: cpus)

    assert barra2_dl.download.default_workers() == expected


@pytest.mark.parametrize(('workers', 'expected'), [(None, 5), (2, 2), (8, 8), (0, 1)])
def test_download_multithread_pool_size(
    workers: int | None, expected: int, fake_get: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The pool has workers threads (one fewer than the CPUs by default), never fewer than one."""
    monkeypatch.setattr(os, 'cpu_count', lambda: 6)
    sizes: list[int] = []
    real_pool = barra2_dl.download.ThreadPool

    def recording_pool(size: int) -> ThreadPool:
        sizes.append(size)
        return real_pool(size)

    monkeypatch.setattr(barra2_dl.download, 'ThreadPool', recording_pool)
    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(3)]

    if workers is None:
        results = barra2_dl.download.download_multithread(urlfilenames, tmp_path)
    else:
        results = barra2_dl.download.download_multithread(urlfilenames, tmp_path, workers=workers)

    assert sizes == [expected]
    assert [result.status for result in results] == ['downloaded'] * 3


def test_download_multithread_offline(fake_get: list[str], tmp_path: Path) -> None:
    """Every pair is fetched and saved in parallel, without touching the network."""
    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(5)]

    barra2_dl.download.download_multithread(urlfilenames, tmp_path)

    assert sorted(fake_get) == sorted(url for url, _ in urlfilenames)
    assert len(list(tmp_path.iterdir())) == 5


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_download_results_come_back_in_input_order(
    download: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each input has a result, in input order: downloaded, skipped or failed."""
    (tmp_path / 'file_1.csv').write_bytes(b'cached')
    monkeypatch.setattr(
        requests.Session,
        'get',
        staticmethod(lambda url, **_k: _FakeResponse(404, b'') if url.endswith('/2') else _FakeResponse()),
    )
    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(4)]

    results = getattr(barra2_dl.download, download)(urlfilenames, tmp_path)

    assert [(result.filename, result.status) for result in results] == [
        ('file_0.csv', 'downloaded'),
        ('file_1.csv', 'skipped'),
        ('file_2.csv', 'failed'),
        ('file_3.csv', 'downloaded'),
    ]


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_download_progress_is_called_once_per_file_from_the_calling_thread(
    download: str, fake_get: list[str], tmp_path: Path
) -> None:
    """progress(done, total, result) runs for each file in order, on the thread that called the download."""
    calls: list[tuple[int, int, str, int]] = []

    def progress(done: int, total: int, result: barra2_dl.download.FileResult) -> None:
        calls.append((done, total, result.filename, threading.get_ident()))

    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(3)]

    getattr(barra2_dl.download, download)(urlfilenames, tmp_path, progress=progress)

    assert [call[:3] for call in calls] == [(1, 3, 'file_0.csv'), (2, 3, 'file_1.csv'), (3, 3, 'file_2.csv')]
    assert {call[3] for call in calls} == {threading.get_ident()}


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_download_cancelled_before_the_start_makes_no_request(
    download: str, fake_get: list[str], tmp_path: Path
) -> None:
    """With cancel already set every file comes back cancelled and nothing is requested or written."""
    cancel = threading.Event()
    cancel.set()
    urlfilenames = [(f'https://example.test/{i}', f'file_{i}.csv') for i in range(3)]

    results = getattr(barra2_dl.download, download)(urlfilenames, tmp_path, cancel=cancel)

    assert [result.status for result in results] == ['cancelled'] * 3
    assert fake_get == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_download_missing_folder_raises(download: str, fake_get: list[str], tmp_path: Path) -> None:
    """A missing cache folder still raises before any request."""
    with pytest.raises(FileNotFoundError):
        getattr(barra2_dl.download, download)([('https://example.test/a', 'a.csv')], tmp_path / 'missing')

    assert fake_get == []


# endregion
# endregion


# region Helpers
# region _list_months
@pytest.mark.parametrize(
    ('start_datetime', 'end_datetime', 'expected'),
    [
        (
            '1/1/2023',
            '1/1/2024',
            [
                Timestamp('2023-01-01 00:00:00'),
                Timestamp('2023-02-01 00:00:00'),
                Timestamp('2023-03-01 00:00:00'),
                Timestamp('2023-04-01 00:00:00'),
                Timestamp('2023-05-01 00:00:00'),
                Timestamp('2023-06-01 00:00:00'),
                Timestamp('2023-07-01 00:00:00'),
                Timestamp('2023-08-01 00:00:00'),
                Timestamp('2023-09-01 00:00:00'),
                Timestamp('2023-10-01 00:00:00'),
                Timestamp('2023-11-01 00:00:00'),
                Timestamp('2023-12-01 00:00:00'),
                Timestamp('2024-01-01 00:00:00'),
            ],
        ),
    ],
)
def test_list_months(start_datetime: str, end_datetime: str, expected: list) -> None:
    """Test with parametrization."""
    assert barra2_dl.download._list_months(start_datetime, end_datetime) == expected


@pytest.mark.parametrize(
    ('start_datetime', 'end_datetime', 'expected'),
    [
        # a mid-month start still includes the month it falls in
        ('2023-01-15', '2023-03-10', [Timestamp('2023-01-01'), Timestamp('2023-02-01'), Timestamp('2023-03-01')]),
        ('2023-01-31', '2023-02-01', [Timestamp('2023-01-01'), Timestamp('2023-02-01')]),
        (datetime(2023, 1, 15, 13, 30), datetime(2023, 1, 20), [Timestamp('2023-01-01')]),
        # start and end within the same month give that month only
        ('2023-06-10', '2023-06-20', [Timestamp('2023-06-01')]),
        # end at the very start of the next month includes it
        ('2023-12-31', '2024-01-01', [Timestamp('2023-12-01'), Timestamp('2024-01-01')]),
    ],
)
def test_list_months_mid_month_start(
    start_datetime: str | datetime, end_datetime: str | datetime, expected: list
) -> None:
    """The start month is never dropped when the start date is not the first of the month."""
    assert barra2_dl.download._list_months(start_datetime, end_datetime) == expected


def test_list_months_invalid_start() -> None:
    """An unparseable start is reported as such."""
    with pytest.raises(ValueError, match='Invalid start_datetime'):
        barra2_dl.download._list_months('not a date', '2023-01-01')


def test_list_months_invalid_end() -> None:
    """An unparseable end is reported as such."""
    with pytest.raises(ValueError, match='Invalid end_datetime'):
        barra2_dl.download._list_months('2023-01-01', 'not a date')


# endregion


# region _download_file
def _download_file(url: str, file_name: str, folder: Path, **options: Any) -> barra2_dl.download.FileResult:
    """Call the helper under test with a session of its own."""
    with requests.Session() as session:
        return barra2_dl.download._download_file(url, file_name, folder, session=session, **options)


def test_download_file_waits_double_up_to_a_minute(
    monkeypatch: pytest.MonkeyPatch, sleeps: list[float], tmp_path: Path
) -> None:
    """More retries than the default keep doubling the wait, but never past 60 seconds."""
    _script_get(monkeypatch, [_FakeResponse(503, b'busy')])

    result = _download_file('https://example.test/a', 'a.csv', tmp_path, retries=8)

    assert result.attempts == 9
    assert sleeps == [1, 2, 4, 8, 16, 32, 60, 60]


def test_download_file_writes_content(fake_get: list[str], tmp_path: Path) -> None:
    """A 200 response is saved as folder/file_name."""
    _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert fake_get == ['https://example.test/a']
    assert (tmp_path / 'a.csv').read_bytes() == b'time,ua50m\n1,2.0\n'


@pytest.mark.parametrize('status_code', [404, 500])
def test_download_file_failed_status_writes_nothing(
    status_code: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A non-200 response is reported but not raised, and no file is created."""
    monkeypatch.setattr(requests.Session, 'get', staticmethod(lambda *_a, **_k: _FakeResponse(status_code, b'error')))

    _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert not (tmp_path / 'a.csv').exists()


def test_download_file_existing_file_is_skipped(fake_get: list[str], tmp_path: Path) -> None:
    """An existing file is neither re-fetched nor overwritten, so a re-run resumes."""
    (tmp_path / 'a.csv').write_bytes(b'original')

    _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert fake_get == []
    assert (tmp_path / 'a.csv').read_bytes() == b'original'


def test_download_file_result_downloaded(fake_get: list[str], tmp_path: Path) -> None:
    """A download returns its filename, status, status code and the one attempt."""
    result = _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert result == barra2_dl.download.FileResult('a.csv', 'downloaded', 200, 1)


def test_download_file_result_skipped(fake_get: list[str], tmp_path: Path) -> None:
    """An existing file is reported as skipped, with no attempt."""
    (tmp_path / 'a.csv').write_bytes(b'original')

    result = _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert result == barra2_dl.download.FileResult('a.csv', 'skipped')


def test_download_file_404_is_not_retried(monkeypatch: pytest.MonkeyPatch, sleeps: list[float], tmp_path: Path) -> None:
    """A 404 fails at once: one attempt, no waiting, nothing written."""
    requested = _script_get(monkeypatch, [_FakeResponse(404, b'missing')])

    result = _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert result == barra2_dl.download.FileResult('a.csv', 'failed', 404, 1, 'Status code: 404')
    assert len(requested) == 1
    assert sleeps == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    'bad_reply',
    [_FakeResponse(503, b'busy'), _FakeResponse(200, b''), requests.ConnectionError('reset'), requests.Timeout('slow')],
    ids=['5xx', 'empty', 'connection-error', 'timeout'],
)
def test_download_file_retries_then_succeeds(
    bad_reply: _FakeResponse | Exception, monkeypatch: pytest.MonkeyPatch, sleeps: list[float], tmp_path: Path
) -> None:
    """A transient failure is retried after 1 then 2 seconds, and a later success is written."""
    requested = _script_get(monkeypatch, [bad_reply, bad_reply, _FakeResponse()])

    result = _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert result == barra2_dl.download.FileResult('a.csv', 'downloaded', 200, 3)
    assert len(requested) == 3
    assert sleeps == [1, 2]
    assert (tmp_path / 'a.csv').exists()


@pytest.mark.parametrize(
    ('bad_reply', 'status_code', 'error'),
    [
        (_FakeResponse(500, b'x'), 500, 'Status code: 500'),
        (_FakeResponse(200, b''), 200, 'The response was empty.'),
        (requests.ConnectionError('reset'), None, 'ConnectionError: reset'),
        (requests.Timeout('slow'), None, 'Timeout: slow'),
    ],
    ids=['5xx', 'empty', 'connection-error', 'timeout'],
)
def test_download_file_gives_up_after_four_attempts(
    bad_reply: _FakeResponse | Exception,
    status_code: int | None,
    error: str,
    monkeypatch: pytest.MonkeyPatch,
    sleeps: list[float],
    tmp_path: Path,
) -> None:
    """Three retries (four attempts) waiting 1, 2 and 4 seconds, then a failed result: nothing is raised or written."""
    requested = _script_get(monkeypatch, [bad_reply])

    result = _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert result == barra2_dl.download.FileResult('a.csv', 'failed', status_code, 4, error)
    assert len(requested) == 4
    assert sleeps == [1, 2, 4]
    assert list(tmp_path.iterdir()) == []


def test_download_file_missing_folder(fake_get: list[str], tmp_path: Path) -> None:
    """A missing folder raises before any request is made."""
    with pytest.raises(FileNotFoundError):
        _download_file('https://example.test/a', 'a.csv', tmp_path / 'missing')

    assert fake_get == []


def test_download_file_empty_response_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """A 200 with an empty body is a failure: logged as an error, and nothing is written."""
    monkeypatch.setattr(requests.Session, 'get', staticmethod(lambda *_a, **_k: _FakeResponse(200, b'')))

    _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert list(tmp_path.iterdir()) == []
    errors = [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR]
    assert any('The response was empty' in message for message in errors)


def test_download_file_write_interrupted_leaves_no_final_file(
    fake_get: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A write that fails part way leaves nothing under the final name, so the next run fetches it again."""

    def partial_write(self: Path, data: bytes) -> int:
        with self.open('wb') as file:
            file.write(data[:3])
        raise OSError('disk full')

    monkeypatch.setattr(Path, 'write_bytes', partial_write)

    with pytest.raises(OSError, match='disk full'):
        _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert not (tmp_path / 'a.csv').exists()


def test_download_file_success_leaves_no_part_file(fake_get: list[str], tmp_path: Path) -> None:
    """A finished download is renamed into place, so no .part file remains."""
    _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert [path.name for path in tmp_path.iterdir()] == ['a.csv']


def test_download_file_overwrites_part_left_by_killed_run(fake_get: list[str], tmp_path: Path) -> None:
    """A .part file from a killed run is replaced by the next download."""
    (tmp_path / 'a.csv.part').write_bytes(b'half')

    _download_file('https://example.test/a', 'a.csv', tmp_path)

    assert [path.name for path in tmp_path.iterdir()] == ['a.csv']
    assert (tmp_path / 'a.csv').read_bytes() == b'time,ua50m\n1,2.0\n'


# endregion


# region _check_cache
@pytest.mark.parametrize('fileout_type', ['csv_file', 'netcdf4'])
def test_check_cache_point_matching_request_is_skipped(fileout_type: str, fake_get: list[str], tmp_path: Path) -> None:
    """Cached point files made for the requested point are reused, not fetched."""
    pairs = _point_pairs(FIXTURE_LAT, FIXTURE_LON, fileout_type)
    _seed_cache(tmp_path, pairs)
    before = _snapshot(tmp_path)

    barra2_dl.download.download_serial(pairs, tmp_path)

    assert fake_get == []
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize('fileout_type', ['csv_file', 'netcdf4'])
def test_check_cache_point_within_tolerance_is_skipped(fileout_type: str, fake_get: list[str], tmp_path: Path) -> None:
    """A request 0.0004 degrees away is the same point at the 3 decimals NCSS writes."""
    pairs = _point_pairs(FIXTURE_LAT - 0.0004, FIXTURE_LON, fileout_type)
    _seed_cache(tmp_path, pairs)

    barra2_dl.download.download_serial(pairs, tmp_path)

    assert fake_get == []


@pytest.mark.parametrize('fileout_type', ['csv_file', 'netcdf4'])
@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_check_cache_point_moved_raises_before_any_request(
    download: str, fileout_type: str, fake_get: list[str], tmp_path: Path
) -> None:
    """A point 0.1 degrees away raises, naming the file and both locations; nothing is fetched or changed."""
    pairs = _point_pairs(FIXTURE_LAT - 0.1, FIXTURE_LON, fileout_type)
    _seed_cache(tmp_path, pairs)
    before = _snapshot(tmp_path)

    with pytest.raises(barra2_dl.download.CacheMismatchError) as error:
        getattr(barra2_dl.download, download)(pairs, tmp_path)

    names = [name for _, name in pairs]
    assert [name for name, _ in error.value.problems] == names
    assert error.value.problems[0][1] == 'holds -23.550, 133.400; requested -23.650, 133.400'
    assert names[0] in str(error.value)
    assert fake_get == []
    assert _snapshot(tmp_path) == before


def test_check_cache_average4_point_inside_nodes_is_skipped(fake_get: list[str], tmp_path: Path) -> None:
    """A point moved inside the cached grid's nodes still has its four surrounding nodes."""
    pairs = _average4_pairs(-23.60, 133.40)
    _seed_cache(tmp_path, pairs)

    barra2_dl.download.download_serial(pairs, tmp_path)

    assert fake_get == []


def test_check_cache_average4_point_outside_nodes_raises(fake_get: list[str], tmp_path: Path) -> None:
    """A point outside the cached grid's nodes fails, naming the point its nodes don't surround."""
    pairs = _average4_pairs(-23.70, 133.40)
    _seed_cache(tmp_path, pairs)

    with pytest.raises(barra2_dl.download.CacheMismatchError) as error:
        barra2_dl.download.download_serial(pairs, tmp_path)

    assert error.value.problems[0][1] == "its nodes don't surround -23.700, 133.400"
    assert fake_get == []


def test_check_cache_area_inside_bounds_is_skipped(fake_get: list[str], tmp_path: Path) -> None:
    """A box inside the cached grid's geospatial bounds is covered."""
    pairs = _area_pairs(LatLonBBox(north=-23.4, south=-23.7, east=133.5, west=133.2))
    _seed_cache(tmp_path, pairs)

    barra2_dl.download.download_serial(pairs, tmp_path)

    assert fake_get == []


def test_check_cache_area_wider_than_bounds_raises(fake_get: list[str], tmp_path: Path) -> None:
    """A wider box than the cached grid covers fails."""
    pairs = _area_pairs(LatLonBBox(north=-23.0, south=-23.7, east=133.5, west=133.2))
    _seed_cache(tmp_path, pairs)

    with pytest.raises(barra2_dl.download.CacheMismatchError) as error:
        barra2_dl.download.download_serial(pairs, tmp_path)

    assert error.value.problems[0][1] == "doesn't cover the box"
    assert fake_get == []


@pytest.mark.parametrize('download', ['download_serial', 'download_multithread'])
def test_check_cache_one_mismatch_among_many_changes_nothing(
    download: str, fake_get: list[str], tmp_path: Path
) -> None:
    """One moved file among cached and missing ones raises one error listing only it, before any request."""
    pairs = barra2_dl.download.point_data_urlfilenames(
        BARRA2_URL, ['tas', 'pr'], FIXTURE_LAT, FIXTURE_LON, '2023-01-01', '2023-02-28', 'fixture'
    )
    _seed_cache(tmp_path, pairs)
    # the fixtures cache only January, and its pr file was made for another point
    moved = tmp_path / 'fixture_AUS-11_1hr_pr_20230101_20230131.csv'
    moved.write_text(moved.read_text().replace('GridPointRequestedAt[23.550S', 'GridPointRequestedAt[24.550S'))
    before = _snapshot(tmp_path)

    with pytest.raises(barra2_dl.download.CacheMismatchError) as error:
        getattr(barra2_dl.download, download)(pairs, tmp_path)

    assert [name for name, _ in error.value.problems] == [moved.name]
    assert fake_get == []
    assert _snapshot(tmp_path) == before


def test_check_cache_fixed_field_is_checked_like_a_point(fake_get: list[str], tmp_path: Path) -> None:
    """The fixed orog file, which has one row, is checked against the requested point too."""
    pairs = _point_pairs(FIXTURE_LAT - 0.1, FIXTURE_LON)
    (tmp_path / 'fixture_AUS-11_fx_orog.csv').write_bytes((DATA_DIR / 'fixture_AUS-11_fx_orog.csv').read_bytes())

    with pytest.raises(barra2_dl.download.CacheMismatchError) as error:
        barra2_dl.download.download_serial(pairs, tmp_path)

    assert [name for name, _ in error.value.problems] == ['fixture_AUS-11_fx_orog.csv']


def test_check_cache_url_without_location_is_not_checked(fake_get: list[str], tmp_path: Path) -> None:
    """Urls that aren't BARRA2 requests keep today's behaviour: an existing file is skipped unread."""
    (tmp_path / 'a.csv').write_bytes(b'')

    barra2_dl.download.download_serial([('https://example.test/a', 'a.csv')], tmp_path)

    assert fake_get == []


# endregion


# region _cached_file_problem
POINT_URL = 'https://example.test/x?latitude={lat}&longitude={lon}&accept={accept}'


@pytest.mark.parametrize(
    ('station', 'lat', 'lon', 'expected'),
    [
        ('GridPointRequestedAt[33.880S_151.180E]', -33.88, 151.18, None),
        ('GridPointRequestedAt[33.880N_151.180W]', 33.88, -151.18, None),
        (
            'GridPointRequestedAt[33.880N_151.180W]',
            -33.88,
            151.18,
            'holds 33.880, -151.180; requested -33.880, 151.180',
        ),
        # AUS-11 reaches 207.39 E: the request may give it either way
        ('GridPointRequestedAt[23.550S_207.390E]', -23.55, 207.39, None),
        ('GridPointRequestedAt[23.550S_207.390E]', -23.55, -152.61, None),
        ('GridPointRequestedAt[23.550S_207.390E]', -23.55, 27.39, 'holds -23.550, 207.390; requested -23.550, 27.390'),
    ],
)
def test_cached_file_problem_station_hemispheres_and_longitude_wrap(
    station: str, lat: float, lon: float, expected: str | None, tmp_path: Path
) -> None:
    """The station value is parsed with south and west negative, and longitudes compared on -180 to 180."""
    path = tmp_path / 'a.csv'
    path.write_text(f'time,station,latitude,longitude,tas\n2023-01-01T00:00:00Z,{station},0,0,1\n')

    assert (
        barra2_dl.download._cached_file_problem(path, POINT_URL.format(lat=lat, lon=lon, accept='csv_file')) == expected
    )


@pytest.mark.parametrize(
    ('name', 'content', 'accept'),
    [
        ('empty.csv', b'', 'csv_file'),
        ('column_row_only.csv', b'time,station,latitude,longitude,tas\n', 'csv_file'),
        ('no_station_column.csv', b'time,latitude\n2023-01-01T00:00:00Z,-23.54\n', 'csv_file'),
        ('no_location.csv', b'time,station\n2023-01-01T00:00:00Z,somewhere\n', 'csv_file'),
        ('not_netcdf.nc', b'not netcdf', 'netcdf4'),
    ],
)
def test_cached_file_problem_unreadable_file(name: str, content: bytes, accept: str, tmp_path: Path) -> None:
    """An empty file, a csv without a data row or location, or a non-netCDF file can't be read."""
    path = tmp_path / name
    path.write_bytes(content)

    problem = barra2_dl.download._cached_file_problem(path, POINT_URL.format(lat=-23.55, lon=133.4, accept=accept))

    assert problem == "can't be read"


@live_network
@pytest.mark.parametrize('fileout_type', ['csv_file', 'netcdf4'])
@pytest.mark.parametrize('lon', [133.40, 190.0])
def test_cached_file_problem_live_station_format(fileout_type: str, lon: float, tmp_path: Path) -> None:
    """The server's GridPointRequestedAt format still parses, including a longitude above 180."""
    ((url, name),) = _point_pairs(-23.55, lon, fileout_type)[-1:]  # the fixed orog request: one small file
    tmp_path.mkdir(exist_ok=True)
    barra2_dl.download.download_serial([(url, name)], tmp_path)

    assert (tmp_path / name).exists()
    assert barra2_dl.download._cached_file_problem(tmp_path / name, url) is None


def test_cached_file_problem_netcdf_without_expected_variable(tmp_path: Path) -> None:
    """A netCDF file without station_description can't be read as a point."""
    path = tmp_path / 'a.nc'
    xr.Dataset({'tas': ('time', [1.0, 2.0])}).to_netcdf(path)

    problem = barra2_dl.download._cached_file_problem(path, POINT_URL.format(lat=-23.55, lon=133.4, accept='netcdf4'))

    assert problem == "can't be read"


def test_cached_file_problem_grid_without_axes(tmp_path: Path) -> None:
    """A netCDF grid without lat and lon axes can't be read."""
    path = tmp_path / 'grid_AUS-11_1hr_average4_tas.nc'
    xr.Dataset({'tas': ('time', [1.0, 2.0])}).to_netcdf(path)
    url = 'https://example.test/x?north=1&south=0&east=1&west=0'

    assert barra2_dl.download._cached_file_problem(path, url) == "can't be read"


# endregion
# endregion
