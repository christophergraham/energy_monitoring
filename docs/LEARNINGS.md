# What we learned building per-device energy detection in Home Assistant

These notes come from building the system over a few days against a real 3-phase house. They're
written so the next build can skip the dead ends.

## Data

- **Data quality caps everything.** Commercial monitors (e.g. Sense) sample the mains about a million
  times a second. We have about one reading every 2–5 s per phase, *derived* from several sensors. Each
  device improvement here was a workaround for that. A once-a-second per-phase CT meter (e.g. Shelly Pro
  3EM) would beat most of the clever logic.
- **Derived signals create artefacts.** `phase load = grid phase + (house − Σgrid)/3` mixes sensors that
  update at different moments, which produces one-reading glitches (0 W, or spikes that fade away:
  1969 → 1064 → 196). Real bursts *hold steady* across the readings of one meter update. Use that to
  tell them apart.
- **Faster polling isn't automatically better.** Moving the Sigen Modbus poll from 5 s to 2 s helped
  catch short pulses, but running the main 5 s detector on 2 s data made it worse (more half-updated
  readings). Keep a 5 s smoothed path for steps, and use the raw fast readings only for short-pulse
  detection.
- **Check plug labels.** One "Washing machine" plug was really the pool robot on another phase. The phase
  maths silently goes wrong if a plug is on the wrong phase.
- **Inverter losses are real.** About 240 W at night (battery DC→AC) plus 5–7% while charging. Model them as
  their own device, `grid + solar − battery − consumption`. Otherwise "untracked" looks huge.

## Detection logic

- **Greedy step matching is too fragile.** Matching each jump to the closest device fails on
  combinations ("air fryer disappeared and background jumped by the same amount"). What fixed it:
  - **Judge the whole sequence.** Keep the top 10 hypotheses and let later evidence decide (beam search).
  - **Everything must add up.** If the reading has settled and an explanation doesn't match it, that
    explanation must switch something on or off. The background is never allowed to swallow a running
    device. Fix a reading *below* the story faster than one above it.
  - **Time matters.** A device that just switched off is likely to come back on. Thermostat devices have
    a rhythm (air fryer about 40 s on, 60 s off), so learn the gaps and run lengths per device. "Off
    after 10 s when it usually runs 40 s" should be costly.
  - **What was running before matters.** Allow combined events: one device on while a variable one
    changes level. Prefer the device that was just pulsing.
- **Device archetypes** cover most homes:
  - *Fixed level* (kettle, iron, heat lamp).
  - *Group* of look-alikes that can overlap (toaster + air fryer as one item when they're inseparable).
  - *Thermostat cycler* (air fryer, oven): rhythm-aware.
  - *Variable power* (microwave defrost 150–1650 W): free level changes while on, but only re-on soon
    after a pause.
  - *Compressor* (fridge/freezer): startup surge of about 1.5× that settles within a minute. Without
    this, most fridge cycles land in background.
  - *Burst + light* (garage door): a few seconds of motor, confirmed by the opener light switching on.
    The light is attributed to the device until it goes off.
  - *Short pulse* (coffee machine, defrost pulses of 2–12 s): caught on the raw readings, not the
    5 s ticks.
- **The fingerprint vote** (k-nearest neighbours over power step, reactive power, hour, run length)
  only became useful once it had *real confirmed examples*. Device profiles alone gave muddy votes,
  while 13 confirmed air fryer runs gave 100%. Seed it with runs the user confirms, and let it learn
  only from its own high-confidence runs, at a lower weight.
- **Ask the user, cheaply.** A "Check recent detections" list (uncertain or unknown runs, with the top 3
  guesses as one-tap answers) turns user time into training data.
- **Background should drift slowly and only when the story fits.** Never let it go to zero: a house
  always has a base load, so a long-running "unknown" at a zero background *is* the background.
- **Check smart plugs before believing a pulse.** A plug's reading can lag or drop to 0 for one update. The
  phase's unmetered reading (phase minus plugs) then jumps for a few seconds, which looks exactly like an
  appliance pulse. Veto pulses that line up with a plug change of about the same size.
- **Run length is part of what a short appliance is.** A hot water dispenser and a sandwich maker can draw
  the same watts; one runs 20 seconds, the other several minutes. Past its usual run length, hand the load
  to another device or make it a new unknown.
- **Long runners need their own rule.** A pool pump runs for hours and its power drifts (780–920 W). With
  normal run-length rules, the first similar-sized load to switch off was explained as "pump off". Mark such
  devices `long` and make an early stop costly. Test changes like this by replaying a recorded day through
  the engine before deploying.
- **Guard the "adds up" rule outside the engine too.** Anything that holds the engine back (a pulse hold, a
  pending step) can leave the page showing devices that don't add up to the reading. A watchdog that forces
  a reconcile after 45 s keeps the display honest.
- **Don't let a variable device become a sink.** The first microwave-variable version absorbed the
  air fryer cycles and the background. Bound it with a size cost on level changes, a ceiling, and a
  penalty for sitting unchanged.

## Engineering

- **Replay everything before deploying.** Keep the detector engine as plain Python between markers so
  the same code runs in pyscript and in an offline harness. Every change was tested against:
  - the user's live test windows (e.g. a 12:25–13:08 toaster + air fryer session);
  - a regression over two days of kWh per device and unknown kWh per phase.
- **pyscript gotchas:**
  - No generator expressions or lambdas in interpreted code.
  - Heavy maths belongs in `@pyscript_compile` functions (the fingerprint vote runs as a compiled
    copy of the engine).
  - `hass` is global.
  - Method-name clashes inside the shared engine are silent until runtime (we hit `classify`).
- **Statistics surgery:**
  - `recorder/import_statistics` rewrites hourly rows; `adjust_sum_statistics` shifts everything after
    a point, both long- and short-term.
  - Always continue sums across the join. A backfilled sensor whose live entity starts from 0 creates
    a huge negative hour, and grey "untracked consumption" on the Energy page.
  - The 5-minute power history behind entity pop-ups can't be rewritten through the API. Only energy
    (kWh) history can be corrected.
- **Don't reload while a long job runs.** A pyscript reload killed a 7-day history scan. Check scan and
  find states before reloading.
- **Old scan results can be artefacts.** A "discovered device" from an early whole-house scan
  (370 W, 7–60 min) didn't exist when checked against the per-phase data. Always check candidates
  against the raw readings before naming them.

## What would help next

1. A per-phase CT meter at 1 s (Shelly Pro 3EM or similar): the biggest single improvement.
2. Plugs on the hard-to-separate devices (microwave vs coffee machine, towel heater).
3. A week of answering "Check recent detections".
4. Use the breakdown to save money: shift loads into free or cheap windows, hunt always-on load,
   watch fridge duty cycles, send a weekly report.
