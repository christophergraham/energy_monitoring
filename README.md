# Home energy monitoring with Home Assistant: per-phase device detection (NILM) without extra hardware

This repo turns the meters a typical Australian solar + battery home already has into a per-device
breakdown in Home Assistant's Energy dashboard. Plug-metered devices are measured directly. The other
devices are **recognised from the per-phase readings**: kettle, toaster/air fryer, microwave (including
defrost), fridge cycles, garage door and so on. Anything left over shows as "untracked" per phase, not
as one lump.

It was built for one house (3-phase, Sigenergy battery, Huawei inverters, about 18 smart plugs, GloBird
ZEROHERO tariff), but it's laid out so it can be reused. See **[docs/PLAN.md](docs/PLAN.md)** for how to
adapt it, and **[skill/home-energy-nilm/SKILL.md](skill/home-energy-nilm/SKILL.md)** for a Claude skill
that walks an assistant through the same build.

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
| `pyscript/appliance_detector.py` | The detector: a pyscript app. The engine (between the `ENGINE START/END` markers) is plain Python and is also used offline by the tools. |
| `packages/energy_dashboard.yaml` | Phase load, unmetered and untracked templates, plus the battery & inverter losses sensor and energy integrations |
| `packages/appliance_discovery.yaml` | Helpers and scripts behind the Devices page (find, name, track, ignore, scan) |
| `packages/grid_check.yaml` | Grid/meter cross-checks and the hot water power fallback from its phase |
| `packages/bill_check.yaml` | Daily cost vs the retailer's bill (GloBird ZEROHERO, free-window cap): tariff-specific, adapt or drop |
| `dashboards/devices_view.yaml` (+ `.json`) | The **Devices** dashboard view: Now by phase (with icons and pop-ups), Check recent detections, Find a device, Discovered devices, Scan history, Usage details. Built-in cards only. Paste it under `views:` in a dashboard's Raw configuration editor. |
| `tools/` | Offline replay, test harness and history backfill scripts (see below) |
| `examples/fingerprint_seed.example.json` | Example "taught" fingerprints (confirmed runs) |
| `docs/LEARNINGS.md` | What worked, what didn't, and why. **Read this first.** |
| `docs/PLAN.md` | Step-by-step plan for building this in another home |

## How it works (short version)

1. **Per-phase load.** `phase_x_load = grid phase x + (house − Σ grid phases)/3`, from the battery's fast meter (Sigen, 2–5 s). Then `phase_x_unmetered = load − smart plugs on that phase`.
2. **Detector (pyscript).** It watches each phase's unmetered reading:
   - **Sequence decoder.** It keeps the 10 most likely explanations (which devices are on, what the background is) and scores each one over time: does the power add up, are run lengths plausible, does it match the device's on/off rhythm? The best one is shown, and every watt has to be explained.
   - **Device profiles:** levels, typical and maximum run time, groups (toaster + air fryer), variable power (microwave defrost), compressor surge (fridges), burst + light (garage door).
   - **Fast path:** short pulses (2–12 s) are caught between ticks on the raw readings.
   - **Fingerprint classifier:** every finished run is fingerprinted (power step, reactive power, hour, length). The nearest taught and learned fingerprints vote. You confirm or correct uncertain runs on the Devices page, and each answer becomes a new example.
3. **Publishing.** Each device gets `sensor.<device>_power` and `_energy`, which are added to the Energy dashboard nested under its phase. Untracked per phase is what's left.
4. **Tools.** Replay any period through the same engine to test changes, then rewrite the Energy statistics for the last few days with the corrected breakdown (`recorder/import_statistics` + `adjust_sum_statistics`).

## Using the tools

```bash
export HA_URL=http://homeassistant.local:8123
export HA_TOKEN=...            # long-lived token: never commit it
pip install pandas websocket-client
python tools/backfill/fetch_phases.py          # pull per-phase history into data/
python tools/backfill/replay34.py              # replay through pyscript/appliance_detector.py
python tools/backfill/rewrite34.py dry         # show old vs new kWh per device/day
python tools/backfill/rewrite34.py go          # write it into the Energy statistics
```

`data/` holds your library export (`data/library.json` = `/config/appliance_library.json`) and the
fetched history. It is git-ignored.

## Secrets

Nothing secret is in this repo: tokens, `secrets.yaml`, `service_account.json`, the Google Sheet id and
the remote URL have been removed or replaced with environment variables or `!secret`. Keep it that way
(see `.gitignore`).
