"""Fin de mesure du RCth quand la pièce remonte ou se stabilise."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.SmartHRT.coordinator import SmartHRTState
from custom_components.SmartHRT.data_model import SmartHRTData

NOW = "custom_components.SmartHRT.coordinator.dt_util.now"


async def _cooling(create_coordinator, **kwargs):
    """Surveillance commencée à 20 °C, 5 °C dehors."""
    coord = await create_coordinator(
        initial_state=SmartHRTState.MONITORING,
        smartheating_mode=True,
        interior_temp=20.0,
        exterior_temp=5.0,
        **kwargs,
    )
    data = coord.data
    data.recovery_adaptive_mode = True
    data.wind_speed_avg = 5.0
    data.time_recovery_calc = dt_util.now()
    data.temp_recovery_calc, data.text_recovery_calc = 20.0, 5.0
    coord._reset_cooling_measure()
    return coord


def _play(coord, readings):
    """Rejoue des mesures (heures depuis le début, température)."""
    start = coord.data.time_recovery_calc
    for hours, temp in readings:
        coord.data.interior_temp = temp
        with patch(NOW, return_value=start + timedelta(hours=hours)):
            coord._check_temperature_thresholds()


COOLING = [(1, 19.6), (2, 19.2), (3, 19.0)]


@pytest.mark.asyncio
async def test_rcth_measured_up_to_the_minimum_when_the_room_warms(create_coordinator):
    coord = await _cooling(create_coordinator)
    _play(coord, [*COOLING, (4, 19.1)])
    assert not coord.data.cooling_measured
    before = coord.data.rcth_lw
    _play(coord, [(5, 19.2)])
    assert coord.data.cooling_measured
    # 20 → 19 °C en 3 h avec 5 °C dehors
    assert coord.data.rcth_calculated == pytest.approx(43.5, abs=0.1)
    assert coord.data.rcth_lw != before
    # L'heure de relance reste suivie
    assert coord.data.current_state == SmartHRTState.MONITORING


@pytest.mark.asyncio
async def test_rcth_measured_when_the_room_is_stable(create_coordinator):
    coord = await _cooling(create_coordinator)
    _play(coord, [*COOLING, (5.9, 19.0)])
    assert not coord.data.cooling_measured
    _play(coord, [(6, 19.0)])
    assert coord.data.cooling_measured
    assert coord.data.rcth_calculated == pytest.approx(43.5, abs=0.1)


@pytest.mark.asyncio
async def test_measured_only_once(create_coordinator):
    """Rien de plus n'est appris ensuite, ni au départ de la relance."""
    coord = await _cooling(create_coordinator)
    _play(coord, [*COOLING, (4, 19.5)])
    learned = (coord.data.rcth, coord.data.rcth_lw, coord.data.rcth_hw)
    _play(coord, [(6, 18.0), (7, 20.0)])
    coord.on_recovery_start()
    assert (coord.data.rcth, coord.data.rcth_lw, coord.data.rcth_hw) == learned


@pytest.mark.asyncio
async def test_steady_cooling_is_measured_at_recovery_start(create_coordinator):
    """Nuit normale : comme avant, jusqu'au départ de la relance."""
    coord = await _cooling(create_coordinator)
    _play(coord, COOLING)
    assert not coord.data.cooling_measured
    start = coord.data.time_recovery_calc
    with patch(NOW, return_value=start + timedelta(hours=4)):
        coord.on_recovery_start()
    assert coord.data.rcth_calculated == pytest.approx(58.0, abs=0.1)


@pytest.mark.asyncio
async def test_small_drop_teaches_nothing(create_coordinator):
    coord = await _cooling(create_coordinator)
    before = coord.data.rcth_lw
    _play(coord, [(0.5, 19.9), (1, 20.4)])
    assert coord.data.cooling_measured
    assert coord.data.rcth_lw == before


@pytest.mark.asyncio
async def test_measure_survives_a_restart(create_coordinator):
    coord = await _cooling(create_coordinator)
    _play(coord, COOLING)
    restored = SmartHRTData.from_dict(coord.data.as_dict())
    assert restored.cooling_low_temp == 19.0
    assert restored.cooling_low_time == coord.data.cooling_low_time


@pytest.mark.asyncio
async def test_new_cooling_starts_a_new_measure(create_coordinator):
    coord = await _cooling(create_coordinator)
    _play(coord, [*COOLING, (4, 19.5)])
    coord.force_state(SmartHRTState.DETECTING_LAG)
    coord._on_temperature_decrease_detected()
    assert not coord.data.cooling_measured
    assert coord.data.cooling_low_temp == 19.5
