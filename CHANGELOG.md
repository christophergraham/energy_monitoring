# Changelog

The detector was built and tested live over a few days in November 2026. Each step was a response to a real
mistake in the house. See docs/LEARNINGS.md for why.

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
