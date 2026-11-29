# data/ (git-ignored except this file)

The offline tools read and write here:

| File | Made by | What |
|---|---|---|
| `library.json` | you: copy `/config/appliance_library.json` from Home Assistant | your devices, discovered candidates and fingerprints. Without it the tools use `examples/library.example.json`. |
| `phases.pkl` | `tools/backfill/fetch_phases.py` | every recorded reading of `sensor.phase_X_unmetered` for a period |
| `day_YYYY-MM-DD.pkl` | `tools/backfill/fetch_days.py` | whole-day house / vote-meter / plug readings (only for `replay.py --house-from`) |
| `replay.pkl` | `tools/backfill/replay.py` | hourly kWh per device from a replay, input for `rewrite.py` |
