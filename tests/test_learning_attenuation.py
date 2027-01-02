"""Apprentissage atténué selon la variation de température mesurée."""

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.SmartHRT.coordinator import SmartHRTState
from custom_components.SmartHRT.core.thermal import ThermalSolver


@pytest.mark.parametrize(
    ("delta", "weight"),
    [(-1, 0), (0, 0), (0.2, 0), (0.6, 0.5), (1.0, 1), (3, 1)],
)
def test_learning_weight(delta, weight):
    """Rien sous 0,2 °C ou dans le mauvais sens, tout au-delà de 1 °C."""
    assert ThermalSolver().learning_weight(delta) == pytest.approx(weight)


async def _recovery(create_coordinator, start, end, minutes):
    coord = await create_coordinator(
        initial_state=SmartHRTState.HEATING_PROCESS,
        smartheating_mode=True,
        interior_temp=end,
        exterior_temp=8.0,
    )
    data = coord.data
    data.recovery_adaptive_mode = True
    data.time_recovery_end = dt_util.now()
    data.time_recovery_start = data.time_recovery_end - timedelta(minutes=minutes)
    data.temp_recovery_start, data.temp_recovery_end = start, end
    data.text_recovery_start = data.text_recovery_end = 8.0
    before = (data.rpth, data.rpth_lw, data.rpth_hw)
    coord.calculate_rpth_at_recovery_end()
    return before, (data.rpth, data.rpth_lw, data.rpth_hw)


@pytest.mark.asyncio
@pytest.mark.parametrize(("start", "end"), [(21.8, 21.7), (21.0, 21.2)])
async def test_no_rpth_without_a_real_rise(create_coordinator, start, end):
    """Relance arrêtée avant que la pièce ne monte : RPth inchangé."""
    before, after = await _recovery(create_coordinator, start, end, 20)
    assert after == before


@pytest.mark.asyncio
async def test_small_rise_learns_less_than_a_full_one(create_coordinator):
    """À même valeur mesurée, le poids réduit le pas d'apprentissage."""
    before, after = await _recovery(create_coordinator, 19.0, 21.0, 180)
    assert after != before
    solver = ThermalSolver()

    def step(weight):
        return solver.update_coefficients(
            "rpth", 50, 50, 50, 40, 30, relaxation_factor=2, weight=weight
        ).coef_main

    assert 40 < step(1) < step(0.5) < step(0) == 50


@pytest.mark.asyncio
@pytest.mark.parametrize(("start", "learns"), [(19.9, False), (18.0, True)])
async def test_rcth_needs_a_real_drop(create_coordinator, start, learns):
    """Baisse de 0,1 °C : RCth inchangé. Baisse de 2 °C : RCth appris."""
    coord = await create_coordinator(
        initial_state=SmartHRTState.MONITORING,
        smartheating_mode=True,
        interior_temp=start,
        exterior_temp=8.0,
    )
    data = coord.data
    data.recovery_adaptive_mode = True
    data.time_recovery_start = dt_util.now()
    data.time_recovery_calc = data.time_recovery_start - timedelta(hours=7)
    data.temp_recovery_calc, data.temp_recovery_start = 20.0, start
    data.text_recovery_calc = data.text_recovery_start = 8.0
    before = data.rcth
    coord.calculate_rcth_at_recovery_start()
    assert (data.rcth != before) is learns


@pytest.mark.parametrize(("wind", "reference"), [(0, 10), (90, 60)])
def test_wind_outside_the_bounds_learns_like_the_bound(wind, reference):
    """Vent très faible ou tempête : même apprentissage qu'à la borne, jamais à contresens."""

    def learn(wind_kmh):
        result = ThermalSolver().update_coefficients(
            "rcth", 50, 40, 45, 55, wind_kmh, relaxation_factor=2
        )
        return result.coef_lw, result.coef_hw

    assert learn(wind) == learn(reference)
    assert learn(wind)[0] >= 50
    assert learn(wind)[1] >= 40
