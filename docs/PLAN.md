# Plan: building per-device energy monitoring in another home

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

## Phase 1: Energy dashboard skeleton

- [ ] Create `packages/energy_dashboard.yaml` adapted to your entities:
  - `sensor.phase_x_load` (grid phase + share of solar/battery), with an integration to kWh.
  - `sensor.phase_x_unmetered` = load − plugs on that phase.
  - `sensor.phase_x_untracked` = unmetered − detected devices (template summing sensors with
    `detected: true` and `phase: X`).
  - Battery and inverter losses = grid + solar − battery − consumption, floored at 0, as its own device.
- [ ] Energy dashboard: phases as top-level devices, with plugs and detected devices nested
  (`included_in_stat`), and losses at the top level.
- [ ] Check every hour: home total − (phases + losses) ≈ 0. Grey "untracked consumption" means a
  bookkeeping bug.

## Phase 2: Detector

- [ ] Install pyscript (HACS). Copy `pyscript/appliance_detector.py`.
- [ ] Edit `SRC`, `QSRC` (reactive power, optional), `METERED_NAMES`, `HOUSE`/`HPH` and `SEED_DEVICES`
  for your home. Start with *no* seed devices, or only ones you've measured.
- [ ] Add `packages/appliance_discovery.yaml` and the **Devices** view (`dashboards/lovelace-test.json`,
  view `devices`):
  - Now by phase.
  - Find a device (Start, switch it on and off, Stop, name it).
  - Check recent detections.
  - Discovered, not named yet.
  - History scan.
- [ ] Walk the house with **Find a device**, one appliance at a time. Each one becomes a device and a
  taught fingerprint.
- [ ] For each device, choose its archetype if it isn't a plain fixed-level load (see LEARNINGS.md):
  - `group` (look-alikes that overlap);
  - `var` (variable power, e.g. microwave defrost: `appliance_set var_lo/var_hi`);
  - compressor surge (names containing fridge or freezer);
  - `burst` + `light` (garage door).

## Phase 3: Test loop (repeat whenever detection is wrong)

1. Note the time window where it went wrong and what really happened.
2. `tools/replay/t3.py <engine> '<start>'` replays that window (5 s ticks).
   `tools/replay/tp.py` replays every raw reading (short pulses).
3. Change the engine and replay until the story is right.
4. Run the regression (`t3.py ... reg`): device kWh and unknown kWh must not get worse elsewhere.
5. Deploy. Before reloading pyscript, check that no scan or find is running.

## Phase 4: History

- [ ] `tools/backfill/fetch_phases.py`, then `replay34.py`, then `rewrite34.py dry`, then `go`, to
  rewrite the last few days with the current detector.
- [ ] Afterwards, check there are no negative hours and that grey stays under 0.3 kWh/h.

## Phase 5: Use it

- Weekly report per device (kWh, cost, changes).
- Shift flexible loads into cheap windows (watch tariff caps).
- Hunt always-on load per phase; it costs every hour.
- Alerts for unusual patterns (fridge duty cycle up, unknown night-time loads).

## Hardware upgrades, in order of value

1. A per-phase CT meter at 1 s (e.g. Shelly Pro 3EM).
2. Smart plugs on devices the detector confuses.
3. Reactive power per phase (it separates heaters from motors and electronics).
