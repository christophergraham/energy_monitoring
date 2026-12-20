# Plan: building per-device energy monitoring in another home

Building it with Claude? Do the setup in [BUILD_WITH_CLAUDE.md](BUILD_WITH_CLAUDE.md) first; it shows what to say at each phase below.

Each phase ends with something that works on its own, and you can stop after any phase.

## Phase 0: Inventory (about 1 hour)

- [ ] **Meters available, and how fast they update:**
  - battery/inverter grid meter (per phase?);
  - whole-house consumption;
  - solar;
  - smart plugs.

  Note each one's entity id and update interval. 5 s or faster per phase is the minimum for device
  detection.
- [ ] **Supply:** single or three phase. If three-phase, know which phase each plug and circuit is on
  (switch a known load on and watch the phase readings).
- [ ] **Tariff:** free or cheap windows, caps, and feed-in. This is what turns the data into savings.
- [ ] **Device list:** for each device, its wattage, how long it runs, and whether it's plugged in or
  hard-wired.

## Phase 1: Config and phase maths

- [ ] Copy `config/energy_monitoring.example.yaml` to `config/energy_monitoring.yaml`, and fill in:
  - your phases;
  - your house and per-phase grid sensors, and their signs;
  - each plug with its phase and kWh sensor.
- [ ] Run `python tools/doctor.py <config>` (entities, units, update speed, signs), then
  `python tools/install.py <config> --apply`, and restart when it says so. You get:
  - `sensor.phase_x_load` (grid phase + a share of solar/battery), plus kWh;
  - `sensor.phase_x_unmetered` = load − plugs on that phase;
  - `sensor.phase_x_untracked` = unmetered − detected devices (anything with `detected: true` and `phase: X`);
  - battery & inverter losses = grid + solar − battery − house, as its own device.
- [ ] Check that phase A + B + C ≈ house, in sun and at night. A wrong sign shows up straight away.
- [ ] Energy dashboard: `python tools/setup_energy_dashboard.py <config> --apply`. This puts phases at the
  top level, plugs and detected devices under their phase, and losses at the top level.
- [ ] Check every hour: home total − (phases + losses) ≈ 0. Grey "untracked consumption" means a
  bookkeeping bug.

## Phase 2: Detector

- [ ] Install pyscript (HACS) with *Allow all imports* and *hass as a global variable*. Copy
  `pyscript/appliance_detector.py` to `/config/pyscript/`. It reads `/config/energy_monitoring.yaml`, so
  there's nothing to edit in the code.
- [ ] Add `packages/appliance_discovery.yaml` and the Devices view (`dashboards/devices_view.yaml`):
  - Now by phase.
  - Find a device (Start, switch it on and off, Stop, name it).
  - Check recent detections.
  - Discovered, not named yet.
  - History scan.
- [ ] Walk the house with **Find a device**, one appliance at a time. Each one becomes a device and a taught
  fingerprint.
- [ ] Give special device types their settings with the `pyscript.appliance_set` service (see LEARNINGS.md):
  - `group`: look-alikes that can run together;
  - `var_lo`/`var_hi`: variable power, e.g. microwave defrost;
  - `burst_lo`/`burst_hi` + `light_lo`/`light_hi`: garage door;
  - `levels`: power levels in W ("800,900"), for a device whose power wanders between a few levels;
  - `long: true`: runs for hours (pool pump, filtration): no 4-hour cap, and stopping early is unlikely;
  - compressor surge is automatic for names containing fridge or freezer.
- [ ] Put each named device in the Energy dashboard under its phase (`tools/setup_energy_dashboard.py`).
  A detected device that isn't listed there still shows as that phase's "untracked".

## Phase 3: Test loop (repeat whenever detection is wrong)

1. Note the time window where it went wrong and what really happened.
2. Run `python tools/replay/story.py --phase b --start ... --end ...` to see every decision, short pulse and
   fingerprint vote for that window, exactly as the live detector makes them.
3. Change the engine (between the `ENGINE` markers) and replay until the story is right.
4. `fetch_phases.py` for a few days, then `tools/replay/regression.py --old <previous version>`: device kWh
   and unknown kWh must not get worse elsewhere.
5. Deploy. Before reloading pyscript, check that no scan or find is running.

## Phase 4: History

- [ ] Run `tools/backfill/fetch_phases.py --start ...`, then `replay.py`, then `rewrite.py` (dry run), then
  `rewrite.py --apply`, to rewrite the last few days with the current detector. For days before the
  per-phase sensors existed: `fetch_days.py` + `replay.py --house-from ...` (needs `vote_phase_power`).
- [ ] Afterwards, check there are no negative hours and that grey stays under 0.3 kWh/h.

## Phase 5: Use it

- Weekly report per device (kWh, cost, changes).
- Shift flexible loads into cheap windows (watch tariff caps).
- Hunt always-on load per phase; it costs every hour.
- Alerts for unusual patterns (fridge duty cycle up, unknown night-time loads).
- Optional: a **Google Nest Hub screen** in the kitchen that says whether the washer, dryer or dishwasher
  can run now without buying expensive power later ([NEST_HUB.md](NEST_HUB.md)):
  - [ ] Add `nest_hub:` to the config (loads with kWh per run, tariff, extra alerts), `rename:` for your entities.
  - [ ] Add the Nest packages and views to `install:`, run `tools/install.py --apply`, restart, `tools/doctor.py`.
  - [ ] Check every state fits at 1024 × 600, then set up login-free access and the day/night cast schedule.

## Hardware upgrades, in order of value

1. A per-phase CT meter at 1 s (e.g. Shelly Pro 3EM).
2. Smart plugs on devices the detector confuses.
3. Reactive power per phase (it separates heaters from motors and electronics).
