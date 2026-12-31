"""Sonde absente au démarrage, coefficients saisis à la main."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.SmartHRT.const import TimerKey
from custom_components.SmartHRT.coordinator import SmartHRTState


async def _monitoring(create_coordinator):
    return await create_coordinator(
        initial_state=SmartHRTState.MONITORING,
        smartheating_mode=True,
        interior_temp=20.0,
        exterior_temp=5.0,
    )


@pytest.mark.asyncio
async def test_missing_probe_keeps_the_known_start(create_coordinator):
    """Au redémarrage, l'heure connue est gardée puis recalculée à la première mesure."""
    coord = await _monitoring(create_coordinator)
    data = coord.data
    start = dt_util.now() + timedelta(hours=4)
    data.target_hour = (start + timedelta(hours=2)).time().replace(microsecond=0)
    data.recovery_start_hour, data.interior_temp = start, None
    coord.calculate_recovery_time()
    assert data.recovery_start_hour == start
    assert data.recovery_duration_hours == pytest.approx(2, abs=0.02)

    event = SimpleNamespace(
        data={
            "new_state": SimpleNamespace(
                state="19.5",
                entity_id=coord._interior_temp_sensor_id,
                last_updated=dt_util.utcnow(),
            )
        }
    )
    with (
        patch.object(coord, "_get_sensor_unit", return_value="°C"),
        patch.object(coord, "_on_recovery_update_hour") as update,
    ):
        coord._on_sensor_state_change(event)
        coord._on_sensor_state_change(event)
    assert data.interior_temp == 19.5
    update.assert_called_once()


@pytest.mark.asyncio
async def test_missing_probe_in_lag_reschedules_when_back(create_coordinator):
    coord = await _monitoring(create_coordinator)
    coord.force_state(SmartHRTState.DETECTING_LAG)
    coord._on_interior_temp_back()
    if coord.data.recovery_start_hour > dt_util.now():
        timer = coord._timer_manager.get_info(TimerKey.RECOVERY_START)
        assert timer.scheduled_time == coord.data.recovery_start_hour


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["rcth", "rcth_lw", "rcth_hw", "rpth", "rpth_lw", "rpth_hw"])  # fmt: skip
async def test_values_set_by_hand_are_saved(create_coordinator, name):
    coord = await _monitoring(create_coordinator)
    with patch.object(coord, "_create_tracked_task") as save:
        getattr(coord, f"set_{name}")(33.0)
    save.assert_called_once()
    save.call_args.args[0].close()
