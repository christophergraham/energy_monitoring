# Setting it up on a different house: checklist

This project was built on one house (3-phase, Sigenergy battery, Huawei inverters, GloBird time-of-use
tariff, 18 smart plugs). This is the order that gets it working on yours, with what is general and what
is specific to that house. Work through it by hand, or give it to Claude as the plan
([BUILD_WITH_CLAUDE.md](BUILD_WITH_CLAUDE.md)).

Everything for your house goes in **one file**, `config/energy_monitoring.yaml` (copy the example). Never
edit the repo's `packages/`, `templates/`, `dashboards/` or `pyscript/` for your house: `git pull` would then
conflict with or undo it.

## 1. What's general and what's one house's

| Part | General? | If your house differs |
|---|---|---|
| Detector (`pyscript/appliance_detector.py`) | Yes | Nothing to change. Teach it your appliances on the Devices page |
| Phase maths (`energy_dashboard`) | Yes, generated from `meters:` and `plugs:` | Any number of phases; W or kW; signs in the config |
| Devices page (`appliance_discovery`, `devices` view) | Yes | Nothing |
| Energy dashboard layout (`setup_energy_dashboard.py`) | Yes | Nothing |
| Nest Hub screen | Mostly | Needs a battery. Other meters: `nest_hub.meters:`. Amber-style prices: `tariff: {type: live}`. Your appliances: `loads:` |
| `tariff_globird`, `bill_check`, `bill_check_alert` | No: GloBird ZEROHERO | Leave them out of `install.packages` (or write your own tariff package) |
| `grid_check` | No: two specific grid meters | Leave it out |
| Battery planner entities (`input_text.battery_plan_breakdown`, `input_number.battery_*`) | No: this house's own planner | Optional. Without them the Nest light assumes 14 / 2 / 2 kWh night / aircon / morning and a 10% reserve |

## 2. Before you start

- [ ] Home Assistant backup (Settings → System → Backups).
- [ ] HACS, and *Pyscript* with **Allow all imports** and **Access hass as a global variable** ticked.
- [ ] `configuration.yaml` has `homeassistant: packages: !include_dir_named packages`.
- [ ] On your computer: this repo, `pip install -r tools/requirements.txt`, `HA_URL` and `HA_TOKEN` set, and
      Home Assistant's config folder reachable (Samba share add-on) or the tools run on the HA machine.
- [ ] Your integrations installed and signed in: battery/inverter, smart plugs, weather
      ([INTEGRATIONS.md](INTEGRATIONS.md)).

## 3. Find your readings

For each, note the entity id, its unit (W or kW) and which way is positive. Developer tools → States, and
watch it while something changes.

- [ ] **Per-phase grid power**, one per phase. Needs to update every 5 s or faster ([METERS.md](METERS.md)).
      Switch on a kettle: the phase it's on should jump about 2 kW. Positive when buying?
- [ ] **House consumption** (what the house uses, not counting the battery charging).
- [ ] **Whole grid power, solar, battery power** (for the losses device and the Nest screen). Battery:
      positive when charging?
- [ ] **Battery level (%) and capacity** (sensor or a number in kWh).
- [ ] **Grid energy totals**: kWh bought and sold, only going up (for cost today).
- [ ] **Each smart plug**: power entity, energy entity, and which phase it's on (switch it on and watch the
      phases, or let `doctor.py --plugs` work it out from a day of history).

## 4. Write the config

- [ ] `phases:` and `meters:` with your entities and signs (`grid_phase_sign`, `grid_sign`, `battery_sign`).
- [ ] `plugs:` with `phase:` for each, `always_busy: true` for fridges and pumps, `abs: true` if it reads
      negative.
- [ ] `rename:` for the shared files' entities that are called something else in your house (weather,
      outside / inside temperature).
- [ ] `notify:` your phone (`mobile_app_<phone>`).
- [ ] `install:` where Home Assistant's config folder is, and the packages and views you want.

## 5. Check, then install

- [ ] `python tools/doctor.py config/energy_monitoring.yaml`: fix every FAIL. It checks entities exist,
      units, how fast the phase meters update, and whether grid + solar − battery ≈ house with your signs.
- [ ] `python tools/install.py config/energy_monitoring.yaml` (dry run), then `--apply`. Restart when told.
- [ ] Check: `sensor.phase_a_load` (+ b, c) adds up to the house reading; `sensor.appliance_unknown_now`
      updates every few seconds.

## 6. Teach it and set up the Energy dashboard

- [ ] Devices page → **Find a device**, one appliance at a time: Start, switch it on and off, Stop, name it.
- [ ] After an hour: `python tools/setup_energy_dashboard.py config/energy_monitoring.yaml --apply`.
- [ ] After a day: `python tools/doctor.py config/energy_monitoring.yaml --plugs` to confirm each plug's phase.

## 7. Optional: the Nest Hub screen

Needs a home battery. See [NEST_HUB.md](NEST_HUB.md).

- [ ] Not Sigenergy? Fill in `nest_hub.meters:` (entity, `sign`, `unit` for each).
- [ ] Live-price retailer (Amber)? `nest_hub.tariff: {type: live}` and the `live:` price sensors.
      Time-of-use? Your hours and prices in `nest_hub.tariff:`.
- [ ] `nest_hub.loads:` your appliances with kWh per run (80th percentile of a day from their plugs).
- [ ] Add `nest_hub`, `nest_hub_theme`, `weather_forecast` to `install.packages`, and the `nest` and
      `nest_night` views to `install.views`. Run `install.py --apply`, then `doctor.py`.
- [ ] Display user, trusted network for the Hub's IP, and the casting schedule (NEST_HUB.md steps 6–7).

## 8. Keeping it up to date

```bash
git pull
python tools/install.py config/energy_monitoring.yaml --apply
python tools/doctor.py  config/energy_monitoring.yaml
```

If `install.py` stops because a file or view was changed in Home Assistant, look with `--diff`, move the
change into the config, and re-run with `--force` (it backs up first).
