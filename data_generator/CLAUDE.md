# data_generator/

Generates the POC's synthetic data with the bizevents schema of `sftk-airlines-backend` (25 columns plus 3 for check-in, dotted names such as `event.type`; the Glue job turns them into underscores).

- `generate.py`: 14 normal days in `data/baseline/`, scenarios S0 to S8 of 2026-12-14 (alternate versions of that day) and the combined S9 (`PARTS`: S2 + S3 + S7) on 2026-12-15 to 2026-12-17 (`--live-runs`, one per session) in `data/scenarios/`, plus `data/scenarios.csv` with the ground truth. Fixed seed per day (`f"{seed}-{i}"`) and per scenario (`f"{seed}-{S}"`; S9 `f"{seed}-S9-{date}"`). S9's row count is set to the history mean (bookings fill what S7 removes and what the check-in volume of the date changes), so `RowCount` passes. `has(scenario, part)` decides which failures a scenario injects.
- `check_detection.py`: trains and scores locally with `ml/features.py` (the same code as AWS). Expected output: S4 flags 13-16 (JFK-LAX), S5 flags 9-11, S6 10-13 (check-in, `DOC_VALIDATION`, MEX), S7 15-18 (check-in, app); S0 to S3 and S8 without a model incident (Data Quality detects S1 and S8).
- `export_anomalies.py`: one reference Excel per scenario CSV in `demo_backup/excel/` (not versioned). First sheet = the CSV unchanged, light red rows = model evidence, dark red cells = values that break a static rule; second sheet = expected result and the filters to find each anomaly in the CSV.
- `data/` is not versioned; recreate it with `python generate.py`.

## Care when changing the generator

- Changing the normal-day logic or the seed changes the history: on AWS the backfill and the training must be repeated. Before changing, save the md5 of `data/baseline/*.csv` and check afterwards which ones changed.
- A scenario must move only what it intends to be detected. S4 deliberately does not change the booking conversion: if it did, it would move `flight_id` completeness and the mean price (see `tests/test_generator.py::test_s4_passes_data_quality_metrics`).
- Check-in: `checkin_events()` runs after the bookings with its own seed per flight, so it does not move the randomness of searches and bookings. A passenger is drawn completely before deciding which day they fall on, so they behave the same in any file.
- S1 cuts the file by whole hours (not random rows): random sampling breaks the check-in completed / pass pairs, and the model confuses it with S7.
- Assumptions: 3% of payments end in `seats_unavailable`, 30% of searches return no results, local time UTC-6 in `timestamp`, `event.id` with UTC milliseconds.
- After any change: `pytest` and `check_detection.py`.
