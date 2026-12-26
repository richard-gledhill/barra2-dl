"""This module contains the barra2.convert test function(s)."""

from typing import Any

import numpy as np
import pandas as pd
import pytest

import barra2_dl.convert


# region calculate_wind_speed
@pytest.mark.parametrize(
    ('u', 'v', 'expected'),
    [
        (1, 1, 1.4142135623730951),
        (-1, -1, 1.4142135623730951),
        (1.0, 1.0, 1.4142135623730951),
        (-1.0, -1.0, 1.4142135623730951),
        (0, 0, 0),
        (0.0, 0.0, 0.0),
    ],
)
def test_calculate_wind_speed(u: float, v: float, expected: float) -> None:
    """Test with parametrization."""
    assert barra2_dl.convert.calculate_wind_speed(u, v) == expected


def test_calculate_wind_returns_builtin_float() -> None:
    """Speed and direction are built-in floats, not numpy scalars."""
    assert type(barra2_dl.convert.calculate_wind_speed(3, 4)) is float
    assert type(barra2_dl.convert.calculate_wind_direction(3, 4)) is float


# endregion


# region wind_components_to_speed
@pytest.mark.parametrize('ua,va,expected', [([3, 0], [4, 0], [5, 0]), ([0, 0], [0, 0], [0, 0]), (0, 0, 0), (3, 4, 5)])
def test_wind_components_to_speed[T: (float, list[float | int])](ua: T, va: T, expected: T) -> None:
    """Test with parametrization."""
    assert barra2_dl.convert.wind_components_to_speed(ua, va) == expected


@pytest.mark.parametrize(
    'ua,va',
    [('3', 4), (3, '4'), (['3', 0], [4, 0]), ([3, 0], ['4', 0]), ([3, 0], [4]), ([3, 0], 4), (3, [4, 0]), ('3', '4')],
)
def test_wind_components_to_speed_exception(ua: Any, va: Any) -> None:
    """Test with parametrization."""
    with pytest.raises(ValueError):
        barra2_dl.convert.wind_components_to_speed(ua, va)


# endregion


# region calculate_wind_direction
@pytest.mark.parametrize(
    'u, v, expected',
    [
        (0, 0, 0.0),  # Test when both u and v are zero
        (1, 0, 270.0),  # Test when u is non-zero and v is zero
        (0, 1, 180.0),  # Test when u is zero and v is non-zero
        (1, 1, 225.0),  # Test when both u and v are positive
        (-1, -1, 45.0),  # Test when both u and v are negative
        (-1, 1, 135.0),  # Test when u is negative and v is positive
        (1, -1, 315.0),  # Test when u is positive and v is negative
    ],
)
def test_calculate_wind_direction(u: float, v: float, expected: float) -> None:
    """Test with parametrization."""
    assert np.isclose(barra2_dl.convert.calculate_wind_direction(u, v), expected)


# endregion


# region wind_components_to_direction
@pytest.mark.parametrize('ua,va', [(2.5, 3), (7, 4)])
def test_wind_components_to_direction_float_int_input(ua: float, va: float) -> None:
    """Test the function with float and integer inputs."""
    assert isinstance(barra2_dl.convert.wind_components_to_direction(ua, va), float)


@pytest.mark.parametrize('ua,va', [([2, 3.5, 1], [4, 5, 1.5]), ([5, 2], [0.8, 3])])
def test_wind_components_to_direction_list_input(ua: list[float | int], va: list[float | int]) -> None:
    """Test the function with list inputs containing both integers and floats."""
    assert isinstance(barra2_dl.convert.wind_components_to_direction(ua, va), list)
    assert all(isinstance(i, float) for i in barra2_dl.convert.wind_components_to_direction(ua, va))


@pytest.mark.parametrize('ua,va', [([2, 3], [4])])
def test_wind_components_to_direction_mismatched_list_lengths(ua: list[float | int], va: list[float | int]) -> None:
    """Test the function with mismatched list lengths."""
    with pytest.raises(ValueError):
        barra2_dl.convert.wind_components_to_direction(ua, va)


@pytest.mark.parametrize('ua,va', [(2, [4]), ([2, '3'], [4, 5])])
def test_wind_components_to_direction_invalid_input(ua: Any, va: Any) -> None:
    """Test the function with inputs not following the correct types."""
    with pytest.raises(ValueError):
        barra2_dl.convert.wind_components_to_direction(ua, va)


