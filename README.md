# Home energy monitoring with Home Assistant: see which appliances are running, without a plug on each one

This repo turns the meters a typical Australian solar + battery home already has into a per-device
breakdown in Home Assistant's Energy dashboard. Plug-metered devices are measured directly. The other
devices are **recognised from the per-phase readings**: kettle, toaster/air fryer, microwave (including
defrost), fridge cycles, garage door and so on. Anything left over shows as "untracked" per phase, not
as one lump.

The technique is called **NILM** (non-intrusive load monitoring): recognising appliances from a whole-house
or per-phase power reading by the steps, run lengths and rhythms they leave, instead of metering each one.

**➜ New here? [Build your own with Claude](docs/BUILD_WITH_CLAUDE.md): connect Claude to your Home Assistant, add the skill, and follow the plan. No coding needed.**

It was built for one house (3-phase, Sigenergy battery, Huawei inverters, about 18 smart plugs), and one
config file adapts it to yours: any number of phases, any meters fast enough (see
**[docs/METERS.md](docs/METERS.md)**). **[docs/NEW_HOUSE.md](docs/NEW_HOUSE.md)** is the checklist for setting it up on a different house (what's general, what's this house's), **[docs/PLAN.md](docs/PLAN.md)** is the step-by-step plan,
**[docs/LEARNINGS.md](docs/LEARNINGS.md)** explains why it works the way it does, and
**[skill/home-energy-nilm/SKILL.md](skill/home-energy-nilm/SKILL.md)** is a Claude skill that walks an
assistant through the same build.

| The Devices page | The Energy dashboard | The Nest Hub screen ([setup](docs/NEST_HUB.md)) |
|---|---|---|
| ![Devices page](docs/img/devices_page.png) | ![Energy dashboard](docs/img/energy_devices.png) | ![Nest Hub screen](docs/img/nest_hub.png) |


## What it does

```mermaid
flowchart TB
  M["<b>1 · Meters you already have</b><br/>battery/inverter grid meter per phase (2–5 s) ·<br/>house consumption · solar & battery · smart plugs"]
  P["<b>2 · Phase maths</b> (energy_dashboard.yaml)<br/>phase load = grid phase + (house − Σgrid)/3<br/>phase unmetered = load − plugs on that phase<br/>battery & inverter losses = grid + solar − battery − house"]
  D["<b>3 · Detector</b> (pyscript/appliance_detector.py)<br/>5 s step detection + fast path for short pulses & bursts<br/>sequence decoder: top-10 explanations, everything must add up<br/>device profiles: fixed · group · thermostat rhythm · variable ·<br/>compressor surge · burst+light · pulse"]
  F["<b>Fingerprint vote</b> (kNN)<br/>power step · reactive · hour · run length"]
  H["<b>4 · Home Assistant</b><br/>sensor.&lt;device&gt;_power / _energy<br/>phase X untracked = unmetered − detected"]
  E["<b>Energy dashboard</b><br/>plugs + detected devices nested under each phase,<br/>untracked per phase, losses on top"]
  G["<b>Devices page</b><br/>Now by phase · Find a device ·<br/>Check recent detections · Scan history"]
  U(("You"))
  T["<b>tools/</b> replay & backfill<br/>test changes on real data,<br/>rewrite past days' kWh"]

  M --> P --> D --> H
  F <--> D
  H --> E
  H --> G
  G -- "name · confirm · correct" --> U
  U -- "taught fingerprints" --> F
  T -. "same engine, offline" .-> D
  T -. "corrected history" .-> E
```

### A run, step by step

```mermaid
sequenceDiagram
  participant M as Phase reading
  participant D as Detector
  participant F as Fingerprints
  participant H as Home Assistant
  participant U as You
  M->>D: +1,780 W step on phase B
  D->>D: branch: air fryer on? microwave? unknown? two devices?
  D->>F: who does this look like?
  F-->>D: air fryer 92%, microwave 6%
  D->>H: Toaster & air fryer = 1,780 W (best explanation)
  M->>D: −1,780 W after 38 s (fits its usual 40 s rhythm)
  D->>H: off · run fingerprinted · kWh added
  D->>H: unsure runs listed in "Check recent detections"
  U->>H: tap "It was the microwave"
  H->>F: new taught example → better next time
```

## What's here

| Path | What it is |
|---|---|
| `config/energy_monitoring.example.yaml` | **Start here.** Copy to `config/energy_monitoring.yaml` (git-ignored): your meters, phases, plugs, renames and what to install, in one file. |
| `pyscript/appliance_detector.py` | The detector: a pyscript app. The engine (between `ENGINE START/END`) is plain Python, shared with the offline tools. |
| `packages/energy_dashboard.yaml` | Phase load, unmetered and untracked, and battery & inverter losses (+ kWh sensors). **Generated** from the config: the repo copy is example output, yours is built by `tools/install.py`. |
| `packages/appliance_discovery.yaml` | Helpers and scripts behind the Devices page |
| `packages/grid_check.yaml` | Example: cross-checking two grid meters, and estimating a plug's power from its phase when it drops out |
| `packages/tariff_globird.yaml`, `bill_check.yaml` | Example tariff (GloBird ZEROHERO) and daily bill check. Replace with your retailer's, or drop them. |
| `dashboards/devices_view.yaml` (+ `.json`) | The **Devices** view, using built-in cards only |
| `dashboards/nest_hub_view.json`, `packages/nest_hub.yaml` | The **Google Nest Hub screen**: can I run the washer, dryer or dishwasher now? **Generated** from `templates/` and the config (repo copy = example output). See [docs/NEST_HUB.md](docs/NEST_HUB.md) |
| `packages/nest_hub_theme.yaml`, `weather_forecast.yaml`, `bill_check_alert.yaml` | What the Nest Hub screen also needs: card-mod and the day/night themes, the daily forecast sensor, and the bill-mismatch alert |
| `tools/install.py`, `tools/doctor.py` | **Install / update** everything from your config (dry run, backups, config check, rollback), and **check** a setup (entities, units, update speed, signs, plug phases, installed versions) |
| `tests/check_repo.py`, `.github/workflows/check.yml` | Checks run on every push: everything compiles, generated files match their generators, the engine detects a simulated kettle, a full install round trip |
| `tools/` | Build, install and check; Energy-dashboard setup; replay/test and history backfill (see below) |
| `examples/library.example.json` | Example device library: device types and taught fingerprints |
| `docs/` | `NEW_HOUSE.md` (checklist for a different house), `BUILD_WITH_CLAUDE.md` (set up Claude + skill, then build it by chatting), `PLAN.md` (step-by-step), `METERS.md` (hardware), `INTEGRATIONS.md` (what to install and set up), `LEARNINGS.md` (what worked and why), `NEST_HUB.md` (the kitchen screen) |
| `CHANGELOG.md` | How the detector evolved, and which real mistake each step fixed |

## Install

### What's needed

| | Device detection + Energy dashboard | Nest Hub screen (optional) |
|---|---|---|
| **Home Assistant** | 2024.8 or newer, with [HACS](https://hacs.xyz) and packages enabled (`homeassistant: packages: !include_dir_named packages`) | same |
| **Meters** | A per-phase power reading every 5 s or faster (whole-house on a single-phase supply); smart plugs help. See [docs/METERS.md](docs/METERS.md) | **A home battery** (the light judges whether it lasts until power is cheap), its integration (battery level and power, solar, house use, grid power; any brand, signs and units set in the config) and grid import/export energy sensors. A time-of-use tariff or a live-price one such as Amber |
| **From HACS** | *Pyscript* (integration) | *card-mod* (frontend), *Continuously Casting Dashboards* (integration) |
| **Other** | | A weather integration (e.g. Met.no); a Google Nest Hub or other Chromecast screen with a fixed IP; optionally a battery planner (see [docs/NEST_HUB.md](docs/NEST_HUB.md)) |
| **On your computer** | Python 3.10+ and `pip install -r tools/requirements.txt` (for the installer and checker), a long-lived access token (profile → Security), and access to Home Assistant's config folder (the *Samba share* add-on, or run the tools on the HA machine) | same |
| **Before you start** | A Home Assistant backup (Settings → System → Backups) | same |

**Integrations:** [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) lists every integration this reads from
(Sigenergy, Huawei Solar, smart plugs, GloBird, Met.no, the casting add-ons and more): what each gives,
whether you need it, and how to install and set it up, by hand or with Claude.

There are two ways to install:

- **With Claude** (no coding): connect Claude to your Home Assistant, add the skill, and follow the plan by
  chatting. Claude writes the config, runs the checker and the installer, tunes detection, and sets up
  the Nest Hub screen. See [docs/BUILD_WITH_CLAUDE.md](docs/BUILD_WITH_CLAUDE.md). You still install the
  HACS items yourself, restart Home Assistant when asked, and switch appliances on and off while it learns.
- **By hand:** the steps below.

### By hand

1. **pyscript:** HACS → install *Pyscript* → Settings → Devices & services → Add integration → *Pyscript*.
   Tick **Allow all imports** and **Access hass as a global variable** (the detector uses both: the history
   scan reads the recorder directly). Make sure packages are enabled in `configuration.yaml`
   (`homeassistant: packages: !include_dir_named packages`).
2. **On your computer:** clone this repo, `pip install -r tools/requirements.txt`, and set `HA_URL` and
   `HA_TOKEN` (a long-lived access token: profile → Security). Map Home Assistant's config folder (the
   *Samba share* add-on) or run the tools on the Home Assistant machine itself.
3. **Config:** copy `config/energy_monitoring.example.yaml` to `config/energy_monitoring.yaml` and describe
   your meters and plugs (entity ids, phase of each plug, signs), your entity names (`rename:`) and what to
   install (`install:`). Every key is explained in the file.
4. **Check it:** `python tools/doctor.py config/energy_monitoring.yaml`. It reports missing entities, wrong
   units, slow meters and flipped signs before anything is installed.
5. **Install:** `python tools/install.py config/energy_monitoring.yaml` shows what it would change;
   add `--apply` to do it. It backs up whatever it replaces, asks Home Assistant to check the configuration
   (and puts everything back if it's invalid), reloads, and tells you if a restart is needed. It installs the
   phase-maths package, the Devices page helpers, the detector and your config; the Nest Hub screen and the
   Devices view too if `install:` lists them.
   Check: `sensor.phase_a_load` etc. add up to your house use, and `sensor.appliance_unknown_now` updates every
   5 s. `python tools/doctor.py config/energy_monitoring.yaml --plugs` checks each plug's phase once appliances
   have run.
6. **Energy dashboard:** wait an hour for the first statistics, then run
   `python tools/setup_energy_dashboard.py config/energy_monitoring.yaml` to see the layout it proposes, and
   add `--apply` to save it. See below.
7. **Teach it:** on the Devices page, use **Find a device** for each appliance (Start, switch it on and
   off, Stop, name it). Then answer **Check recent detections** now and then.
8. **Optional, Google Nest Hub screen:** a traffic light for the washer, dryer and dishwasher, plus solar,
   battery and grid at a glance, cast to a Nest Hub with a dark night version. In short: add a `nest_hub:`
   section (loads, tariff, extra alerts), add the Nest packages and views to `install:`, run `install.py`
   again, then set up login-free access and the casting schedule. Full steps in [docs/NEST_HUB.md](docs/NEST_HUB.md).

   ![Nest Hub screen](docs/img/nest_hub.png)

### Updating, and keeping your changes

Your house lives in `config/energy_monitoring.yaml` only; the repo's `packages/`, `dashboards/`, `templates/`
and `pyscript/` are shared code. To update:

```bash
git pull
python tools/install.py config/energy_monitoring.yaml            # what changed
python tools/install.py config/energy_monitoring.yaml --apply
python tools/doctor.py  config/energy_monitoring.yaml
```

`install.py` remembers what it wrote (`/config/energy_monitoring_backups/manifest.json`). If a file or
dashboard view was changed in Home Assistant since then, it stops and lists it rather than overwrite your
edit: look with `--diff`, move what you want to keep into the config (`rename:`, `nest_hub:`, `install:`),
then re-run with `--force`. Every replaced file is backed up first under `/config/energy_monitoring_backups/`.
Files and views not listed under `install:` are never touched.

## Energy dashboard layout

Getting the nesting right is what makes the numbers add up:

```
Phase A                     ← sensor.phase_a_load_energy (top level)
├─ each plug on phase A     ← included_in_stat: sensor.phase_a_load_energy
├─ each detected device on A← sensor.<device>_energy, nested the same way
└─ (HA shows "Phase A (untracked)" itself = phase A minus everything under it)
Phase B, Phase C …
Battery & inverter losses   ← top level: losses aren't a circuit
```

Grid, solar and battery go in the Energy dashboard's normal *Electricity grid*, *Solar panels* and
*Home battery storage* sections. Don't also add a separate "other" or "untracked" device: it gets counted
twice. If grey "untracked consumption" appears, home use ≠ phases + losses: check signs and units, and see
LEARNINGS.md about backfilled statistics.

## How it works (short version)

1. **Per-phase load.** `phase_x_load = grid phase x + (house − Σ grid phases)/3`, from the battery's fast meter (Sigen, 2–5 s). Then `phase_x_unmetered = load − smart plugs on that phase`.
2. **Detector (pyscript).** It watches each phase's unmetered reading:
   - **Sequence decoder.** It keeps the 10 most likely explanations (which devices are on, what the background is) and scores each one over time: does the power add up, are run lengths plausible, does it match the device's on/off rhythm? The best one is shown, and every watt has to be explained.
   - **Device profiles:** levels, typical and maximum run time, groups (toaster + air fryer), variable power (microwave defrost), compressor surge (fridges), burst + light (garage door), long runners (pool pump: hours-long runs, power drifting between levels).
   - **Sanity checks:** a short pulse that lines up with a smart plug's reading changing is ignored (a lagging plug, not an appliance); a short appliance that runs far past its usual length is handed to another device; and if the devices shown stop adding up to the phase reading for 45 s, the detector is forced to reconcile.
   - **Fast path:** short pulses (2–12 s) are caught between ticks on the raw readings.
   - **Fingerprint classifier:** every finished run is fingerprinted (power step, reactive power, hour, length). The nearest taught and learned fingerprints vote. You confirm or correct uncertain runs on the Devices page, and each answer becomes a new example.
3. **Publishing.** Each device gets `sensor.<device>_power` and `_energy`, which are added to the Energy dashboard nested under its phase. Untracked per phase is what's left.
4. **Tools.** Replay any period through the same engine to test changes, then rewrite the Energy statistics for the last few days with the corrected breakdown (`recorder/import_statistics` + `adjust_sum_statistics`).

## Tools

```bash
pip install -r tools/requirements.txt
export HA_URL=http://homeassistant.local:8123
export HA_TOKEN=...                 # long-lived access token (profile → Security). Never commit it.
export EM_CONFIG=config/energy_monitoring.yaml
# copy /config/appliance_library.json to data/library.json so the tools know your devices

python tools/doctor.py $EM_CONFIG [--plugs]                               # check the setup (read-only)
python tools/install.py $EM_CONFIG [--diff] [--apply]                     # install / update from the config
python tools/build.py $EM_CONFIG                                          # just build into build/ to look at
python tools/setup_energy_dashboard.py $EM_CONFIG [--apply]               # Energy dashboard layout
python tests/check_repo.py                                                # what GitHub checks on every push
python tools/build.py --examples                                          # maintainers: refresh example output

# something was detected wrong at 12:40 on phase B? see exactly what the detector decides:
python tools/replay/story.py --phase b --start "2026-11-29 12:25" --end "2026-11-29 13:10"

# before deploying a detector change: same data, old vs new engine
python tools/backfill/fetch_phases.py --start "2026-11-27 00:00"
python tools/replay/regression.py --old old_appliance_detector.py

# rewrite the last few days of Energy history with the current detector
python tools/backfill/replay.py
python tools/backfill/rewrite.py              # dry run: old vs new kWh per device per day
python tools/backfill/rewrite.py --apply
```

`data/` (git-ignored) holds your library copy and fetched history; see `data/README.md`.

## Secrets

Nothing secret is in this repo: no tokens, `secrets.yaml`, service-account files, sheet ids or remote URLs.
The tools read `HA_URL` and `HA_TOKEN` from the environment. `.gitignore` keeps `data/`, tokens and
credentials out of git.

## Licence

MIT (see LICENSE).
