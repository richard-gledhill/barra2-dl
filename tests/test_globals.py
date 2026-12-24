"""This module contains data-integrity tests for barra2.globals."""

import ast
import re
from datetime import timedelta
from pathlib import Path

import pytest

import barra2_dl.globals
from barra2_dl.globals import (
    _BARRA2_URL_FX,
    BARRA2_DOMAINS,
    BARRA2_FIXED_FREQ,
    BARRA2_FIXED_VARS_AUTO,
    BARRA2_FREQS,
    BARRA2_INDEX,
    BARRA2_PRESET_DEFAULT,
    BARRA2_PRESETS,
    BARRA2_URL,
    BARRA2_VAR_ALIASES,
    BARRA2_VAR_INFO,
    BARRA2_VARS,
    BARRA2_WIND_VARS,
)


# region Public names
def _top_level(tree: ast.Module) -> dict[str, ast.stmt | None]:
    """Return each name assigned at the top level of a module, with the statement that follows its assignment."""
    names: dict[str, ast.stmt | None] = {}
    for node, following in zip(tree.body, [*tree.body[1:], None], strict=True):
        match node:
            case ast.Assign(targets=[ast.Name(id=name)]):
                names[name] = following
            case ast.AnnAssign(target=ast.Name(id=name)) | ast.TypeAlias(name=ast.Name(id=name)):
                names[name] = following
    return names


ASSIGNED = _top_level(ast.parse(Path(barra2_dl.globals.__file__).read_text(encoding='utf-8')))


def test_all_lists_every_public_name() -> None:
    """A name assigned in globals is either listed in __all__ or private."""
    assert {name for name in ASSIGNED if not name.startswith('_')} == set(barra2_dl.globals.__all__)


@pytest.mark.parametrize('name', barra2_dl.globals.__all__)
def test_public_name_has_a_docstring(name: str) -> None:
    """Each public name is followed by a docstring, without which the API reference leaves it out."""
    match ASSIGNED[name]:
        case ast.Expr(value=ast.Constant(value=str(text))):
            assert text.strip()
        case following:
            pytest.fail(f'{name} is followed by {following!r}, not a docstring')


# endregion


# region BARRA2_INDEX
def test_index_columns() -> None:
    """The join key starts with time and has no duplicates."""
    assert BARRA2_INDEX[0] == 'time'
    assert len(BARRA2_INDEX) == len(set(BARRA2_INDEX))


# endregion


# region BARRA2_WIND_VARS
@pytest.mark.parametrize('entry', BARRA2_WIND_VARS, ids=[entry[0] for entry in BARRA2_WIND_VARS])
def test_wind_vars_pairs_are_consistent(entry: tuple[str, str, int]) -> None:
    """Each (ua, va, height) tuple names matching u/v variables and their height in metres."""
    ua, va, height = entry
    assert ua.startswith('ua')
    assert va == ua.replace('u', 'v', 1)
    assert isinstance(height, int)
    if ua == 'uas':  # uas/vas are the 10 m winds and carry no height in their name
        assert height == 10
    else:
        assert ua == f'ua{height}m'


def test_wind_vars_are_unique() -> None:
    """No wind variable or height is listed twice."""
    names = [name for entry in BARRA2_WIND_VARS for name in entry[:2]]
    heights = [height for *_, height in BARRA2_WIND_VARS]
    assert len(names) == len(set(names))
    assert len(heights) == len(set(heights))


def test_wind_vars_are_server_names() -> None:
    """The table holds server names only; aliases are never listed in it."""
    names = {name for entry in BARRA2_WIND_VARS for name in entry[:2]}
    assert names.isdisjoint(BARRA2_VAR_ALIASES)


# endregion


# region BARRA2_VAR_ALIASES
@pytest.mark.parametrize(('alias', 'server'), BARRA2_VAR_ALIASES.items())
def test_aliases_name_the_height_of_their_server_variable(alias: str, server: str) -> None:
    """Each alias points at a wind table variable and names that variable's height."""
    heights = {name: height for ua, va, height in BARRA2_WIND_VARS for name in (ua, va)}
    assert server in heights
    assert alias == f'{server[:2]}{heights[server]}m'


