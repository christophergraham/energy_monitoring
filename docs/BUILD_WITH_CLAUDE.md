# Build your own with Claude

This project was built by talking to Claude (in the Claude desktop app) with access to a Home Assistant
install. You don't need to write code: you describe your house, switch appliances on and off when asked,
and confirm what it detects. Claude does the config, the detector tuning, the dashboards and the history
fixes. This guide sets that up.

**Time:** about 30 minutes of setup. Then expect a few sessions over a week, mostly walking around
switching things on and off.

## 1. What you need

- **Home Assistant** (HA OS or Supervised, so you can install add-ons) on your home network.
- **A fast per-phase power reading:** a battery or inverter integration, or a CT meter, updating every
  5 s or faster. See [METERS.md](METERS.md). Smart plugs help but aren't required.
- **The Claude desktop app** (Windows or Mac) on a computer on the same network, with a paid Claude plan.
  Claude works on your files through the folders you connect, and reaches Home Assistant from your
  computer over your local network.
- **The integrations for your meters and plugs**, installed and signed in. [INTEGRATIONS.md](INTEGRATIONS.md)
  says what each needs. Claude can check what you have and tell you what's missing, but sign-ins and
  device settings (Modbus TCP, fixed IPs, pairing plugs) are yours. Type passwords into Home Assistant,
  never into the chat.
