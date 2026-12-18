"""Parts of the Glue job that do not depend on Spark: DQDL ruleset, result parsing and summary.

Uploaded together with ml/features.py as --extra-py-files and tested locally with pytest.
"""
DQ_CONTEXT = "booking_events_dq"  # fixed across runs: the Anomaly Detection history hangs off this context

# Static rules: if one fails, the batch goes to quarantine/ and the severity is high.
STATIC_RULES = [
    'IsComplete "event_id"',
    'IsUnique "event_id"',
    # flight_id completeness on booking.* only: the Glue job adds this column (1.0/0.0 on bookings,
    # null elsewhere) and Mean ignores nulls. Glue 5.1 does not accept CustomSQL ("Rule Type: CustomSQL is not valid").
    'Mean "booking_flight_id_complete" > 0.95',
    # Fixed range rather than DetectAnomalies: in the data, the mean of a normal day (S0) falls outside
    # the history's range and would give a false positive. S3 (x18) lands far above it.
    'Mean "total_price_num" between 100 and 1000',
    # Check-in (columns added by the Glue job; null outside the events they apply to):
    # every boarding pass has a completed check-in for the same booking and flight in the batch (S8)...
    'Mean "checkin_bp_has_checkin" > 0.99',
    # ...and every check-in starts between 24 h and 1 h before departure.
    'Mean "checkin_in_window" > 0.99',
]
# Anomaly Detection: a failure here is an anomaly (severity medium, no quarantine).
# RowCount only: the global completeness of flight_id depends on the event mix and moves in S0 and S4.
ANOMALY_RULES = [
    'DetectAnomalies "RowCount"',
]
ANALYZERS = ['RowCount', 'Completeness "flight_id"', 'Mean "total_price_num"',
             'Completeness "checkin_channel"']
DQ_OPTIONS = {"observations.scope": "ALL", "observations.mode": "FIXED"}


def ruleset():
    rules = ",\n    ".join(STATIC_RULES + ANOMALY_RULES)
    analyzers = ",\n    ".join(ANALYZERS)
    return f"Rules = [\n    {rules}\n]\nAnalyzers = [\n    {analyzers}\n]"


def rule_kind(rule):
    return "anomaly" if rule.strip().startswith("DetectAnomalies") else "rule"


def parse_outcomes(rows):
    """rows: ruleOutcomes rows as dicts (Rule, Outcome, FailureReason, EvaluatedMetrics)."""
    out = []
    for r in rows:
        rule = r.get("Rule", "")
        metrics = r.get("EvaluatedMetrics") or {}
        out.append({"rule": rule, "kind": rule_kind(rule), "outcome": r.get("Outcome", ""),
                    "message": r.get("FailureReason") or "",
                    "metrics": {k: float(v) for k, v in metrics.items() if v is not None}})
    return out


def static_rule_failed(rules):
    return any(r["kind"] == "rule" and r["outcome"] == "Failed" for r in rules)


def correlation_id(dataset, batch_date, scenario, job_run_id):
    return f"{dataset}-{batch_date}-{scenario.lower()}-{job_run_id[-8:]}"


def build_summary(*, dataset, batch_date, scenario, mode, job_run_id, input_key, row_count,
                  rules, model_finding, model_version, quarantined):
    return {
        "correlation_id": correlation_id(dataset, batch_date, scenario, job_run_id),
        "dataset": dataset, "batch_date": batch_date, "scenario": scenario, "mode": mode,
        "job_run_id": job_run_id, "input_key": input_key, "row_count": row_count,
        "quarantined": quarantined, "model_version": model_version,
        "rules": rules, "model": model_finding,
    }