# endregion


# region BARRA2_DOMAINS and BARRA2_FREQS
def test_freqs_cover_every_domain() -> None:
    """Every domain has frequencies, and only known domains are listed."""
    assert set(BARRA2_FREQS) == set(BARRA2_DOMAINS)


@pytest.mark.parametrize('domain', BARRA2_FREQS)
def test_freqs_include_hourly_default(domain: str) -> None:
    """1hr, the default frequency, is available on every domain."""
    assert BARRA2_FREQS[domain]['1hr'] == timedelta(hours=1)


def test_freqs_aust04_20min() -> None:
    """AUST-04 publishes 20-minute data."""
    assert BARRA2_FREQS['AUST-04']['20min'] == timedelta(minutes=20)


def test_freqs_are_1hr_and_20min_only() -> None:
    """3hr, day and mon are not supported (RFC-002 decision 3)."""
    assert {freq for freqs in BARRA2_FREQS.values() for freq in freqs} == {'1hr', '20min'}


# endregion


# region BARRA2_VARS and BARRA2_VAR_INFO
DOMAIN_FREQS = [(domain, freq) for domain, freqs in BARRA2_FREQS.items() for freq in freqs]


@pytest.mark.parametrize(('domain', 'freq'), [*DOMAIN_FREQS, *((d, BARRA2_FIXED_FREQ) for d in BARRA2_DOMAINS)])
def test_inventory_covers_every_domain_freq(domain: str, freq: str) -> None:
    """Every supported (domain, freq), and each domain's fixed fields, has an inventory entry."""
    assert BARRA2_VARS[(domain, freq)]


def test_inventory_has_no_unsupported_entries() -> None:
    """The inventory lists only supported frequencies and the fixed fields."""
    assert set(BARRA2_VARS) == {*DOMAIN_FREQS, *((d, BARRA2_FIXED_FREQ) for d in BARRA2_DOMAINS)}


@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
def test_inventory_has_every_wind_var(domain: str, freq: str) -> None:
    """Every wind table variable is in the inventory wherever height winds exist."""
    assert {name for entry in BARRA2_WIND_VARS for name in entry[:2]} <= BARRA2_VARS[(domain, freq)]


def test_inventory_info_for_every_var() -> None:
    """Every inventory variable has units recorded, and the info keys match the inventory."""
    assert {(d, f, v) for (d, f), names in BARRA2_VARS.items() for v in names} == set(BARRA2_VAR_INFO)
    assert all(info['units'] for info in BARRA2_VAR_INFO.values())


def test_inventory_cell_methods_mark_hourly_means() -> None:
    """Precipitation (pr) and rsds are hourly means at 1hr, which RFC-003 needs for its time axes."""
    for domain in BARRA2_DOMAINS:
        assert 'time: mean' in BARRA2_VAR_INFO[(domain, '1hr', 'pr')]['cell_methods']
        assert 'time: mean' in BARRA2_VAR_INFO[(domain, '1hr', 'rsds')]['cell_methods']


# endregion


# region BARRA2_PRESETS and fixed fields
def test_preset_default_is_wind_density() -> None:
    """wind+density is the default preset (RFC-002 decision 1)."""
    assert BARRA2_PRESET_DEFAULT == 'wind+density'
    assert BARRA2_PRESET_DEFAULT in BARRA2_PRESETS


@pytest.mark.parametrize('domain', BARRA2_DOMAINS)
@pytest.mark.parametrize('preset', [name for name in BARRA2_PRESETS if name != 'site'])
def test_presets_available_at_1hr(preset: str, domain: str) -> None:
    """Every time-series preset is available at 1hr on both domains."""
    assert set(BARRA2_PRESETS[preset]) <= BARRA2_VARS[(domain, '1hr')]