- **Before you start:** a fresh Home Assistant backup (Settings → System → Backups).
- **For the optional Nest Hub screen:** a Google Nest Hub (or other Chromecast screen) with a fixed IP on
  your router, and card-mod plus Continuously Casting Dashboards from HACS. See
  [NEST_HUB.md](NEST_HUB.md#what-you-need).

## 2. Give Claude access to Home Assistant

### a. Share Home Assistant's config folder

1. In Home Assistant, go to Settings → Add-ons → Add-on store, and install **Samba share**.
2. In its Configuration tab, set a username and password, then start it.
3. On your computer, connect to `\\homeassistant.local\config`:
   - **Windows:** File Explorer → This PC → *Map network drive*, for example as drive `W:`.
   - **Mac:** Finder → Go → *Connect to Server* → `smb://homeassistant.local/config`.

Claude edits files here: packages, pyscript and dashboards' YAML. It doesn't touch `.storage` while Home
Assistant is running. Dashboards and the Energy dashboard are changed through the API instead.

### b. Create an access token, kept in a file and never typed into the chat

1. In Home Assistant, open your profile → **Security** → *Long-lived access tokens* → **Create token**,
   and name it "Claude".
2. Make a working folder on your computer, e.g. `Documents\home_assistant`.
3. Paste the token into a file there called `token.txt`. **Don't paste it into the chat.** Claude reads it
   from the file and is told never to display it.
4. When you've finished building, you can delete the token in the same Home Assistant screen.
   Claude's access stops immediately.

### c. Connect both folders in Claude

1. Open the Claude desktop app and start a new task.
2. Connect a folder (the **Add folder** button). Add your **working folder** (the one with `token.txt`)
   and the **Home Assistant config share** (e.g. `W:\`).
3. Approve the prompts. Claude can now read and edit those folders, and use your computer to call Home
   Assistant's API at `http://homeassistant.local:8123` with the token.

Optional: allow the built-in browser, or Claude in Chrome, so Claude can look at your dashboards and
take screenshots.

## 3. Add the skill

The skill gives Claude the method, the ground rules and the pitfalls from this project, so it doesn't
have to rediscover them.

1. Download this repo (Code → *Download ZIP*) and unzip it.
2. Use the ready-made `skill/home-energy-nilm.zip`. Or zip the folder `skill/home-energy-nilm` yourself,
   so that the zip contains the `home-energy-nilm` folder with `SKILL.md` inside.
3. In Claude, go to **Settings → Capabilities** and turn on *Code execution and file creation*.
4. Go to **Customize → Skills**, click **+**, then **Create skill → Upload a skill**. Choose the zip and
   switch the skill on.

Also put the unzipped repo in your working folder, so Claude can copy the detector, generator, tools and
dashboard from it.

## 4. Start: the first message

Paste this into a new task, filling in the brackets:

> I'd like per-device energy monitoring in Home Assistant, built like
> github.com/christophergraham/energy_monitoring. Use the home-energy-nilm skill.
> My HA config share is connected as [W:\], and my working folder has the repo and token.txt (never show
> the token). My setup: [single/three-phase], [battery/inverter brand and integration],
> [smart plugs: list or "none yet"], tariff [retailer/plan].
> Ground rules: I do HA updates and restarts; ask before deleting anything; don't edit .storage while HA
> runs; tell me on the dashboard if something stops working rather than silently falling back.
> Start with the inventory (Phase 0 in docs/PLAN.md) and ask me what you need.

## 5. Work through the plan

[PLAN.md](PLAN.md) has the phases. Here's what you do in each, and what to say:

| Phase | What Claude does | What you do | Example message |
|---|---|---|---|
| 0. Inventory | Lists your power sensors, how often they update and their signs | Answer questions; switch a known load on so it can confirm which phase a plug is on | "Kettle on now", then "off" |
| 1. Config + phase maths | Writes `config/energy_monitoring.yaml` (your house: entities, renames, what to install), runs `tools/doctor.py`, then `tools/install.py` | Restart Home Assistant when asked | "Restarted" |
| 1b. Energy dashboard | Nests plugs and devices under phases, adds losses | Check the Energy page, and say if there's grey or double counting | "There's grey in the 12:00 bar, what is it?" |
| 2. Detector + Devices page | Installs the detector and the Devices view (`install.py`) | Install pyscript from HACS (tick both options); open the Devices page | "Pyscript is installed" |
| 2b. Teach it | Watches the readings while you switch things | Use **Find a device**, one appliance at a time, and say what you're doing | "Toaster both sides on now… one side… off" |
| 3. Fix mistakes | Replays the exact window, fixes the logic, checks it doesn't break other devices, deploys | Report what really happened, with the time | "At 13:02 I ran the microwave on defrost while the air fryer was on, and it got confused" |
| 4. History | Rewrites the last few days with the improved detector | Check the Energy page | "Update the last 3 days" |
| 5. Use it | Load shifting, always-on hunting, reports | Decide what matters to you | "What's my always-on load costing me?" |
| 6. Nest Hub screen (optional) | Fills in the config's `nest_hub:` section (your entities, tariff, each appliance's kWh from its plug), installs the screen with `install.py` ([NEST_HUB.md](NEST_HUB.md)), checks it fits, adds the trusted network and the day/night cast schedule | Install card-mod and Continuously Casting Dashboards from HACS; give the Hub a fixed IP; create a display user; restart when asked; say what's unclear on the screen | "Set up the Nest Hub screen. The Hub is at 192.168.1.50", then "The screen says CAUTION but we're exporting, that's misleading" |

### Tips that made the difference here

- **Say what you're doing as you do it.** "Air fryer on now" is the best training signal there is. Give
  times when reporting a mistake.
- **Answer "Check recent detections"** on the Devices page every day or two. Each tap teaches it.
- **Ask why.** "Why did background jump when the air fryer stopped?" gets you a replay of that minute and
  a fix, not a guess.
- **Test before trusting.** Ask Claude to replay a known window and run the regression before each
  detector change (it's in the skill, but it's worth asking).
- **Say when the screen's wording confuses you.** "What's spare? I won't understand that" led to plain
  wording on the Nest Hub screen. Whoever reads it at the kitchen bench should get it in a second.
- **Keep it in git.** Ask Claude to commit changes to your own copy of this repo as you go.
- **Different house from the one this was built on?** Point Claude at [NEW_HOUSE.md](NEW_HOUSE.md) first:
  it says what's general and what was specific to the original house (GloBird, Sigenergy, its planner).
- **Your house goes in the config only.** Ask Claude to put every change for your house (entity names,
  tariff, extra alerts, which views) in `config/energy_monitoring.yaml`, never in the repo's shared files.
  Then updating is `git pull` and *"run install.py and doctor.py"*, and nothing of yours is lost.

## 6. Safety notes

- The token has full admin rights to Home Assistant. Keep `token.txt` out of git (the `.gitignore` here
  already does) and delete the token when you're done.
- Claude asks before deleting files, sending messages or changing anything outside the task.
  Restarts and updates stay with you.
- Take a Home Assistant backup before big changes. Claude can ask you to, but it can't do it for you.
