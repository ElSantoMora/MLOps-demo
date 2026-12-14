"""Convierte el resumen del Glue job en el JSON de incidente para SOBA. Sin dependencias de AWS.

Resumen que deja el Glue job en results/<job_run_id>.json:
{
  "correlation_id": "booking_events-2026-12-14-s4-<run>",
  "dataset": "booking_events", "batch_date": "2026-12-14", "scenario": "S4", "job_run_id": "jr_...",
  "row_count": 3000, "quarantined": false,
  "rules": [{"rule": "IsComplete \"event_id\"", "kind": "rule" | "anomaly", "outcome": "Passed" | "Failed",
             "message": "..."}],
  "model": {... hallazgo de ml/features.py ...} | null
}
"""
SCHEMA_VERSION = "1.0"


def findings(summary):
    out = []
    for r in summary.get("rules", []):
        if r.get("outcome") != "Failed":
            continue
        source = "glue_dq_anomaly" if r.get("kind") == "anomaly" else "glue_dq_rule"
        out.append({"source": source, "rule": r["rule"], "message": r.get("message", "")})
    if summary.get("model"):
        out.append(summary["model"])
    return out


def severity(found):
    """Reglas fijas, no el LLM: high si falla una rule estática, medium si solo hay anomalías."""
    if any(f["source"] == "glue_dq_rule" for f in found):
        return "high"
    return "medium" if found else None


def build_incident(summary, detected_at):
    """Devuelve el incidente o None si no hay nada que reportar (S0, o runs del backfill)."""
    if summary.get("mode") == "backfill":
        return None
    found = findings(summary)
    if not found:
        return None
    return {
        "schema_version": SCHEMA_VERSION,
        "correlation_id": summary["correlation_id"],
        "detected_at": detected_at,
        "dataset": summary["dataset"],
        "batch_date": summary["batch_date"],
        "severity": severity(found),
        "quarantined": bool(summary.get("quarantined")),
        "findings": found,
    }