@pytest.mark.parametrize('domain', BARRA2_DOMAINS)
def test_site_preset_is_fixed_fields(domain: str) -> None:
    """The site preset holds only fixed fields, and not orog, which every download already gets."""
    assert set(BARRA2_PRESETS['site']) <= BARRA2_VARS[(domain, BARRA2_FIXED_FREQ)]
    assert not set(BARRA2_PRESETS['site']) & set(BARRA2_FIXED_VARS_AUTO)


def test_presets_have_no_repeats() -> None:
    """No preset lists a variable twice."""
    for variables in BARRA2_PRESETS.values():
        assert len(variables) == len(set(variables))


@pytest.mark.parametrize('domain', BARRA2_DOMAINS)
def test_fixed_vars_auto_is_orog(domain: str) -> None:
    """The node altitude orog is added to every point download and is a fixed field (RFC-002 decision 2)."""
    assert BARRA2_FIXED_VARS_AUTO == ['orog']
    assert set(BARRA2_FIXED_VARS_AUTO) <= BARRA2_VARS[(domain, BARRA2_FIXED_FREQ)]


@pytest.mark.parametrize('preset', ['wind', 'wind+density', 'wind+stability'])
def test_wind_presets_hold_known_pairs(preset: str) -> None:
    """Wind components in the wind presets are covered by BARRA2_WIND_VARS, and come in u/v pairs."""
    variables = BARRA2_PRESETS[preset]
    pairs = {entry[:2] for entry in BARRA2_WIND_VARS}
    components = [v for v in variables if v.startswith(('ua', 'va', 'uas', 'vas'))]
    assert components
    for var in components:
        assert any(var in pair for pair in pairs)
    for ua, va, *_ in BARRA2_WIND_VARS:
        assert (ua in variables) == (va in variables)


# endregion


# region BARRA2_URL
TEMPLATE_FIELDS = {
    'domain': 'AUS-11',
    'model': 'BARRA-R2',
    'freq': '1hr',
    'var': 'ua50m',
    'year': 2023,
    'month': 1,
    'latitude': -23.55,
    'longitude': 133.39,
    'time_start_str': '2023-01-01T00:00:00Z',
    'time_end_str': '2023-01-31T23:00:00Z',
    'fileout_type': 'csv_file',
}

DOMAIN_FREQS = [(domain, freq) for domain, freqs in BARRA2_FREQS.items() for freq in freqs]


@pytest.mark.parametrize(('domain', 'freq'), DOMAIN_FREQS)
def test_url_template_formats_fully(domain: str, freq: str) -> None:
    """The template fills with the fields download.py supplies and leaves no placeholders."""
    fields = TEMPLATE_FIELDS | {'domain': domain, 'model': BARRA2_DOMAINS[domain], 'freq': freq}
    formatted = BARRA2_URL.format(**fields)
    assert not re.search(r'[{}]', formatted)
    assert formatted.startswith('https://thredds.nci.org.au/')
    assert f'/reanalysis/{domain}/' in formatted
    assert f'/{freq}/ua50m/' in formatted
    assert f'_{freq}_202301-202301.nc' in formatted
    assert formatted.endswith('accept=csv_file')


@pytest.mark.parametrize('domain', BARRA2_DOMAINS)
def test_fx_url_template_formats_fully(domain: str) -> None:
    """The fx template fills with no time range and no month in the file name."""
    formatted = _BARRA2_URL_FX.format(
        domain=domain, model=BARRA2_DOMAINS[domain], var='orog', latitude=-33.88, longitude=151.18, fileout_type='csv'
    )
    assert not re.search(r'[{}]', formatted)
    assert f'/{domain}/' in formatted
    assert f'/fx/orog/latest/orog_{domain}_ERA5_historical_hres_BOM_{BARRA2_DOMAINS[domain]}_v1.nc?' in formatted
    assert 'time_start' not in formatted


def test_url_template_uses_only_supplied_fields() -> None:
    """Every placeholder in the templates is one download.py provides."""
    for url in (BARRA2_URL, _BARRA2_URL_FX):
        assert set(re.findall(r'{(\w+)', url)) <= set(TEMPLATE_FIELDS)


# endregion