def test_wind_components_to_direction_list_values() -> None:
    """List input gives the same values as the scalar function, including zero components."""
    result = barra2_dl.convert.wind_components_to_direction([0, 1, 0], [0, 0, 1])
    assert np.allclose(result, [0.0, 270.0, 180.0])


def test_wind_components_numpy_float_scalars() -> None:
    """Scalars of the numpy float type (a float subclass) are accepted."""
    assert np.isclose(barra2_dl.convert.wind_components_to_speed(np.float64(3), np.float64(4)), 5.0)
    assert np.isclose(barra2_dl.convert.wind_components_to_direction(np.float64(1), np.float64(0)), 270.0)


# endregion


# region convert_wind_components
UA50 = 'ua50m[unit="m s-1"]'
VA50 = 'va50m[unit="m s-1"]'
V50 = 'v50m[unit="m s-1"]'
PHI50 = 'v50m_phi_met[unit="degrees"]'


def test_convert_wind_components_adds_speed_and_direction() -> None:
    """A ua/va pair gains speed and meteorological direction columns."""
    df = pd.DataFrame({'time': [1, 2, 3], UA50: [3.0, 0.0, 1.0], VA50: [4.0, 0.0, 0.0]})

    result = barra2_dl.convert.convert_wind_components(df)

    assert list(result.columns) == ['time', UA50, VA50, V50, PHI50]
    assert np.allclose(result[V50], [5.0, 0.0, 1.0])
    assert np.allclose(result[PHI50], [216.8698976, 0.0, 270.0])


def test_convert_wind_components_multiple_heights() -> None:
    """Each height with both components present is converted independently."""
    df = pd.DataFrame(
        {
            'ua50m[unit="m s-1"]': [3.0],
            'va50m[unit="m s-1"]': [4.0],
            'ua100m[unit="m s-1"]': [6.0],
            'va100m[unit="m s-1"]': [8.0],
        }
    )

    result = barra2_dl.convert.convert_wind_components(df)

    assert np.isclose(result['v50m[unit="m s-1"]'].iloc[0], 5.0)
    assert np.isclose(result['v100m[unit="m s-1"]'].iloc[0], 10.0)
    assert 'v100m_phi_met[unit="degrees"]' in result.columns


@pytest.mark.parametrize(
    'columns',
    [
        {'time': [1], 'ta50m[unit="K"]': [290.0]},  # no wind components
        {'time': [1], UA50: [3.0]},  # u without v
        {'time': [1], VA50: [4.0]},  # v without u
    ],
)
def test_convert_wind_components_nothing_to_convert(columns: dict[str, list[float]]) -> None:
    """Frames without a complete ua/va pair come back with no new columns."""
    df = pd.DataFrame(columns)

    result = barra2_dl.convert.convert_wind_components(df)

    assert list(result.columns) == list(df.columns)


def test_convert_wind_components_surface_wind_column_name() -> None:
    """The 10 m surface wind pair is converted to a height-named speed column."""
    df = pd.DataFrame({'uas[unit="m s-1"]': [3.0], 'vas[unit="m s-1"]': [4.0]})

    result = barra2_dl.convert.convert_wind_components(df)

    assert 'v10m[unit="m s-1"]' in result.columns


def test_convert_wind_components_renames_surface_wind_to_alias() -> None:
    """uas/vas come out as ua10m/va10m, beside v10m speed and direction, so every height is named alike."""
    df = pd.DataFrame({'time': [1], 'uas[unit="m s-1"]': [3.0], 'vas[unit="m s-1"]': [4.0]})

    result = barra2_dl.convert.convert_wind_components(df)

    assert list(result.columns) == [
        'time',
        'ua10m[unit="m s-1"]',
        'va10m[unit="m s-1"]',
        'v10m[unit="m s-1"]',
        'v10m_phi_met[unit="degrees"]',
    ]
    assert result['ua10m[unit="m s-1"]'].iloc[0] == 3.0
    assert np.isclose(result['v10m[unit="m s-1"]'].iloc[0], 5.0)


def test_convert_wind_components_exact_match_ignores_similar_names() -> None:
    """The uas column is paired with vas, not with uasmax/vasmax, which are left as they are."""
    df = pd.DataFrame(
        {
            'uasmax[unit="m s-1"]': [30.0],
            'vasmax[unit="m s-1"]': [40.0],
            'uas[unit="m s-1"]': [3.0],
            'vas[unit="m s-1"]': [4.0],
        }
    )

    result = barra2_dl.convert.convert_wind_components(df)

    assert np.isclose(result['v10m[unit="m s-1"]'].iloc[0], 5.0)
    assert 'uasmax[unit="m s-1"]' in result.columns
    assert 'vasmax[unit="m s-1"]' in result.columns


