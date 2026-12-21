---
name: home-energy-nilm
description: Build or improve per-device energy detection and an accurate Energy dashboard in Home Assistant from battery/inverter meters and smart plugs.
---

# Home energy device detection in Home Assistant

Use this skill when someone wants to know which devices are using their electricity in Home Assistant
without buying a whole-house monitor, or when an existing setup misattributes devices, shows grey
"untracked consumption", or lumps everything into one "other".

Reference implementation: this repo (`pyscript/appliance_detector.py`, `packages/energy_dashboard.yaml`,
`packages/appliance_discovery.yaml`, `tools/`). Read `docs/LEARNINGS.md` before changing detection logic.

## Setup (once)

Follow docs/BUILD_WITH_CLAUDE.md:
- The HA config share (Samba add-on) and a working folder are connected in Claude.
- A long-lived token is in `token.txt` in the working folder. Read it from the file and never print it.
- Reach HA from the user's computer at `http://homeassistant.local:8123`, using the REST and websocket APIs.

## Ground rules

- Never display, paste or commit the HA token or other secrets. Use env vars or `!secret`.
- Don't edit `.storage` while HA runs. Use the websocket and REST APIs instead (`lovelace/config/save`,
  `energy/save_prefs`, `recorder/import_statistics`, `recorder/adjust_sum_statistics`).
- Before reloading pyscript, check that no long job (history scan or find) is running.
- The user runs HA updates and restarts. Ask before deleting integrations, automations or add-ons.
- Build features the user can run themselves (page buttons), rather than doing the analysis for them.
- If something is broken, say so on the dashboard. Don't silently fall back.

## Workflow

1. **Inventory** (check integrations against `docs/INTEGRATIONS.md` first; tell the user which sign-ins and
   device settings are theirs to do, and never ask for passwords in the chat):
   - meters and their update rates;
   - supply phases;
   - which plug and circuit is on which phase (verify by switching a known load);
   - tariff and its cheap or free windows.
2. **Config + phase maths:** describe the house in `config/energy_monitoring.yaml` (from
   `config/energy_monitoring.example.yaml`): meters and plugs, `rename:` for entities that differ, `notify:`,
   and `install:` (HA config folder, packages, views). Run `tools/doctor.py` until it's clean, then
   `tools/install.py` (dry run, then `--apply`: it backs up, checks the config, rolls back if invalid). The
   phase-maths package it installs provides:
   - load per phase;
   - unmetered = load − plugs;
   - untracked = unmetered − detected devices (dynamic template on `detected: true` and `phase`);
   - battery and inverter losses as a top-level device.

   Check: home total − (phases + losses) ≈ 0 every hour.
3. **Detector** (pyscript): beam-search sequence decoder with device archetypes:
   - fixed level;
   - group;
   - thermostat rhythm;
   - variable power;
   - compressor surge;
   - burst + light;
   - short pulse;
   - long runner (`long: true`: pool pump, filtration; hours-long runs, power drifts between levels).

   Add a fingerprint kNN vote, and a review list where the user confirms or corrects uncertain runs.
4. **Teach:** use Find a device for each appliance, and seed fingerprints only from runs the user
   confirmed.
5. **Test loop:** for every reported mistake:
   1. Replay the exact window offline (`tools/replay/story.py`).
   2. Fix the engine.
   3. Re-run the regression (`tools/replay/regression.py`).
   4. Deploy.
   5. Watch it live while the user switches the device.
6. **History:** `tools/backfill/fetch_phases.py`, `replay.py`, `rewrite.py` (dry run), `rewrite.py --apply`,
   then verify there are no negative hours and grey stays small. Set up the Energy dashboard with
   `tools/setup_energy_dashboard.py`.
7. **Value:** load shifting into cheap windows, always-on hunting, a weekly report, alerts.
8. **Optional, Nest Hub screen** (`docs/NEST_HUB.md`): fill in the config's `nest_hub:` section (loads with
   kWh per run from each plug's history, the user's tariff, `extra_alerts`, and the top-level `rename:` for
   every entity that differs), add `nest_hub`, `nest_hub_theme`, `weather_forecast` (and `bill_check*` if
   used) to `install.packages` and the `nest` / `nest_night` views to `install.views`, run
   `tools/install.py --apply`, restart, `tools/doctor.py`, then set up login-free access (trusted network
   for the Hub's IP, a non-admin display user) and the day/night cast schedule.
   **Everything per-house goes in the config.** Never edit the repo's packages, templates or dashboards for
   one house (a `git pull` would conflict or undo it), and never hand-edit installed files or views:
   `install.py` stops on local edits. Updating = `git pull`, `install.py`, `doctor.py`.
   Not Sigenergy: describe the screen's meters in `nest_hub.meters:` (entity, `sign`, `unit`); `doctor.py`
   checks they add up. Live-price retailer (Amber): `tariff: {type: live}` with the `live:` price sensors.
   The screen needs a home battery. For a house unlike the original, follow `docs/NEW_HOUSE.md`.
   Check every state fits at 1024 × 600
   before casting. Keep the wording plain (no "spare" or "headroom"), and STOP only when the battery
   will run out. Refresh the Hub with `media_player.turn_off`, never `cast.show_lovelace_view`.

## Pitfalls (see LEARNINGS.md)

- One-reading glitches from derived phase signals. A real burst holds steady; a glitch decays.
- Greedy matching, letting the background absorb a running device, and ignoring time or rhythm all
  make detection fragile.
- A variable-power device can become a sink that absorbs other loads. Bound it.
- A smart plug whose reading lags, or drops to 0 for one update, makes a fake pulse on its phase. Veto
  pulses that line up with a plug change of the same size.
- Long runners (pumps) get dropped when a similar-sized load switches off. Mark them `long`, then replay a
  recorded day to confirm before deploying.
- A detected device that isn't in the Energy dashboard still counts as "untracked" there.
- Backfilled statistics must continue the live sum. Otherwise you get a negative hour and grey on the
  Energy page.
- 5-minute power history can't be rewritten. Only energy statistics can.
- Old whole-house scan candidates can be artefacts. Check them against the per-phase data.
- The data rate caps accuracy. Recommend a 1 s per-phase CT meter when the user wants more.
