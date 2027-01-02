# SmartHRT Architecture Guide

**Technical architecture, design patterns, and thermal calculations**

## System Overview

SmartHRT is a Home Assistant custom integration built on the **DataUpdateCoordinator** pattern. It automates heating startup calculations using adaptive thermal modeling.

```
┌───────────────────────────────────────────────────┐
│         Home Assistant Core                       │
├───────────────────────────────────────────────────┤
│  ConfigEntry ──► SmartHRTCoordinator ◄── Services │
│                       │                           │
│     ┌─────────────────┼──────────────┐            │
│     ▼                 ▼              ▼            │
│  Weather Entity   Config Data    Temperature Data │
│                       │                           │
│  ┌────────────────────┴──────────────────┐        │
│  │  Entities (Sensors/Switches/Numbers)  │        │
│  │  - Predictions                        │        │
│  │  - Thermal coefficients               │        │
│  │  - Mode controls                      │        │
│  └───────────────────────────────────────┘        │
└───────────────────────────────────────────────────┘
```

## State Machine

SmartHRT uses a **6-state finite state machine** for the daily heating cycle:

```
(Re)start
    │
    ▼
INITIALIZING ─► (restores persisted state)

Evening (23:00)          Night              Morning           Wake-up (06:00)
      │                   │                    │                    │
      ▼                   ▼                    ▼                    ▼
   HEATING_ON ──► DETECTING_LAG ──► MONITORING ──► RECOVERY ──► HEATING_PROCESS
      ◄────────────────────────────────────────────────────────────────┘
```

### State Descriptions

| State               | Triggered By                      | Action                         | Transitions To         |
| ------------------- | --------------------------------- | ------------------------------ | ---------------------- |
| **INITIALIZING**    | Integration (re)start             | Restore persisted state        | Any (restoration)      |
| **HEATING_ON**      | Heating active                    | Monitor heating effect         | DETECTING_LAG, or RECOVERY if needed before the stop hour |
| **DETECTING_LAG**   | Heating stops                     | Detect thermal response delay  | MONITORING             |
| **MONITORING**      | Lag detected                      | Wait for calculated start time | RECOVERY or HEATING_ON |
| **RECOVERY**        | Heating starts at calculated time | Measure heating rate (RPth)    | HEATING_PROCESS        |
| **HEATING_PROCESS** | Recovery confirmed                | Finalize learning, reset       | HEATING_ON, or DETECTING_LAG at the stop hour |

## Thermal Model

SmartHRT models your home using **two key constants:**

### RCth - Cooling Constant

Measures how fast your room loses heat when heating is off.

**Newton's Law of Cooling:**
$$T(t) = T_{outside} + (T_{initial} - T_{outside}) \cdot e^{-t/RC_{th}}$$

**Interpretation:**

- High RCth = good insulation (heat loss is slow)
- Low RCth = poor insulation (heat loss is fast)

### RPth - Heating Constant

Measures how fast heating warms your room.

**Heating formula:**
$$T(t) = T_{outside} + RP_{th} - (T_{outside} + RP_{th} - T_{initial}) \cdot e^{-t/RC_{th}}$$

RPth is in °C: with the heating always on, the room would settle at $T_{outside} + RP_{th}$.

**Interpretation:**

- High RPth = fast heating (powerful system)
- Low RPth = slow heating (weak system)

### Recovery Duration

The room cools down, then heats up, with the same time constant. The duration $d$ that reaches the setpoint exactly at the target hour, $D$ hours from now, has an exact solution:

$$\Delta T_{missing} = T_{setpoint} - T_{outside} - (T_{now} - T_{outside}) \cdot e^{-D/RC_{th}}$$

$$d = -RC_{th} \cdot \ln\left(1 - \frac{\Delta T_{missing}}{RP_{th}}\right)$$

- $\Delta T_{missing} \le 0$: the room stays warm enough, no recovery
- $\Delta T_{missing} \ge RP_{th}$: the setpoint is out of reach, start as early as possible

## Wind Adaptation

Both RCth and RPth vary with wind speed using **linear interpolation:**

