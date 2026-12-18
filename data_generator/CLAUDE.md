# data_generator/

Generates the POC's synthetic data with the bizevents schema of `sftk-airlines-backend` (25 columns plus 3 for check-in, dotted names such as `event.type`; the Glue job turns them into underscores).

- `generate.py`: 14 normal days in `data/baseline/` and scenarios S0 to S8 in 4 sets (`--scenario-sets`, dates 2026-12-14 to 2026-12-17; each set holds alternate versions of its day) in `data/scenarios/`, plus `data/scenarios.csv` with the ground truth. Fixed seed per day (`f"{seed}-{i}"`) and per scenario (`f"{seed}-{S}"` in the first set, `f"{seed}-{S}-{date}"` in the others). In the extra sets the booking volume is adjusted so the day has the history's average row count (otherwise the check-in volume of some dates leaves `RowCount` 2-3 standard deviations low).
- `check_detection.py`: trains and scores locally with `ml/features.py` (the same code as AWS). Expected output: S4 flags 13-16 (JFK-LAX), S5 flags 9-11, S6 10-13 (check-in, `DOC_VALIDATION`, MEX), S7 15-18 (check-in, app); S0 to S3 and S8 without a model incident (Data Quality detects S1 and S8).
- `export_anomalies.py --date <set>`: Excel for the demo (`demo_backup/isolation_forest_anomalies_<set>.xlsx`, not versioned) with the model findings of S4 to S7, the hourly scores and each scenario's events, colored where the anomaly is.
- `data/` is not versioned; recreate it with `python generate.py`.

## Care when changing the generator

- Changing the normal-day logic or the seed changes the history: on AWS the backfill and the training must be repeated. Before changing, save the md5 of `data/baseline/*.csv` and check afterwards which ones changed.
- A scenario must move only what it intends to be detected. S4 deliberately does not change the booking conversion: if it did, it would move `flight_id` completeness and the mean price (see `tests/test_generator.py::test_s4_passes_data_quality_metrics`).
- Check-in: `checkin_events()` runs after the bookings with its own seed per flight, so it does not move the randomness of searches and bookings. A passenger is drawn completely before deciding which day they fall on, so they behave the same in any file.
- S1 cuts the file by whole hours (not random rows): random sampling breaks the check-in completed / pass pairs, and the model confuses it with S7.
- Assumptions: 3% of payments end in `seats_unavailable`, 30% of searches return no results, local time UTC-6 in `timestamp`, `event.id` with UTC milliseconds.
- After any change: `pytest` and `check_detection.py`.
