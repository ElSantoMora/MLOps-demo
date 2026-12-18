# ml/

Custom model: Isolation Forest over 1-hour windows.

- `features.py`: **shared module**. Imported by `ml/train.py` (SageMaker), `glue/etl_job.py` (Terraform uploads it as `--extra-py-files`) and the tests. It may only depend on numpy, pandas and scikit-learn: Glue has no other libraries installed.
  - `normalize()` accepts dotted or underscored columns and adds `hour`.
  - `hourly_features()` → `unav_count`, `unav_rate` (`seats_unavailable` / (payments + 5)), `zero_rate` (searches with no results / (searches + 5)), `ci_fail_rate` (failures / (check-ins started + 5)), `ci_bp_gap` (completed without a pass / (completed + 5)).
- `DETECTORS`: one Isolation Forest per process (`booking`, `checkin`). The bundle stores `detectors[name]` with model, threshold and features. `COLUMNS` are the columns the Glue job passes to pandas.
  - `train()` returns a *bundle* dict: model, threshold (2nd percentile of the training score), means and standard deviations to pick the feature that deviates the most, scikit-learn version and metrics.
  - `model_finding()` returns the SOBA contract finding or `None`: the one from the detector furthest from its threshold. Check-in findings add `process`, `top_reason`, `top_channel`, `top_origin` (≥60%) and affected passengers/flights. An incident only happens with 2 or more consecutive flagged hours. `top_route` only if one route accounts for ≥30% of the events.
- `train.py`: SageMaker script mode (reads `SM_CHANNEL_TRAIN`, writes `model.joblib` and `metrics.json` to `SM_MODEL_DIR`); it also runs locally. Metrics are printed as `metric name=value` for the `MetricDefinitions` in `scripts/demo.py`.

## Rules

- scikit-learn 1.4.2 pinned (see the root CLAUDE.md). If it changes, it changes in all three places and the model is retrained.
- The bundle is serialized with joblib inside `model.tar.gz`; the Glue job expects the `model.joblib` file at the root of the tar.
- If you change features or the threshold: run `check_detection.py` with several seeds (`generate.py --seed 1/2/3 --out <tmp>`) and the tests. The calibration was done against these same scenarios; with real data it has to be recalibrated.
- Changes to the finding's keys affect the JSON contract with SOBA.
