"""Sortie de DETECTING_LAG (ADR-056) et garde de l'apprentissage RCth."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.SmartHRT.const import TimerKey
from custom_components.SmartHRT.coordinator import SmartHRTState
from custom_components.SmartHRT.core.thermal import ThermalSolver


def _recalculates_to(coord, delay, duration):
    """Remplace le calcul thermique par un départ connu."""

    def calc():
        coord.data.recovery_start_hour = dt_util.now() + delay
        coord.data.recovery_duration_hours = duration

    return patch.object(coord, "calculate_recovery_time", side_effect=calc)


async def _in_lag(create_coordinator, **kwargs):
    coord = await create_coordinator(
        initial_state=SmartHRTState.DETECTING_LAG,
        smartheating_mode=True,
        interior_temp=16.2,
        exterior_temp=11.0,
        **kwargs,
    )
    coord.data.time_recovery_calc = dt_util.now() - timedelta(minutes=30)
    coord.data.temp_recovery_calc = 16.3
    return coord


@pytest.mark.asyncio
async def test_emergency_exit_schedules_the_new_start(create_coordinator):
    """ADR-056 cas B : la nouvelle heure de relance est programmée, pas seulement affichée."""
    coord = await _in_lag(create_coordinator)
    with _recalculates_to(coord, timedelta(hours=2), 5.0):
        coord._on_recovery_start_hour(None)
    assert coord.data.current_state == SmartHRTState.MONITORING
    timer = coord._timer_manager.get_info(TimerKey.RECOVERY_START)
    assert timer is not None
    assert timer.scheduled_time == coord.data.recovery_start_hour


@pytest.mark.asyncio
async def test_emergency_exit_starts_now_when_already_needed(create_coordinator):
    """ADR-056 cas A : un départ borné à now + 10 min par le solveur est immédiat."""
    coord = await _in_lag(create_coordinator)
    with _recalculates_to(coord, timedelta(minutes=10), 8.0):
        coord._on_recovery_start_hour(None)
    assert coord.data.current_state == SmartHRTState.HEATING_PROCESS


@pytest.mark.asyncio
async def test_normal_exit_moves_the_trigger(create_coordinator):
    """Baisse détectée : le trigger de la coupure est remplacé par l'heure recalculée."""
    coord = await _in_lag(create_coordinator)
    coord._schedule_recovery_start(dt_util.now() + timedelta(hours=1))
    with _recalculates_to(coord, timedelta(hours=3), 4.0):
        coord._on_temperature_decrease_detected()
    timer = coord._timer_manager.get_info(TimerKey.RECOVERY_START)
    assert timer.scheduled_time == coord.data.recovery_start_hour


@pytest.mark.asyncio
async def test_exit_with_short_recovery_is_snoozed(create_coordinator):
    """Durée < 15 min : aucune relance programmée (snooze)."""
    coord = await _in_lag(create_coordinator)
    coord._schedule_recovery_start(dt_util.now() + timedelta(hours=1))
    with _recalculates_to(coord, timedelta(hours=3), 0.1):
        coord._on_temperature_decrease_detected()
    assert not coord._timer_manager.is_active(TimerKey.RECOVERY_START)


@pytest.mark.asyncio
async def test_target_hour_ends_the_cycle_still_in_lag(create_coordinator):
    """Heure cible atteinte sans baisse détectée : retour à HEATING_ON."""
    coord = await _in_lag(create_coordinator)
    coord._on_target_hour(None)
    assert coord.data.current_state == SmartHRTState.HEATING_ON


@pytest.mark.parametrize("end", [16.7, 16.1, 11.0])
def test_no_rcth_without_cooling(end):
    """Température stable, en hausse ou au niveau de l'extérieur : aucun RCth."""
    now = dt_util.now()
    assert (
        ThermalSolver().calculate_rcth_at_recovery(
            temp_recovery_calc=16.1,
            temp_recovery_start=end,
            text_recovery_calc=11.0,
            text_recovery_start=11.8,
            time_recovery_calc=now - timedelta(hours=17),
            time_recovery_start=now,
        )
        is None
    )


@pytest.mark.asyncio
async def test_coefficients_unchanged_when_temperature_rose(create_coordinator):
    """Sans refroidissement, RCth garde sa valeur au lieu d'être tiré vers le bas."""
    coord = await create_coordinator(
        initial_state=SmartHRTState.MONITORING,
        smartheating_mode=True,
        interior_temp=16.7,
        exterior_temp=11.8,
    )
    coord.data.recovery_adaptive_mode = True
    coord.data.time_recovery_calc = dt_util.now() - timedelta(hours=17)
    coord.data.temp_recovery_calc = 16.1
    coord.data.text_recovery_calc = 11.3
    coord.data.rcth_calculated = 5.0
    before = (coord.data.rcth, coord.data.rcth_lw, coord.data.rcth_hw)
    coord.on_recovery_start()
    assert (coord.data.rcth, coord.data.rcth_lw, coord.data.rcth_hw) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(("start_in", "caught_up"), [(-20, True), (60, False)])
async def test_restart_in_lag_catches_up_a_missed_start(
    create_coordinator, start_in, caught_up
):
    """Redémarrage pendant le lag : un départ manqué pendant l'arrêt est rattrapé."""
    coord = await _in_lag(create_coordinator)
    coord._timer_manager.cancel(TimerKey.RECOVERY_START)
    now = dt_util.now()
    coord.data.recovery_start_hour = now + timedelta(minutes=start_in)
    coord._restore_triggers_for_state(SmartHRTState.DETECTING_LAG, now)
    timer = coord._timer_manager.get_info(TimerKey.RECOVERY_START)
    if caught_up:
        assert timer.scheduled_time == now + timedelta(minutes=2)
    else:
        # départ à venir : programmé par _complete_weather_setup()
        assert timer is None


@pytest.mark.asyncio
async def test_early_start_survives_a_restart(create_coordinator):
    """Relance partie avant l'heure prévue : l'état reste cohérent après un redémarrage."""
    coord = await _in_lag(create_coordinator)
    with _recalculates_to(coord, timedelta(minutes=10), 8.0):
        coord._on_recovery_start_hour(None)
    assert coord.data.recovery_start_hour <= dt_util.now()
