# Google Nest Hub screen

A kitchen display that answers one question at a glance: **can I run the washer, dryer or dishwasher now
without buying expensive power later?** The screen also shows the weather, solar, house use, the battery
and the grid. It is a Home Assistant dashboard cast to a Google Nest Hub (or any Chromecast screen), with a
dark version at night.

**It needs a home battery.** The light is about whether the battery will last until power is cheap again;
without a battery there's nothing for it to judge. It works with a time-of-use tariff (fixed free / peak
hours, the default) or a live-price retailer such as Amber (see [Live prices](#live-prices-amber-and-similar)).

| GO | CAUTION | STOP |
|---|---|---|
| ![GO](img/nest_hub_go.png) | ![CAUTION](img/nest_hub_caution.png) | ![STOP](img/nest_hub_stop.png) |

## What it shows

**The traffic light** (one dot that changes colour) and the loads underneath it:

| Light | When | Underneath |
|---|---|---|
| GO | 11am–2pm (free power), or exporting over 1.5 kW of spare solar with the battery at 95%+ (not the battery being sold), or running all the loads together would buy at most about 50c of power before 11am | "Enough battery for all of these", all ✓ |
| CAUTION | Only when running everything would cost more than that: the battery lasts until 11am, but not with every load added | ✓ green for loads that fit, ✗ yellow for a load that would buy more than about 50c |
| STOP | Only when the battery **will run out** before 11am, or already has | "Battery runs out ~3:40am" / "Battery empty, buying from grid" |

(Times here are for the default tariff; with live prices "11am" becomes the next cheap interval: see
[Live prices](#live-prices-amber-and-similar).)

The calculation: battery energy above the reserve, minus what the house needs until the free window at 11am.
The need is the night, aircon and morning estimate from a battery planner (`input_text.battery_plan_breakdown`,
text like `night 7.8 + aircons 0.0 + morning 0.7 kWh`). Without a planner, it assumes 14 / 2 / 2 kWh.
Battery losses are counted once (5%, on both the house's need and the appliances), and a load still "fits" if
it would leave the house short by up to 0.8 kWh, about 50c at peak price: that isn't worth a warning. While the
battery is charging, half the current charge rate is counted until 11am in the morning, or until 5pm in the
afternoon. Each load's kWh is the 80th percentile of a day of use from its smart plug (washer 1.1, dryer 2.2,
dishwasher 1.5). Change them to your own.

Why STOP only means "runs out": early versions showed CAUTION or STOP whenever the battery was near its
"sell down to" level. That made people stop using things even though the battery would comfortably last
the night. The power the light protects is battery that would otherwise be sold for a few cents.

**The energy panel:**
- **Solar → house:** solar power and house use.
- **Battery:** level and charge/discharge rate.
- **Grid:** buying or selling, with a price dot. Buying shows the price you pay: FREE 11am–2pm, 60c at
  peak. Selling shows what you are **paid**, in green: 10c 6–9pm, 2c 4–11pm, otherwise grey 0c.
- **Status line:** for example "Solar running the house · 10.7 kWh left over to sell 6–9pm".

**The bottom row:** inside temperature and trend, pool, and cost today. Alerts (a door left open, the
battery planner offline, the battery running out) appear on an extra line above it, so they never hide
it. A sensor that stops reporting shows a red "offline" in place of its value.

Keep wording plain: no jargon like "spare" or "headroom". The detail line under the light fits about
31 characters at Nest Hub size (1024 × 600).

## Files

| File | What it is |
|---|---|
| `templates/nest_hub_view.json`, `templates/nest_hub.yaml` | The screen and its sensors, with placeholders for the loads and tariff |
| `tools/generate_nest_hub.py` | Fills the templates from your config's `nest_hub:` section (loads, tariff, extra alerts) and `rename:` |
| `dashboards/nest_hub_view.json`, `packages/nest_hub.yaml` | Example output with the defaults (GloBird ZEROHERO; washer, dryer, dishwasher). Yours is built by `tools/install.py` |
| `packages/nest_hub_theme.yaml` | Loads card-mod; the "Google Dark Theme" (day) and "Hub Night" (night) themes |
| `packages/weather_forecast.yaml` | `sensor.weather_forecast_daily`: the daily forecast the weather panel reads |
| `packages/bill_check_alert.yaml` | `binary_sensor.globird_bill_mismatch` for the alert row (needs `bill_check.yaml`; drop both if you're not with GloBird) |
| `tools/install.py` | Installs the packages and adds the day view and the dark night view (listed under `install:`) |

## What you need

How to install and set up each integration below: [INTEGRATIONS.md](INTEGRATIONS.md).

**Installed** (HACS → search → download, then restart Home Assistant):
- [card-mod](https://github.com/thomasloven/lovelace-card-mod) (frontend).
- [Continuously Casting Dashboards](https://github.com/b0mbays/continuously_casting_dashboards) (integration).
- A weather integration with daily and hourly forecasts (Met.no is built in).

**Entities the screen reads.** Use `rename:` in the config for any that are called something else in your house:

| What | Entities in the template | Needed for |
|---|---|---|
| Battery / inverter | `sensor.sigen_plant_battery_state_of_charge`, `_battery_power`, `_pv_power`, `_consumed_power`, `_grid_active_power`, `_rated_energy_capacity` | The light, the energy panel. Set in `nest_hub.meters:` (see [Other batteries and inverters](#other-batteries-and-inverters)) |
| Grid meter energy | `sensor.power_meter_consumption`, `sensor.power_meter_exported` (kWh, increasing) | Cost today, paid grid today. Also in `nest_hub.meters:` |
| Weather | `weather.forecast_home`, `sensor.outside_temperature`, `sensor.outside_temperature_trend` | Weather panel, rain alert |
| Inside | `sensor.inside_temperature`, `sensor.inside_temperature_trend` | Bottom row |
| Solar today | `sensor.daily_solar_energy` (the example config renames it to the Sigen's `sensor.sigen_plant_pv_daily_generation`) | Solar line |
| Optional | `sensor.pool_temperature`; `switch.sonoff_*` heat pump and aircons; `sensor.garage_tesla_model_y_*`; `cover.garage_door`, `cover.driveway_gate` | Bottom row, alerts. Missing ones show "offline" or nothing |
| Optional, battery planner | `input_text.battery_plan_breakdown`, `input_number.battery_export_floor_soc`, `_export_rate_kw`, `_reserve_soc`, `sensor.battery_schedule_status`, `binary_sensor.battery_learner_problem` | Better "will it last" maths and selling text. Without them: 14 / 2 / 2 kWh night / aircon / morning, 10% reserve |

**Hardware and network:** a Google Nest Hub (or any Chromecast screen) with a fixed IP address on your
router, on the same network as Home Assistant.

## Other batteries and inverters

The screen is written for Sigenergy's readings: power in **kW**, grid **positive when buying**, battery
**positive when charging**. Many inverters do it differently (Huawei's grid meter is positive when
exporting; some report W). Renaming the entity isn't enough then: the numbers would be wrong. Describe your
meters in `nest_hub.meters:` instead, and the generator converts them:

```yaml
nest_hub:
  meters:
    grid: {entity: sensor.my_grid_power, sign: -1, unit: W}   # sign -1: positive means exporting
    solar: {entity: sensor.my_pv_power, unit: W}
    house: sensor.my_house_power                              # kW, nothing to convert
    battery: {entity: sensor.my_battery_power, sign: -1}      # sign -1: positive means discharging
    battery_soc: sensor.my_battery_level
    battery_capacity: 13.5                                    # kWh, or a sensor
    grid_import_kwh: sensor.my_grid_import_total              # kWh bought, only goes up
    grid_export_kwh: sensor.my_grid_export_total
```

`python tools/doctor.py config/energy_monitoring.yaml` checks each one exists, is in the unit you said,
and that grid + solar − battery charging ≈ house with your signs (a flipped sign is off by twice the
battery or grid power, so it shows).

## Live prices (Amber and similar)

With a retailer whose price changes every 5 or 30 minutes there's no fixed free window. Set
`tariff: {type: live}` and point `live:` at the price sensors (the Amber Electric integration's names are
the defaults):

```yaml
nest_hub:
  tariff: {type: live}
  live:
    buy_price: sensor.home_general_price          # $/kWh now
    sell_price: sensor.home_feed_in_price         # $/kWh you're paid now (negative = exporting costs you)
    buy_forecast: sensor.home_general_forecast    # forecasts: [{start_time, per_kwh}, ...]
    cheap_below: 0.15                             # GO, run anything, at or below this
    expensive_above: 0.40                         # the price dot turns red
    spike_above: 1.00                             # alert line
    supply: 1.80                                  # $ per day: supply charge + Amber's fee per day
```

What changes on the screen:

| | Time-of-use (default) | Live prices |
|---|---|---|
| GO, run anything | 11am–2pm free window | the price now is at or below `cheap_below` |
| "Will the battery last?" | until the free window at 11am | until the forecast's next cheap interval (or the end of the forecast, about 16 h, if none) |
| Afternoon | not judged (free window, then selling) | counts half the current solar charging rate until 4pm |
| Price dot | FREE / peak price; what you're paid when selling | the actual price now (green cheap, yellow, red expensive); feed-in when selling |
| Status line | free until 2pm / left over to sell 6–9pm / lasts until 11am | cheap until 3pm / selling at 9c / battery lasts until cheap power at 10:30am |
| Alerts | bill mismatch (GloBird) | price spike; exporting costs money |
| Cost today | fixed prices per hour band, credits | each 5 minutes' kWh × that 5 minutes' actual price, plus `supply` |

Leave out `bill_check.yaml` and `bill_check_alert.yaml` (they check a GloBird bill).

## Install by hand

1. **Describe your screen in the config** (`config/energy_monitoring.yaml`; see the README's Install section
   for the config and tools). Fill in the `nest_hub:` section (copy it from `config/energy_monitoring.example.yaml`):
   - `loads`: the appliances the light checks, with kWh per run. The 80th percentile of a day's use from
     each one's smart plug works well.
   - `tariff`: free, peak, feed-in and super-export hours and prices, the daily supply and any daily credit.
   - `extra_alerts`: your own lines for the alert strip, each a Jinja test and the text to show, e.g. a NAS
     that has stopped answering.
   Put your entity names in the top-level `rename:` (template entity → yours) for everything in the table
   above that differs, and your phone in `notify:`.
2. **Say what to install.** Under `install:`, add the packages `nest_hub`, `nest_hub_theme`,
   `weather_forecast` (and `bill_check`, `bill_check_alert` if you're with GloBird), and the views:
   ```yaml
   install:
     packages: [energy_dashboard, appliance_discovery, nest_hub, nest_hub_theme, weather_forecast]
     views:
       - {view: nest, path: nest}               # /lovelace/nest
       - {view: nest_night, path: nest-night}   # /lovelace/nest-night
   ```
3. **Install:** `python tools/install.py config/energy_monitoring.yaml` (dry run), then `--apply`. Restart
   Home Assistant when it says so (`--restart` does it for you).
4. **Check:** `python tools/doctor.py config/energy_monitoring.yaml` checks card-mod, the casting integration and
   that the `hub_*` sensors have values. Then open `/lovelace/nest?kiosk` in a browser window sized
   1024 × 600 and check that it fits.
5. (Steps 6 and 7 below are done once, in Home Assistant.)
6. **Let the Hub open the dashboard without logging in.** Create a non-admin Home Assistant user for the
   display (Settings → People → Users), then add a trusted network for the Hub's IP only, in
   `configuration.yaml`:
   ```yaml
   homeassistant:
     auth_providers:
       - type: trusted_networks
         trusted_networks:
           - 192.168.1.50/32          # the Nest Hub's IP
         trusted_users:
           192.168.1.50: <the display user's id>
         allow_bypass_login: true
       - type: homeassistant          # everyone else still logs in normally
   ```
   Restart Home Assistant.
7. **Cast on a schedule.** Settings → Devices & services → Continuously Casting Dashboards → add a device
   (the Hub's IP) with two dashboards:

   | Dashboard URL | From | To |
   |---|---|---|
   | `http://<HA IP>:8123/lovelace/nest?kiosk` | 06:00 | 22:00 |
   | `http://<HA IP>:8123/lovelace/nest-night?kiosk` | 22:00 | 06:00 |

   It re-casts whenever the Hub drops the page (after a timer, a voice answer and so on).

**To change something later** (a new appliance, a new tariff, an extra alert): edit the config and run
`python tools/install.py config/energy_monitoring.yaml --apply`. Don't edit the view in the dashboard editor:
the next install would stop and ask before overwriting it (put the change in the config instead).

## Install with Claude

If you built the rest with Claude ([BUILD_WITH_CLAUDE.md](BUILD_WITH_CLAUDE.md)), it can do almost all of
this. **You do:** install the two HACS items, give the Hub a fixed IP on your router, create the display
user, restart Home Assistant when asked, and look at the screen. **Claude does:** finds your entities and
fills in `rename:`, works out each load's kWh from its smart plug history, writes your tariff into the
config, runs the checker and the installer, checks every state fits at 1024 × 600, adds the
trusted network, and sets up the cast schedule.

Start with something like: *"Set up the Nest Hub screen from docs/NEST_HUB.md. The Hub is at 192.168.1.50.
My tariff is …, and the appliances I want on the light are the washer, dryer and dishwasher."* Then
tell it what's unclear on the screen in plain words ("what does spare mean?"). That feedback is how
the wording here got simple.

## Tips

- **Refreshing the screen after a change:** turn the Hub off (`media_player.turn_off`). The integration
  re-casts within about a minute. Don't use `cast.show_lovelace_view` for this screen: it opens a
  different cast app that sizes the page wrong, so it doesn't fit.
- **Don't pin the view to 1024 × 600:** it then doesn't fill the real Hub screen. Leave it fluid.
- **The night view uses the same cards**, with black backgrounds and the whole screen at 60% brightness
  (the cards set their own colours, so a theme alone barely dims them).
- **Test before casting:** open `/lovelace/nest?kiosk` in a browser window sized to 1024 × 600 and
  check every state fits.
