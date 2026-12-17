import dq


def test_ruleset_has_rules_and_analyzers():
    rs = dq.ruleset()
    assert rs.startswith("Rules = [") and "Analyzers = [" in rs
    for r in dq.STATIC_RULES + dq.ANOMALY_RULES + dq.ANALYZERS:
        assert r in rs
    assert 'Mean "booking_flight_id_complete" > 0.95' in rs and "CustomSQL" not in rs
    assert 'Mean "checkin_bp_has_checkin" > 0.99' in rs and 'Mean "checkin_in_window" > 0.99' in rs


def test_rule_kinds():
    assert dq.rule_kind('DetectAnomalies "RowCount"') == "anomaly"
    assert dq.rule_kind('IsUnique "event_id"') == "rule"


def test_parse_outcomes_and_quarantine():
    rows = [{"Rule": 'IsComplete "event_id"', "Outcome": "Passed", "FailureReason": None,
             "EvaluatedMetrics": {"Column.event_id.Completeness": 1.0}},
            {"Rule": 'DetectAnomalies "RowCount"', "Outcome": "Failed", "FailureReason": "fuera de rango",
             "EvaluatedMetrics": {"Dataset.*.RowCount": 1200}}]
    rules = dq.parse_outcomes(rows)
    assert rules[1] == {"rule": 'DetectAnomalies "RowCount"', "kind": "anomaly", "outcome": "Failed",
                        "message": "fuera de rango", "metrics": {"Dataset.*.RowCount": 1200.0}}
    assert not dq.static_rule_failed(rules)  # S1: anomalía, sin cuarentena
    rules.append({"rule": 'IsUnique "event_id"', "kind": "rule", "outcome": "Failed", "message": "", "metrics": {}})
    assert dq.static_rule_failed(rules)


def test_summary_feeds_lambda():
    from incident import build_incident
    s = dq.build_summary(dataset="booking_events", batch_date="2026-12-14", scenario="S1", mode="scenario",
                         job_run_id="jr_0123456789abcdef", input_key="raw/scenarios/S1.csv", row_count=1200,
                         rules=[{"rule": 'DetectAnomalies "RowCount"', "kind": "anomaly", "outcome": "Failed",
                                 "message": "", "metrics": {}}],
                         model_finding=None, model_version=1, quarantined=False)
    assert s["correlation_id"] == "booking_events-2026-12-14-s1-89abcdef"
    assert build_incident(s, "t")["severity"] == "medium"
    assert build_incident({**s, "mode": "backfill"}, "t") is None
