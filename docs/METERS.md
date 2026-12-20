# Meters: what you need and how this house is set up

Device detection is only as good as the per-phase reading it watches. This page lists what the
detector needs, how this house provides it, and what to use if your hardware is different.

## What the detector needs

| Need | Why | Minimum |
|---|---|---|
| **Grid power per phase** (or whole-house power on a single-phase supply) | Every device switching on or off shows up as a step here | updates every 5 s or faster; 1–2 s is better |
| **Whole-house consumption** | Splits what solar and battery supply across the phases, so the phases add up to the house | the same speed or faster |
| **Smart plugs** (optional, but each one helps) | Measured devices are taken out of the guessing | any |
| Reactive power per phase (optional) | Tells heaters (≈0 var) from motors and electronics | every 5 s |
| Solar, battery and whole-grid power (optional) | The *battery & inverter losses* device, so "untracked" isn't inflated | any |

Phase load = grid on that phase + (house − Σ grid phases) / number of phases. This assumes solar and battery feed
all phases equally, which is true for three-phase hybrid inverters. If yours is single-phase on one phase of a
three-phase supply, put the solar/battery share on that phase instead (edit the generated template).

## This house

| Role | Entity | Integration | Notes |
|---|---|---|---|
| Grid per phase | `sensor.sigen_plant_grid_phase_{a,b,c}_active_power` (kW) | [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus) (HACS, local Modbus TCP) | the key signal |
| Reactive per phase | `sensor.sigen_plant_grid_phase_{a,b,c}_reactive_power` (kvar) | Sigenergy ESS | disabled by default: enable the entities |
| House consumption | `sensor.sigen_plant_consumed_power` (kW) | Sigenergy ESS | |
| Battery power | `sensor.sigen_plant_battery_power` (kW, + = charging) | Sigenergy ESS | |
| Whole grid + vote meter | `sensor.power_meter_active_power`, `sensor.power_meter_phase_{a,b,c}_active_power` (W, + = exporting) | [Huawei Solar](https://github.com/wlcrs/huawei_solar) (DTSU666-H meter) | about 30 s through two inverters: too slow for detection, fine for totals and the history-scan phase vote |
| Solar | `sensor.inverter_active_power` | Huawei Solar | |
| Plugs | 18 Tuya/Sonoff/Shelly plugs | various | see `config/energy_monitoring.example.yaml` |

Installing and setting up these integrations (Modbus TCP, fixed IPs, scan interval, which entities to
enable): see [INTEGRATIONS.md](INTEGRATIONS.md).

**Speeding up the Sigen:** go to Settings → Devices & services → Sigenergy ESS → Configure, choose the
*Sigen Plant*, and set **scan interval** to `2` seconds (default 5). Watch the log for Modbus errors
afterwards, because other Modbus clients share the same connection. With 2 s polling the fast pulse
path catches 2–12 s bursts (microwave defrost, coffee machine, garage door). The main 5 s decoder stays
as it is: running it on 2 s data made it worse, because the phase sum mixes sensors caught mid-update.

**Huawei Solar** has no polling option. It reads both inverters over one connection, about every 30 s.

## Other setups

| You have | Use as |
|---|---|
| A 3-phase CT meter (Shelly Pro 3EM, Emporia, IoTaWatt, Fronius/SolarEdge/GoodWe smart meter with fast local polling) | `grid_phase_power`. Best case: a 1 s per-phase reading taken directly, not built from several sensors. |
| A single-phase supply | `phases: [a]`, with `house_power` the fast house or grid reading |
| A battery or inverter integration with per-phase grid power at 5 s or faster | `grid_phase_power` + `house_power` |
| Only a cloud integration (updates every minute or slower) | Plugs and the Energy dashboard still work, but device detection won't. Add a local CT meter. |

Check signs: set `grid_phase_sign` / `grid_sign` / `battery_sign` so that positive means
*buying* or *charging*. A wrong sign shows up immediately as phase loads that go negative or
double when the sun comes out.