$$C(u) = C_{low} + (C_{high} - C_{low}) \cdot \frac{u - 10}{60 - 10}$$

Where:

- $u$ = average wind speed (km/h), limited to the 10–60 km/h range
- $C_{low}$, $C_{high}$ = coefficients at 10 and 60 km/h
- The system automatically learns both values

**Effect:**

- More wind → faster cooling → lower RCth → earlier heating start
- Calm conditions → slower cooling → higher RCth → later heating start

## Learning Process

### Phase 1: Detect Lag (Evening to Night)

After heating stops, monitor temperature drop to identify the thermal time constant.

The RCth measurement ends when the recovery starts, or earlier if the room warms up by 0.2 °C or stops cooling for 3 hours (sun, internal gains). It then uses the lowest temperature reached.

### Phase 2: Calculate Recovery Time (Night)

Use RCth and RPth to predict when to start heating.

### Phase 3: Measure Heating Rate (Morning)

During heating, measure actual heating speed to update RPth.

### Calibration Strategy

Uses **relaxation** for smooth learning:

$$C_{new} = \frac{C_{old} + r \cdot C_{measured}}{1 + r}$$

Where $r$ is the relaxation factor set by the user (default 2: two thirds of the correction is applied at each cycle). The correction is shared between $C_{low}$ and $C_{high}$ according to the wind of the cycle.

$r$ is reduced for small temperature changes: no learning below 0.2 °C, full learning from 1 °C.

## Data Model

### Core Configuration

```
- name: Name of the heating zone
- tsp: Target setpoint temperature (°C, 13–26)
- target_hour: When to reach target temperature
- recoverycalc_hour: When to turn off heating (default 23:00)
- sensor_interior_temperature: Room thermometer entity
- weather_entity: Weather source
```

### Learned Coefficients (Persistent)

```
- rcth: Cooling constant (1–200 hours)
- rcth_lw: Cooling constant at low wind
- rcth_hw: Cooling constant at high wind
- rpth: Heating constant (1–200 hours)
- rpth_lw: Heating constant at low wind
- rpth_hw: Heating constant at high wind
- relaxation_factor: Learning rate factor (0.1–10)
- stop_lag_duration: Measured temperature lag after heating stops (hours)
```

### Calculated Values (Real-time)

```
- recovery_start_hour: When to start heating (datetime)
- recovery_duration_hours: How long heating will run (hours)
- interior_temp: Current room temperature (°C)
- exterior_temp: Outside temperature (°C)
- wind_speed: Current wind speed (m/s)
- wind_speed_avg: 4h average wind speed (m/s)
```

## Entity Platform Distribution

### Sensors (Read-only data)

- Interior/exterior temperatures
- Recovery predictions
- Status information

### Numbers (Adjustable coefficients)

- RCth and RPth for manual tuning
- Temperature lag threshold
- Learning rate

### Switches (Mode controls)

- Enable/disable learning
- Manual mode overrides

### Times (User preferences)

- Target hour (wake-up time)
- Heating stop hour

## Services

See [SERVICES.md](SERVICES.md) for the full services reference.

Registered services: `start_heating_cycle`, `stop_heating`, `start_recovery`, `end_recovery`, `get_state`, `force_monitoring`, `reset_learning`, `trigger_calculation`.

## Persistence

**Storage:** Home Assistant's built-in data store (not YAML)

**Persisted Data:**

- RCth and RPth coefficients
- Wind adjustment factors
- Temperature lag measurements
- Learning rate and decay

**Update Frequency:**

- Every morning after recovery phase
- Smooth exponential updates (not instant)

## Wind Speed Integration

Wind data comes from the weather entity (3-hour forecast window). SmartHRT automatically:

1. Reads current/forecasted wind speed
2. Interpolates thermal coefficients
3. Recalculates recovery time if wind changes significantly

## Validation & Safety

The system includes bounds checking:

- RCth: 1-200 hours (invalid values reset to defaults)
- RPth: 0.1-50 hours
- Temperature lag: 0-120 minutes
- Recovery time: Never less than 5 minutes, max 12 hours

Out-of-bounds values trigger warnings but don't crash the system.

---
