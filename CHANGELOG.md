# Changelog

The detector was built and tested live over a few days in November 2026. Each step was a response to a real
mistake in the house. See docs/LEARNINGS.md for why.

## 2026-12-26: plug fallback - a device keeps its name when its plug drops off WiFi
- **`fallback: true`** on a plug (optional **`fallback_watts`**): the pool heat pump's Sonoff went "unavailable"
  while the heat pump kept running, so its 2.9 kW landed in phase A as an "unknown, heater-type" load and
  House untracked jumped by 2.9 kW. While a fallback plug is offline the detector now puts the matching unexplained
  load on its phase (within 30% of its last running watts, starting around or after the plug dropped, and any
  later one as the device cycles) down to the device. It shows as `sensor.<plug>_fallback`, "<name> (plug offline)",
  with `detected: true`, so Phase X untracked takes it off, and the House untracked template subtracts it too.
  It reads 0 W while the plug is reporting, so nothing is counted twice.
- Those runs are left out of "Unrecognised loads on" and never become discovery candidates (new engine hook
  `Library.claimed`; nothing changes when no plug has `fallback`).

## 2026-12-26: free kWh over the daily cap priced from the bill; weather falls back to the forecast
- **`tariff.free_over_cap_price`** (new, default 0.31): free-window kWh over `free_cap_kwh` were counted at the
  shoulder price (55c). GloBird's bill for 25 Dec 2026 (54.96 kWh in 11am-2pm, $1.81 usage) puts the overflow at
  about 31c, so "Cost today" was ~$1 high on a day over the cap. Leave the key out to keep the shoulder price.
- **Bill check** (`bill_check.yaml`): the meter estimate counts the overflow at 31c too.
- **Nest Hub weather tile**: when the outdoor temperature sensor is offline it shows the weather entity's
  temperature in grey (and leaves out the warming/cooling trend) instead of "offline".

## 2026-12-22: the Nest light counts solar still to come
- While the battery is charging, the light counts half the current charge rate still to come: until free
  power starts in the morning, and until 5pm in the afternoon (as live-price mode already did). A sunny
  morning with a low battery no longer shows CAUTION when the battery will be well up by 11am.

## 2026-12-21 (late): the Nest light counts battery losses on the appliances too
- **Fix:** the spare battery was compared with the appliances' kWh at face value, while the house's own
  overnight use already had the 0.8 charge/discharge allowance. Spare now counts in appliance kWh, so GO
  was about 20% too generous before.
- **GO means all the loads fit together** (it was: the biggest one fits, while saying "all of these").
  CAUTION when only some fit; the ✓/✗ list still marks each load on its own.
- `install.py`: an update that changes only views no longer fails creating its backup.

## 2026-12-21 (night): other inverters, live prices (Amber), a new-house checklist
- **Nest Hub screen with other meters:** `nest_hub.meters:` names the screen's grid, solar, house and battery
  readings, each with a `sign` and `unit` (W or kW), the battery level and capacity (a sensor or a number)
  and the grid energy totals. The generator converts them, so a Huawei-style "positive = exporting" grid or
  a meter in W shows correctly. `doctor.py` checks they exist, are in the stated unit, and add up.
- **Live-price tariffs:** `nest_hub.tariff: {type: live}` for Amber and similar. GO when the price is at
  or below `cheap_below`; the battery only has to last until the forecast's next cheap interval (counting
  half the current solar charging until 4pm); the price dot shows the actual price; alerts for price
  spikes and for exporting costing money; cost today from each 5 minutes' kWh × that 5 minutes' price.
  Tested against a live Amber feed.
- **docs/NEW_HOUSE.md:** setting it up on a different house, step by step, with what's general and what was
  specific to the original house.
- The Nest screen's need for a home battery is now stated up front.
- Fixed: "lasts to 11am" and the free-hours test in paid kWh were written in rather than taken from the
  tariff.
- README title in plain words; NILM explained below it.

