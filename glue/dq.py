"""Partes del Glue job que no dependen de Spark: ruleset DQDL, lectura de resultados y resumen.

Se sube junto con ml/features.py como --extra-py-files y se prueba localmente con pytest.
"""
DQ_CONTEXT = "booking_events_dq"  # fijo entre runs: la historia de Anomaly Detection cuelga de este contexto

# Rules estáticas: si una falla, el batch va a quarantine/ y la severidad es high.
STATIC_RULES = [
    'IsComplete "event_id"',
    'IsUnique "event_id"',
    # Completitud de flight_id solo en booking.*: el Glue job agrega esta columna (1.0/0.0 en bookings,
    # null en el resto) y Mean ignora los null. CustomSQL no lo acepta Glue 5.1 ("Rule Type: CustomSQL is not valid").
    'Mean "booking_flight_id_complete" > 0.95',
    # Rango fijo y no DetectAnomalies: en los datos la media de un día normal (S0) cae fuera del rango
    # de la historia, y daría un falso positivo. S3 (x18) queda muy por encima.
    'Mean "total_price_num" between 100 and 1000',
    # Check-in (columnas que agrega el Glue job; null fuera de los eventos que aplican):
    # todo pase de abordar tiene un check-in completado de la misma reserva y vuelo en el batch (S8)...
    'Mean "checkin_bp_has_checkin" > 0.99',
    # ...y todo check-in empieza entre 24 h y 1 h antes de la salida.
    'Mean "checkin_in_window" > 0.99',
]
# Anomaly Detection: si una falla es anomalía (severidad medium, sin cuarentena).
# Solo RowCount: la completitud global de flight_id depende de la mezcla de eventos y se mueve en S0 y S4.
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
    """rows: filas de ruleOutcomes como dicts (Rule, Outcome, FailureReason, EvaluatedMetrics)."""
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
