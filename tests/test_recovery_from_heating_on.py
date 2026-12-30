"""Relance prévue pendant HEATING_ON (création ou redémarrage en journée)."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.SmartHRT.const import TimerKey
from custom_components.SmartHRT.coordinator import SmartHRTState


async def _at_planned_start(create_coordinator, delay, duration):
    """Heure prévue atteinte en HEATING_ON ; le recalcul donne un départ dans `delay`."""
    coord = await create_coordinator(
        initial_state=SmartHRTState.HEATING_ON,
        smartheating_mode=True,
        interior_temp=18.0,
        exterior_temp=8.0,
    )

    def calc():
        coord.data.recovery_start_hour = dt_util.now() + delay
        coord.data.recovery_duration_hours = duration

    with patch.object(coord, "calculate_recovery_time", side_effect=calc):
        coord._on_recovery_start_hour(None)
    return coord


@pytest.mark.asyncio
async def test_starts_before_the_stop_hour_when_needed(create_coordinator, caplog):
    """Pièce trop froide : départ immédiat, transition valide, RCth inchangé."""
    coord = await _at_planned_start(create_coordinator, timedelta(minutes=10), 9.0)
    assert coord.data.current_state == SmartHRTState.HEATING_PROCESS
    assert "Transition invalide" not in caplog.text


@pytest.mark.asyncio
async def test_postponed_when_not_needed_yet(create_coordinator):
    """Pièce restée chaude : pas de chauffe, nouvelle heure programmée."""
    coord = await _at_planned_start(create_coordinator, timedelta(hours=5), 4.0)
    assert coord.data.current_state == SmartHRTState.HEATING_ON
    timer = coord._timer_manager.get_info(TimerKey.RECOVERY_START)
    assert timer.scheduled_time == coord.data.recovery_start_hour


@pytest.mark.asyncio
async def test_nothing_planned_when_recovery_is_too_short(create_coordinator):
    """Durée < 15 min : ni chauffe, ni nouvelle heure."""
    coord = await _at_planned_start(create_coordinator, timedelta(hours=5), 0.1)
    assert coord.data.current_state == SmartHRTState.HEATING_ON
    assert not coord._timer_manager.is_active(TimerKey.RECOVERY_START)


@pytest.mark.asyncio
async def test_stop_hour_during_recovery_is_a_valid_transition(
    create_coordinator, caplog
):
    """Coupure pendant la relance : nouveau cycle, sans transition forcée."""
    coord = await create_coordinator(
        initial_state=SmartHRTState.HEATING_PROCESS,
        smartheating_mode=True,
        interior_temp=16.0,
        exterior_temp=8.0,
    )
    await coord._async_on_recoverycalc_hour()
    assert coord.data.current_state == SmartHRTState.DETECTING_LAG
    assert "Transition invalide" not in caplog.text
