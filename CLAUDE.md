# CLAUDE.md

POC de MLOps en AWS: detecta anomalías en eventos sintéticos de una aerolínea con Glue Data Quality (rules + Anomaly Detection) y un Isolation Forest, y genera un JSON de incidente para SOBA (agente LLM de otro equipo). Lee `README.md` para el flujo y los diagramas, y `docs/plan.md` para el diseño, el contrato con SOBA y las decisiones.

Idioma del proyecto: español (código comentado, docs, mensajes de commit y respuestas al usuario).

## Reglas de trabajo

- **Pide confirmación antes de crear, modificar o borrar recursos en AWS** (terraform apply/destroy, start-job-run, training jobs, subir o borrar en S3). Leer (describe, list, get, logs) no necesita confirmación.
- Propón un plan antes de cambios grandes. `docs/plan.md` es la fuente de verdad del diseño: si una decisión cambia, actualízalo en el mismo commit.
- Sin credenciales en el repo. El acceso es por el perfil de AWS CLI `sandbox`.
- Commits en español; no hacer push sin que el usuario lo pida.

## Comandos

```bash
.venv/Scripts/python -m pytest                  # 50 tests, no tocan AWS (Linux/Mac: .venv/bin/python)
.venv/Scripts/python data_generator/check_detection.py data_generator/data   # prueba local del modelo
aws sts get-caller-identity --profile sandbox   # validar credenciales
scripts/deploy.sh | backfill.sh | run_scenario.sh S0 [--date 2026-12-15] | destroy.sh   # demo en AWS (Git Bash)
```

Los CSV de `data_generator/data/` no se versionan: `cd data_generator && python generate.py`.

## Arquitectura en una línea por pieza

- `data_generator/generate.py`: 14 días normales (2026-11-30 a 2026-12-13) + escenarios S0 a S8 (S6-S8 de check-in) en 4 juegos: 2026-12-14 a 2026-12-17, seed fija.
- `ml/features.py`: features por hora, entrenamiento, scoring y hallazgo del modelo. **Lo comparten** SageMaker (`ml/train.py`), el Glue job y los tests; cualquier cambio afecta a los tres.
- `glue/etl_job.py` + `glue/dq.py`: DQ → scoring con el último modelo `Approved` → Iceberg o `quarantine/` → `results/<job_run_id>.json`.
- EventBridge (`SUCCEEDED` del job) → `lambda/handler.py` lee el resumen → `lambda/incident.py` arma el incidente → `incidents/<correlation_id>.json` (+ webhook opcional `SOBA_WEBHOOK_URL`).
- `infra/`: Terraform, state local. `scripts/demo.py`: orquestación con boto3; lee nombres de `terraform output`.

## Decisiones que no hay que deshacer sin hablarlo

| Decisión | Por qué |
| --- | --- |
| scikit-learn 1.4.2 en tres lugares: `requirements-dev.txt`, `infra/variables.tf`, imagen SageMaker `1.4-2` en `scripts/demo.py` | El modelo se serializa con joblib; entrenar y hacer scoring con versiones distintas puede romperlo. Glue 6.0 (Python 3.13) no tiene wheel de 1.4.2 |
| Glue 5.1 | Python 3.11; Anomaly Detection confirmado funcionando ahí |
| Terraform, no CloudFormation | Decisión del usuario; sandbox efímero, state local |
| `severity`: `high` solo si falla una rule estática (y cuarentena); `medium` si solo hay anomalías | Acordado con el usuario. S1 sale `medium` |
| `DetectAnomalies` solo sobre `RowCount` | La completitud global de `flight_id` y la media de precio de S0 caen fuera del rango de la historia (falso positivo), y S4 movía la completitud |
| Completitud de `flight_id` en `booking.*` como `Mean "booking_flight_id_complete"` | Glue 5.1 rechaza `CustomSQL` ("Rule Type: CustomSQL is not valid") |
| `--JOB_RUN_ID` se lee de `sys.argv` | Glue lo reserva; pedirlo en `getResolvedOptions` falla con "conflicting option string" |
| El pico de S4 no cambia la conversión a booking | Así S4 pasa todas las métricas de DQ y solo lo detecta el modelo (mensaje de la demo) |
| Un Isolation Forest por proceso (`booking`, `checkin`) en el mismo bundle | Con un solo modelo, la falla de check-in de S6 quedaba diluida entre 5 features y no cruzaba el umbral |
| Contexto DQ fijo `booking_events_dq` | La historia de Anomaly Detection cuelga de él; cambiarlo obliga a repetir el backfill |
| Contrato JSON del incidente (`schema_version` 1.0) | Lo consume SOBA; cambios de campos se coordinan con ese equipo y suben `schema_version` |

## Trampas conocidas

- **Historia de Data Quality:** una anomalía sin feedback queda como normal. `demo.py scenario` marca con `EXCLUDE` el perfil de DQ del run cuando falla `DetectAnomalies` (también `demo.py dq-feedback <run_id>`). Cada sesión de pruebas usa un juego de fechas distinto (`--date`).
- **Límites del sandbox (Pluralsight AI sandbox):** sesión de 3 h, 3 training jobs, Glue 4 DPU y ~6 DPU-hours, 10 roles y 10 Lambdas, regiones `us-east-1`/`us-west-2`. Un run de Glue ≈ 2-3 min con 2 DPU.
- `backfill.sh` salta días ya hechos (`SUCCEEDED` en modo backfill) y acepta `--training-job <nombre>` para reusar un entrenamiento y `--local-train` como plan B.
- Glue tarda unos segundos en liberar un run (`ConcurrentRunsExceeded`); `demo.py` reintenta.
- La Lambda puede tardar ~65 s en escribir el incidente; `demo.py` espera hasta 3 min.
- Los resultados de DQ no aparecen en la pestaña de la tabla del catálogo (el job lee el CSV de S3): usar `aws glue list-data-quality-results`, `results/` o CloudWatch.
- La documentación de AWS no lista qué versiones de Glue soportan Anomaly Detection en ETL; se verificó en la práctica con 5.1.

## Entorno Windows de esta máquina

- Shell principal PowerShell; los `.sh` corren en Git Bash (`.gitattributes` fuerza LF).
- `aws` y `terraform` pueden no estar en el PATH de la sesión de Claude: `C:\Users\<usuario>\AppData\Local\Programs\Amazon\AWSCLIV2\aws.exe` y `C:\Program Files\terraform_1.17.3_windows_amd64\terraform.exe`. En Git Bash: `export PATH="$PATH:/c/Users/<usuario>/AppData/Local/Programs/Amazon/AWSCLIV2:/c/Program Files/terraform_1.17.3_windows_amd64"`.
- En Git Bash, rutas como `/aws/lambda/...` se convierten en rutas de Windows: anteponer `MSYS_NO_PATHCONV=1`.
- Python del venv: `.venv/Scripts/python`. Para salida con acentos: `PYTHONIOENCODING=utf-8`.

## Fuera de alcance (otros equipos o siguiente fase)

Agente SOBA, ServiceNow, Elasticsearch, retraining automático y monitoreo de drift.
