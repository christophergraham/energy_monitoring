# Integrations: what this needs, how to install and set each one up

Everything here reads entities that other Home Assistant integrations create. This page lists each one:
what it gives this project, whether you need it, and how to install and set it up, by hand or with Claude.
Tested with Home Assistant 2026.12 and the versions shown.

If your hardware is different (another battery, another inverter, other plugs), you don't need these exact
integrations. You need entities that give the same readings. See [METERS.md](METERS.md) for what's fast
enough, and use the config (`meters:`, `plugs:`, `nest_hub: rename:`) to point at your entities.

## At a glance

| Integration | Source | Gives this project | Needed for |
|---|---|---|---|
| [Pyscript](https://github.com/custom-components/pyscript) 3.0 | HACS | Runs the detector | **Required** |
| [Sigenergy ESS](https://github.com/TypQxQ/Sigenergy-Local-Modbus) 2.1 | HACS | Per-phase grid power every 2–5 s, house use, battery, solar, daily solar | **Required** (or another fast per-phase meter) |
| [Huawei Solar](https://github.com/wlcrs/huawei_solar/wiki) 2.3 | HACS | Grid meter import/export energy (matches the bill), a second per-phase meter | Bill check, Nest cost today; optional for detection |
| Smart plugs: [Matter](https://www.home-assistant.io/integrations/matter/), [TP-Link](https://www.home-assistant.io/integrations/tplink/), [Shelly](https://www.home-assistant.io/integrations/shelly/), [SonoffLAN](https://github.com/AlexxIT/SonoffLAN) 3.13 | Built in (SonoffLAN: HACS) | Measured devices on each phase | Strongly recommended |
| [GloBird HA](https://github.com/bolagnaise/globird-ha) 0.1 | HACS | The retailer's own daily usage and cost | Bill check (GloBird customers only) |
| [Met.no](https://www.home-assistant.io/integrations/met/) | Built in | Daily and hourly forecast | Nest screen weather and rain |
| [card-mod](https://github.com/thomasloven/lovelace-card-mod) | HACS (frontend) | Card styling | Nest screen |
| [Continuously Casting Dashboards](https://github.com/b0mbays/continuously_casting_dashboards) 2.1 | HACS | Keeps the dashboard cast to the Nest Hub, day/night schedule | Nest screen |
| [ha-catt-fix](https://github.com/swiergot/ha-catt-fix) | HACS (frontend) | Stops the cast page timing out after about 10 minutes | Nest screen (recommended) |
| [Google Cast](https://www.home-assistant.io/integrations/cast/) | Built in, found automatically | `media_player` for the Hub (to refresh it) | Nest screen |
| [ESPHome](https://www.home-assistant.io/integrations/esphome/), [Tesla Fleet](https://www.home-assistant.io/integrations/tesla_fleet/), any inside-temperature sensor | Built in | Pool temperature, car battery, inside temperature | Optional bottom row of the Nest screen |

## Installing from HACS (applies to every "HACS" row)

1. Install [HACS](https://hacs.xyz) once, if you haven't.
2. HACS → search for the name → **Download**.
3. **Restart Home Assistant** (Settings → System → ⋮ → Restart).
4. Integrations: Settings → Devices & services → **Add integration** → search the name. Frontend items
   (card-mod, ha-catt-fix) need nothing more after the restart.

## Setting each one up

### Pyscript
- Add the integration and tick **Allow all imports** and **Access hass as a global variable**. The
  detector needs both: the history scan reads the recorder directly.

### Sigenergy ESS (Sigenergy battery / inverter)
- **On the Sigen:** Modbus TCP must be enabled on the system. Your installer can turn it on, or you can do
  it in the mySigen app if your account has the option. Give the Sigen gateway a fixed IP on your router.
- **Add the integration:** enter the gateway IP (port 502). It finds the plant, inverters and battery.
- **Speed it up:** Configure → *Sigen Plant* → scan interval **2 s** (default 5). Watch the log for Modbus
  errors for a day; go back to 3 s if there are any.
- **Enable** the per-phase reactive power entities (`sensor.sigen_plant_grid_phase_*_reactive_power`).
  They're disabled by default and improve the fingerprint vote.
- **Entities used:** `sensor.sigen_plant_grid_phase_{a,b,c}_active_power`, `_consumed_power`,
  `_battery_power`, `_battery_state_of_charge`, `_pv_power`, `_grid_active_power`,
  `_rated_energy_capacity`, `_pv_daily_generation`.

### Huawei Solar (Huawei inverters and the DTSU666-H power meter)
- **On the inverter:** reach it over Modbus TCP, through the SDongle (enable Modbus TCP in the FusionSolar
  app, installer settings) or the inverter's own Wi-Fi. Give it a fixed IP.
- **Add the integration:** enter the IP. With several inverters, it asks for their slave IDs.
- **Entities used:** `sensor.power_meter_consumption` and `sensor.power_meter_exported` (grid energy, kWh),
  `sensor.power_meter_active_power` and per-phase power (the second meter for the vote and the grid check).
- No polling option: it updates about every 30 s, which is fine for energy and the bill check, too slow for
  detection on its own.

### Smart plugs
- **Matter plugs** (e.g. Meross Smart Plug Mini): add the Matter integration (it installs the Matter
  server), then add each plug from the Home Assistant phone app: Settings → Devices → Add device → scan its
  Matter code.
- **TP-Link Kasa/Tapo:** found automatically; confirm each one, and for Tapo enter your TP-Link login when
  asked.
- **Shelly:** found automatically; confirm each one.
- **Sonoff (eWeLink):** SonoffLAN from HACS, sign in with your eWeLink account, and choose *auto* mode so it
  talks to devices on your network directly when it can.
- **For each plug:** note its power entity (W) and energy entity (kWh), and **which phase its circuit is on**
  (switch a known load on and see which phase moves). That goes in the config's `plugs:` list.

### GloBird HA (GloBird customers)
- Add the integration and sign in with your GloBird account. It brings in the retailer's daily usage and
  cost a day or two late. `bill_check.yaml` compares it with the grid meter.
- Not with GloBird? Drop `bill_check.yaml`, `bill_check_alert.yaml` and `tariff_globird.yaml`, and set
  your tariff in the config's `nest_hub: tariff:`.

### Met.no
- Usually set up already ("Forecast Home"). Otherwise: Add integration → Meteorologisk institutt (Met.no)
  → your home location. The Nest packages expect `weather.forecast_home`; rename it in the config if yours
  is different.

### Nest Hub pieces
- card-mod, Continuously Casting Dashboards and ha-catt-fix from HACS, then follow
  [NEST_HUB.md](NEST_HUB.md#install-by-hand) for the display user, trusted network and cast schedule.
- Google Cast finds the Hub automatically (Settings → Devices & services → Discovered → Google Cast).

## With Claude

Claude can do the Home Assistant side once each integration is installed and signed in. Logins, app
settings and anything physical stay with you.

| You do | Claude does |
|---|---|
| Install HACS items, restart when asked | Tells you which items to install, and checks they loaded |
| Sign in where an integration needs an account (GloBird, eWeLink, TP-Link, Tesla). **Type passwords into Home Assistant yourself, never into the chat** | Finds the new entities and puts them in the config |
| Turn on Modbus TCP on the Sigen or Huawei (installer or app), give devices fixed IPs on your router | Adds the integration with the IP you give it, sets the Sigen scan interval, enables the reactive power entities, watches the log for errors |
| Pair Matter plugs from your phone | Works out each plug's phase while you switch a known load ("kettle on now… off") |
| | Checks every entity the project and the Nest screen need exists and updates fast enough, and fills in `rename:` for any with different names |

A good first message: *"Check which integrations from docs/INTEGRATIONS.md I have, what's missing, and what
I need to do for each."* Claude lists what's there, what's missing, and the steps that are yours.
