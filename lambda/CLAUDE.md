# lambda/

Lambda `mlops-demo-incident` (Python 3.12, sin dependencias fuera de boto3).

- `handler.py`: recibe el evento de EventBridge `Glue Job State Change` (`SUCCEEDED`), lee `results/<jobRunId>.json`, escribe `incidents/<correlation_id>.json` y, si existe `SOBA_WEBHOOK_URL`, hace POST (un fallo del webhook se registra pero no tumba la Lambda: el incidente ya quedó en S3).
- `incident.py`: lógica pura y probada (`tests/test_lambda.py`). Devuelve `None` en runs de backfill o si no hay hallazgos.

## Contrato

- El esquema del incidente es el contrato con SOBA (`docs/plan.md`). Cambiar o quitar campos sube `schema_version` y se coordina con ese equipo; agregar campos opcionales es compatible.
- `severity` con reglas fijas: `high` si hay un `glue_dq_rule` fallido; `medium` si solo hay `glue_dq_anomaly` o `isolation_forest`.
- Los logs son JSON con `msg`, `component` y `correlation_id` (criterio de aceptación: todos los logs llevan `correlation_id`).

## Desplegar

Terraform empaqueta `handler.py` e `incident.py` con `archive_file`. `terraform plan` debe mostrar solo la función actualizada; pedir confirmación antes de `apply`.