## 2026-12-21 (evening): your house in the config only; installer and checker
- **Split:** everything per-house now lives in `config/energy_monitoring.yaml` (git-ignored): a global
  `rename:` applied to every installed file and view, `notify:`, `nest_hub.extra_alerts` (your own alert
  lines), and `install:` (where Home Assistant's config is, which packages and views). The repo's packages,
  dashboards and templates are shared code and example output, so `git pull` no longer clashes with your
  changes.
- **`tools/install.py`:** builds everything from the config and installs it. Dry run by default; backs up
  whatever it replaces; records what it wrote and refuses to overwrite a file or dashboard view edited in Home
  Assistant since (unless `--force`); asks Home Assistant to check the configuration and puts everything back
  if it's invalid; reloads, or says when a restart is needed.
- **`tools/doctor.py`:** checks a setup without changing anything: config, every entity exists and is in W/kW,
  how often the per-phase meters update, whether the grid / solar / battery / house signs add up, each plug's
  phase from history (`--plugs`), whether the installed files and the running detector match the repo, and
  the Nest Hub prerequisites.
- **`tools/build.py`:** the build both use; `--examples` refreshes the repo's example output. The generators
  now write to `build/` by default, never to the repo's files.
- **Checks on every push** now include a full install round trip into an empty folder (install, nothing to
  do the second time, refuse a hand edit, back up and overwrite with `--force`).

## 2026-12-21 (later): configurable Nest Hub screen, checks on every push
- **Nest Hub screen from the config:** a `nest_hub:` section (loads, tariff hours and prices, super export,
  daily credit, entity renames) and `tools/generate_nest_hub.py`, which fills `templates/` to produce the
  view and the sensors package. Defaults reproduce the previous screen exactly.
- **What the screen needed but wasn't shipped:** `weather_forecast.yaml` (daily forecast sensor) and
  `bill_check_alert.yaml` (bill-mismatch alert).
- **Night view properly dark:** black backgrounds and 60% brightness (the cards' own colours had overridden
  the night theme).
- **Devices page:** shows when each detected device came on, and ⚠ when it's running longer than usual.
- **Example library:** a long-running pool pump.
- **Install notes:** what's needed, and the two routes (by hand, with Claude), in the README and
  docs/NEST_HUB.md.
- **Notifications:** the phone to tell when a watched mystery device switches on is a config setting
  (`notify:`, default `notify.notify`), not written into the detector.
- **docs/INTEGRATIONS.md:** every integration the project reads from, what it gives, whether it's needed,
  and how to install and set it up, by hand and with Claude.
- **`tests/check_repo.py` on every push** (GitHub Actions): everything compiles, generated files match their
  generators, the engine detects a simulated kettle, YAML parses.

## 2026-12-21: detector fixes, bill check trickle, Nest Hub screen
- **Detector v37–v41** (below): fake pulses from lagging plugs, run-length gating, a guard that the devices
  shown always add up to the phase, long-running devices (pool pump).
- **Bill check:** the meter estimate includes the small "trickle" the retailer's meter records while the
  house isn't exporting in paid hours. About 5.6 W of steady draw plus about 0.5% of the power flowing
  between phases (Σ|phase| − |Σphase|)/2, from 5-minute statistics. Back-tested leave-one-out; the mismatch
  threshold is 15c.
- **Google Nest Hub screen** (new, docs/NEST_HUB.md): traffic light for running the washer, dryer and
  dishwasher (STOP only when the battery will run out), solar, battery and grid with the price you pay or
  are paid, alerts, "offline" in place of dead sensors, and a dimmed night view. `tools/setup_nest_hub.py`
  adds the views.

## 2026-11-29: reusable base
- One config file (`config/energy_monitoring.yaml`) drives the detector, the generated Energy-dashboard
  package (`tools/generate.py`), the Energy dashboard layout (`tools/setup_energy_dashboard.py`) and the
  history tools. Any number of phases is supported (single-phase: `phases: [a]`).
- Tools take dates and config instead of hard-coded values: `backfill/fetch_phases.py`, `fetch_days.py`,
  `replay.py`, `rewrite.py`, `replay/story.py`, `replay/regression.py`.
- Docs: install steps, meters (docs/METERS.md), Energy dashboard setup, licence, diagrams.

## Detector history
| Version | Change | Why |
|---|---|---|
| v1–v20 | Greedy step matcher, history scan, Find a device, Devices page | First working version; the history scan and Find let you name devices yourself |
| v21–v28 | Group devices (toaster + air fryer), recency bonus, 10% settle, refit, dmax caps, fast "unknown now" publishing | Air fryer misread as toaster, microwave, coffee machine; background briefly absorbing devices |
| v29 | **Sequence decoder (beam search)**: 10 hypotheses, everything must add up | "Background takes the air fryer, then it reappears": greedy matching was too fragile |
| v30 | Thermostat rhythm, run-length plausibility, variable-power devices (microwave defrost), combined events, settled-reading reconciliation | Microwave defrost during air frying confused it; devices stuck on or dropped early |
| v31 | Fast pulse path on raw readings (2–12 s bursts) | Defrost pulses and quick runs were invisible at 5 s |
| v32 | Compressor surge for fridges and freezers | Downstairs fridge cycles landing in background |
| v33–v34 | **Fingerprint classifier** (kNN) + "Check recent detections" + taught examples | Rules alone couldn't learn your devices; one-tap answers become training data |
| v35 | Burst + light devices (garage door); steady-burst test to reject sensor glitches | Garage door motor runs are a single meter reading; the light confirms them |
| v36 | Reads `/config/energy_monitoring.yaml`; any number of phases | Reusable for other homes |
| v37 | **Pulse veto**: a short pulse is ignored when a smart plug on the same phase changed by about its size at the same moment (plugs polled every 5 s) | A dryer cycling 90 ↔ 480 W, with its plug reading lagging, was read as microwave pulses |
| v38 | **Run-length gating** for short, regular appliances: past their usual run length the load is handed to another device with the same watts, or becomes an unknown | A 2,164 W sandwich maker on for minutes was shown as the hot water dispenser |
| v39 | Background floor (never below 30 W in one step) and a costly "drift" option that takes an unexplained drop off unknowns and background, never off a running device | Running devices silently switched off to explain a drop |
| v40 | **Adds-up guard** outside the engine: if the devices shown differ from the phase reading for 45 s, log why and force a reconcile | The page showed a kettle on at 2.3 kW while the phase read 460 W |
| v41 | **Long-running devices** (`long: true`, e.g. a pool pump): no 4-hour cap, and stopping early in a run is costly, so a similar-sized load switching off isn't taken for the pump | A variable-speed pool pump (780–920 W, 6 h runs) was dropped after about an hour. Replay: 185 → 342 of 360 minutes tracked |
