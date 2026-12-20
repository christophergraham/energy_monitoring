# Google Nest Hub screen

A kitchen display that answers one question at a glance: **can I run the washer, dryer or dishwasher now
without buying expensive power later?** The screen also shows the weather, solar, house use, the battery
and the grid. It is a Home Assistant dashboard cast to a Google Nest Hub (or any Chromecast screen), with a
dimmed version at night.

| GO | CAUTION | STOP |
|---|---|---|
| ![GO](img/nest_hub_go.png) | ![CAUTION](img/nest_hub_caution.png) | ![STOP](img/nest_hub_stop.png) |

## What it shows

**The traffic light** (one dot that changes colour) and the loads underneath it:

| Light | When | Underneath |
|---|---|---|
| GO | 11am–2pm (free power), or exporting over 1.5 kW with the battery at 95%+, or the battery can cover the biggest load and still last until 11am | "Enough battery for all of these", all ✓ |
| CAUTION | The battery lasts until 11am, but not with every load added | ✓ green for loads that fit, ✗ yellow for loads that don't |
| STOP | Only when the battery **will run out** before 11am, or already has | "Battery runs out ~3:40am" / "Battery empty, buying from grid" |

The calculation: battery energy above the reserve, minus what the house needs until the free window at 11am.
The need is the night, aircon and morning estimate from a battery planner (`input_text.battery_plan_breakdown`,
text like `night 7.8 + aircons 0.0 + morning 0.7 kWh`). Without a planner, it assumes 14 / 2 / 2 kWh.
Each load's kWh is the 80th percentile of a day of use from its smart plug (washer 1.1, dryer 2.2,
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
| `dashboards/nest_hub_view.json` | The view (all cards). Built for a 1024 × 600 screen. |
| `packages/nest_hub.yaml` | Sensors the view uses: paid grid and cost today, rain in the next 6 hours, inside temperature trend, device and Tesla status text. |
| `packages/nest_hub_theme.yaml` | Loads card-mod, and defines the "Google Dark Theme" (day) and "Hub Night" (night) themes. |
| `tools/setup_nest_hub.py` | Adds the day and night views to a dashboard. |

## Set it up

1. **Install from HACS:**
   - [card-mod](https://github.com/thomasloven/lovelace-card-mod) (frontend).
   - [Continuously Casting Dashboards](https://github.com/b0mbays/continuously_casting_dashboards) (integration).
2. **Copy the packages:** put `packages/nest_hub.yaml` and `packages/nest_hub_theme.yaml` in
   `/config/packages/` (`homeassistant: packages: !include_dir_named packages` in `configuration.yaml`).
3. **Rename entities to yours.** The view uses:
   - **Battery:** the Sigenergy sensors (`sensor.sigen_plant_*`): battery level, battery power, PV,
     house use, grid power, capacity.
   - **Weather:** `weather.forecast_home`, `sensor.weather_forecast_daily`, `sensor.outside_temperature`,
     `sensor.outside_temperature_trend`, `sensor.inside_temperature`, `sensor.inside_temperature_trend`.
   - **Optional, from a battery planner:** `input_text.battery_plan_breakdown`,
     `input_number.battery_export_floor_soc`, `input_number.battery_export_rate_kw`,
     `input_number.battery_reserve_soc`, `sensor.battery_schedule_status`,
     `binary_sensor.battery_learner_problem`.
   - **Alerts:** `cover.garage_door`, `cover.driveway_gate`.

   Tariff hours and prices (GloBird ZEROHERO: free 11am–2pm, peak 4–11pm) are written into the templates.
   Search for `11 * 60`, `16 * 60` and `0.605` to change them.
4. **Restart Home Assistant**, then add the views:
   ```
   python tools/setup_nest_hub.py            # dry run
   python tools/setup_nest_hub.py --apply    # adds /lovelace/nest and /lovelace/nest-night
   ```
5. **Let the Hub open the dashboard without logging in.** Give it a fixed IP on your router, create a
   non-admin Home Assistant user for it, and add a trusted network for that IP only:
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
6. **Cast on a schedule.** In Continuously Casting Dashboards, add the Hub by IP with two dashboards:

   | Dashboard URL | From | To |
   |---|---|---|
   | `http://<HA IP>:8123/lovelace/nest?kiosk` | 06:00 | 22:00 |
   | `http://<HA IP>:8123/lovelace/nest-night?kiosk` | 22:00 | 06:00 |

   It re-casts whenever the Hub drops the page (after a timer, a voice answer and so on).

## Tips

- **Refreshing the screen after a change:** turn the Hub off (`media_player.turn_off`). The integration
  re-casts within about a minute. Don't use `cast.show_lovelace_view` for this screen: it opens a
  different cast app that sizes the page wrong, so it doesn't fit.
- **Don't pin the view to 1024 × 600:** it then doesn't fill the real Hub screen. Leave it fluid.
- **The night view uses the same cards.** The Hub Night theme dims the background and white text. The
  traffic-light colours stay as they are.
- **Test before casting:** open `/lovelace/nest?kiosk` in a browser window sized to 1024 × 600 and
  check every state fits.