def test_convert_wind_components_pressure_level_not_matched_as_height() -> None:
    """A pressure-level wind (ua200, hPa) is not mistaken for the 200 m height wind (ua200m)."""
    df = pd.DataFrame({'ua200[unit="m s-1"]': [30.0], 'va200[unit="m s-1"]': [40.0], VA50: [4.0]})

    result = barra2_dl.convert.convert_wind_components(df)

    assert list(result.columns) == list(df.columns)


def test_convert_wind_components_1500m() -> None:
    """The 1500 m pair converts to v1500m columns."""
    df = pd.DataFrame({'ua1500m[unit="m s-1"]': [6.0], 'va1500m[unit="m s-1"]': [8.0]})

    result = barra2_dl.convert.convert_wind_components(df)

    assert np.isclose(result['v1500m[unit="m s-1"]'].iloc[0], 10.0)
    assert 'v1500m_phi_met[unit="degrees"]' in result.columns


@pytest.mark.parametrize('index', [[2, 3], [1, 0], [5, 5]], ids=['filtered', 're-sorted', 'repeated'])
def test_convert_wind_components_keeps_rows_together_for_any_index(index: list[int]) -> None:
    """Each row gets its own speed and direction, and keeps its label, whatever the index of the frame."""
    df = pd.DataFrame({'ua50m[unit="m s-1"]': [3.0, 0.0], 'va50m[unit="m s-1"]': [4.0, -2.0]}, index=index)

    result = barra2_dl.convert.convert_wind_components(df)

    assert result['v50m[unit="m s-1"]'].tolist() == [5.0, 2.0]
    assert result['v50m_phi_met[unit="degrees"]'].tolist() == pytest.approx([216.8699, 0.0])
    assert result.index.tolist() == index


@pytest.mark.parametrize(('present', 'missing'), [('ua50m', 'va50m'), ('va50m', 'ua50m')])
def test_convert_wind_components_warns_of_half_a_pair(
    present: str, missing: str, caplog: pytest.LogCaptureFixture
) -> None:
    """One component without the other can't be converted, so it is left as it is with a warning."""
    df = pd.DataFrame({f'{present}[unit="m s-1"]': [3.0]})

    with caplog.at_level('WARNING', logger='barra2_dl.convert'):
        result = barra2_dl.convert.convert_wind_components(df)

    assert list(result.columns) == list(df.columns)
    assert f'{present} has no matching {missing}' in caplog.text


def test_convert_wind_components_does_not_modify_input() -> None:
    """The input frame is left unchanged."""
    df = pd.DataFrame({UA50: [3.0], VA50: [4.0]})

    barra2_dl.convert.convert_wind_components(df)

    assert list(df.columns) == [UA50, VA50]


# endregion


# region convert_units
def test_convert_units_temperature_pressure_precipitation() -> None:
    """K, Pa and kg m-2 s-1 columns are converted and their unit suffix renamed."""
    df = pd.DataFrame(
        {
            'tas[unit="K"]': [293.15],
            'ta50m[unit="K"]': [273.15],
            'ps[unit="Pa"]': [101325.0],
            'pr[unit="kg m-2 s-1"]': [0.001],
        }
    )

    result = barra2_dl.convert.convert_units(df)

    assert list(result.columns) == ['tas[unit="degC"]', 'ta50m[unit="degC"]', 'ps[unit="hPa"]', 'pr[unit="mm h-1"]']
    assert np.allclose(result.iloc[0].tolist(), [20.0, 0.0, 1013.25, 3.6])


def test_convert_units_leaves_other_columns() -> None:
    """Columns with other or no units are unchanged."""
    df = pd.DataFrame({'time': ['2023-01-01T00:00:00Z'], UA50: [3.0], 'hurs[unit="%"]': [80.0]})

    result = barra2_dl.convert.convert_units(df)

    assert result.equals(df)


def test_convert_units_does_not_modify_input() -> None:
    """The input frame keeps its SI values and names."""
    df = pd.DataFrame({'tas[unit="K"]': [293.15]})

    barra2_dl.convert.convert_units(df)

    assert list(df.columns) == ['tas[unit="K"]']
    assert df.iloc[0, 0] == 293.15


# endregion
