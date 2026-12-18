# Test data: anomaly detection POC

Synthetic data with the same 25 columns as the sftk-airlines events CSV, plus 3 check-in columns (`departure_time`, `checkin.channel`, `checkin.failure_reason`).

- `data/baseline/`: 14 normal days (2026-11-30 to 2026-12-13), one CSV per day.
- `data/scenarios/`: S0 to S8 of 2026-12-14 (each a version of that day) and the combined S9 (S2 + S3 + S7) for the live runs on 2026-12-15, 2026-12-16 and 2026-12-17 (`<S>_<date>.csv`).
- `data/scenarios.csv`: what is injected, what detects it and the anomalous hours (ground truth).
- `generate.py`: `python3 generate.py --seed 7 --events-per-day 10000 --days 30`
- `check_detection.py`: `python3 check_detection.py data`

Assumptions: 3% of payment attempts end in seats_unavailable, 30% of searches return no results.
Local time UTC-6 in `timestamp`; `event.id` carries UTC milliseconds.
Names and emails are fictitious.
