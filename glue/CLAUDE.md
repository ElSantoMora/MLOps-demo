# glue/

Glue ETL job `mlops-demo-etl` (Glue 5.1, Python 3.11, Spark 3.5, Iceberg).

- `etl_job.py`: solo corre dentro de Glue (importa `awsglue`, `awsgluedq`). Pasos: leer CSV de S3 → columnas con guion bajo + `total_price_num` + `booking_flight_id_complete` + `checkin_bp_has_checkin` (join con los `checkin.completed` del batch) + `checkin_in_window` → `EvaluateDataQuality` → scoring con el último modelo `Approved` (salvo `MODE=backfill`) → Iceberg `glue_catalog.mlops_demo.booking_events` (particionada por `batch_date`) o copia a `quarantine/` → `results/<JOB_RUN_ID>.json`.
- `dq.py`: lo que no depende de Spark (ruleset DQDL, parseo de `ruleOutcomes`, `correlation_id`, resumen). Se prueba en `tests/test_glue_dq.py`. Cambia aquí las reglas, no en `etl_job.py`.

## Argumentos del job

Fijos (Terraform): `--BUCKET --DATASET --DATABASE --MODEL_PACKAGE_GROUP`. Por run (`scripts/demo.py`): `--INPUT_KEY --BATCH_DATE --SCENARIO --MODE` (`backfill` | `scenario`).

## Lo que ya se aprendió en AWS

- `--JOB_RUN_ID` es reservado: no va en `getResolvedOptions`; se lee de `sys.argv` (`job_run_id()`).
- `CustomSQL` no es válido en Glue 5.1 con `EvaluateDataQuality`; usar columnas derivadas + `Mean`/`Completeness`.
- `DetectAnomalies` necesita 3 runs de historia; después responde `Passed` o `Failed` con un mensaje como "RowCount of 1200.0 is lower than the detected lower bound of 2805.0".
- El contexto `booking_events_dq` debe quedar fijo: la historia depende de él.
- Resultados publicados con `enableDataQualityResultsPublishing` (API `list-data-quality-results`) y métricas en CloudWatch; no salen en la pestaña de la tabla del catálogo.
- Un run tarda 2 a 3 min con 2 DPU; cada run fallido cuesta DPU del sandbox, así que valida local (tests, `py_compile`) antes de subir.

## Desplegar un cambio

El código se sube a `s3://<bucket>/scripts/glue/` con Terraform (`aws_s3_object`). Después de editar: tests → `terraform plan` (debe mostrar solo `aws_s3_object` actualizados) → pedir confirmación → `terraform apply`.
- Las columnas derivadas de check-in tienen un equivalente en pandas en `tests/test_generator.py::checkin_rule_values`; si cambias una, cambia la otra.
- Desde el 17 de diciembre el CSV trae 28 columnas: una tabla Iceberg creada con el esquema anterior rechaza el `append`. En un sandbox nuevo no pasa; en uno existente, borrar la tabla y repetir el backfill.
