"""Lambda: recibe el evento SUCCEEDED del Glue job, lee su resumen y publica el incidente.

Variables de entorno:
  BUCKET            bucket del lakehouse (obligatoria)
  RESULTS_PREFIX    default "results/"
  INCIDENTS_PREFIX  default "incidents/"
  SOBA_WEBHOOK_URL  opcional; si existe, el incidente también se envía por HTTP POST
"""
import json
import logging
import os
import urllib.request
from datetime import datetime, timezone

import boto3

from incident import build_incident

log = logging.getLogger()
log.setLevel(logging.INFO)
s3 = boto3.client("s3")


def jlog(level, msg, **fields):
    """Logs estructurados en JSON; todos llevan correlation_id cuando existe."""
    log.log(level, json.dumps({"msg": msg, "component": "incident-lambda", **fields}, default=str))


def post_webhook(url, body, correlation_id):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Correlation-Id": correlation_id})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            jlog(logging.INFO, "webhook enviado", correlation_id=correlation_id, status=resp.status)
    except Exception as exc:  # el incidente ya quedó en S3; no se reintenta aquí
        jlog(logging.ERROR, "webhook falló", correlation_id=correlation_id, error=str(exc))


def handler(event, context=None):
    detail = event.get("detail", {})
    run_id, state = detail.get("jobRunId"), detail.get("state")
    if state != "SUCCEEDED" or not run_id:
        jlog(logging.INFO, "evento ignorado", job_run_id=run_id, state=state)
        return {"incident": None}

    bucket = os.environ["BUCKET"]
    key = f"{os.environ.get('RESULTS_PREFIX', 'results/')}{run_id}.json"
    summary = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    cid = summary.get("correlation_id")
    jlog(logging.INFO, "resumen leído", correlation_id=cid, job_run_id=run_id, key=key)

    detected_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    incident = build_incident(summary, detected_at)
    if incident is None:
        jlog(logging.INFO, "sin incidente", correlation_id=cid)
        return {"incident": None, "correlation_id": cid}

    out_key = f"{os.environ.get('INCIDENTS_PREFIX', 'incidents/')}{cid}.json"
    s3.put_object(Bucket=bucket, Key=out_key, Body=json.dumps(incident, indent=2).encode(),
                  ContentType="application/json")
    jlog(logging.WARNING, "incidente generado", correlation_id=cid, severity=incident["severity"],
         findings=len(incident["findings"]), key=out_key)

    if os.environ.get("SOBA_WEBHOOK_URL"):
        post_webhook(os.environ["SOBA_WEBHOOK_URL"], incident, cid)
    return {"incident": out_key, "correlation_id": cid, "severity": incident["severity"]}
