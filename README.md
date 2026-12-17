# MLOps-demo: detección de anomalías en AWS

POC que detecta anomalías en datos ficticios de una aerolínea y genera un incidente estructurado (JSON) para que un agente LLM (SOBA) abra el ticket. El diseño completo, las decisiones y el calendario están en [docs/plan.md](docs/plan.md). El paso a paso para presentarla está en [docs/guion_demo.md](docs/guion_demo.md).

**Mensaje para el cliente:** las *rules* de Data Quality detectan si el batch llegó mal (por ejemplo, incompleto); el *modelo* detecta comportamientos raros que pasan todas las rules (por ejemplo, un pico de asientos no disponibles en una ruta).

## Cómo funciona

Cada día llega un CSV de eventos (búsquedas, bookings, pagos). Un Glue job lo valida con **Glue Data Quality**, lo puntúa con un **Isolation Forest** registrado en **SageMaker Model Registry**, lo guarda en un lakehouse **Iceberg** y deja un resumen. Cuando el job termina, **EventBridge** invoca una **Lambda** que convierte el resumen en un incidente con severidad.

```mermaid
flowchart LR
    GEN["Generador<br/>data_generator/"] -->|CSV por día| RAW[("S3 raw/")]
    RAW --> GLUE["Glue ETL job<br/>mlops-demo-etl"]
    subgraph GLUE_STEPS [Dentro del Glue job]
        DQ["Glue Data Quality<br/>rules + DetectAnomalies"]
        SCORE["Scoring<br/>Isolation Forest"]
    end
    GLUE --- DQ
    GLUE --- SCORE
    REG["SageMaker<br/>Model Registry"] -->|última versión Approved| SCORE
    GLUE -->|pasa las rules| ICE[("Iceberg<br/>mlops_demo.booking_events")]
    GLUE -->|falla una rule| QUA[("S3 quarantine/")]
    GLUE -->|siempre| RES[("S3 results/run.json")]
    GLUE -->|SUCCEEDED| EB["EventBridge"]
    EB --> LAMBDA["Lambda<br/>mlops-demo-incident"]
    RES --> LAMBDA
    LAMBDA --> INC[("S3 incidents/")]
    LAMBDA -.->|si SOBA_WEBHOOK_URL| SOBA["SOBA → ServiceNow<br/>(otro equipo)"]
    GLUE & LAMBDA -.->|logs JSON con correlation_id| CW["CloudWatch Logs<br/>→ Elasticsearch (otro equipo)"]
```

El modelo se entrena aparte, una vez por ambiente:

```mermaid
flowchart LR
    BASE[("S3 raw/baseline/<br/>14 días normales")] --> TJ["SageMaker training job<br/>scikit-learn 1.4-2"]
    TJ -->|model.tar.gz| MOD[("S3 models/")]
    MOD --> PKG["Model Registry<br/>mlops-demo-isolation-forest<br/>versión N, Approved"]
    PKG --> GLUE["Glue job (scoring)"]
```

### Qué detecta cada parte

| Detector | Qué revisa | Si falla |
| --- | --- | --- |
| Rules estáticas | `event_id` completo y único, `flight_id` presente en ≥95% de los eventos `booking.*`, media de `total_price` entre 100 y 1000 | Severidad `high` y el batch va a `quarantine/` |
| `DetectAnomalies "RowCount"` | Número de filas contra la historia de días anteriores (modo FIXED) | Severidad `medium` |
| Isolation Forest | Por hora: `unav_count`, `unav_rate` y `zero_rate`; incidente si hay 2 o más horas seguidas marcadas | Severidad `medium` |

### Escenarios

Hay 14 días normales (historia) y nueve escenarios del día siguiente (2026-12-14). La demo del lunes 14 usó S0, S1 y S4. El 17 de diciembre se validaron los nueve (S0 a S8, juego 2026-12-14) en la cuenta permanente; hay tres juegos más (2026-12-15 a 2026-12-17) para las siguientes sesiones (`run_scenario.sh S4 --date 2026-12-15`).

| ID | Inyección | Lo detecta | Resultado validado en AWS |
| --- | --- | --- | --- |
| S0 | Ninguna | Nadie | Sin incidente |
| S1 | El archivo se corta: llegan las primeras horas (~40% de las filas) | `DetectAnomalies "RowCount"` | Incidente `medium` ("RowCount of 3500.0 is lower than the detected lower bound of 8525.0"); el run se excluye de la historia con feedback |
| S2 | 30% de bookings sin `flight_id` | Rule de completitud | Incidente `high` + cuarentena |
| S3 | `total_price` x18 en el 30% | Rule de media de precio | Incidente `high` + cuarentena |
| S4 | Pico de `seats_unavailable` en JFK-LAX, 13:00 a 17:00 | Modelo | Incidente `medium`, horas 13 a 16 |
| S5 | Pico de búsquedas sin resultados, 09:00 a 12:00 | Modelo | Incidente `medium`, horas 9 a 11 |
| S6 | Check-in de vuelos desde MEX falla por `DOC_VALIDATION`, 10:00 a 14:00 | Modelo (detector de check-in) | Incidente `medium`, horas 10 a 13; `DOC_VALIDATION`, MEX, 91 pasajeros, 7 vuelos |
| S7 | La app no emite el pase de abordar, 15:00 a 19:00 | Modelo (detector de check-in) | Incidente `medium`, horas 15 a 18; canal app, 127 pasajeros, 13 vuelos |
| S8 | 4% de pases de abordar sin check-in completado | Rule `checkin_bp_has_checkin` | Incidente `high` + cuarentena |

## Servicios desplegados

Todo se crea con Terraform en `infra/` (región `us-east-1`, prefijo `mlops-demo`, perfil `sandbox`).

| Servicio | Recurso | Para qué |
| --- | --- | --- |
| S3 | `mlops-demo-<cuenta>-us-east-1` | Datos, código, lakehouse, resultados e incidentes |
| Glue Data Catalog | Base `mlops_demo`, tabla Iceberg `booking_events` (la crea el job) | Lakehouse |
| Glue | Job `mlops-demo-etl` (Glue 5.1, 2 workers G.1X) | Data Quality, scoring, escritura |
| SageMaker | Model Package Group `mlops-demo-isolation-forest` | Versiones del modelo |
| SageMaker | Training jobs `mlops-demo-train-*` (los crea `backfill.sh`) | Entrenamiento |
| EventBridge | Regla `mlops-demo-glue-succeeded` | Dispara la Lambda cuando el job termina bien |
| Lambda | `mlops-demo-incident` (Python 3.12) | Arma el JSON de incidente |
| CloudWatch Logs | `/aws-glue/jobs/output`, `/aws/lambda/mlops-demo-incident` | Logs estructurados |
| IAM | Roles `mlops-demo-glue`, `mlops-demo-incident-lambda`, `mlops-demo-sagemaker` | Permisos mínimos |

### Contenido del bucket

| Prefijo | Qué hay |
| --- | --- |
| `raw/baseline/`, `raw/scenarios/` | CSV de entrada |
| `scripts/glue/` | `etl_job.py`, `dq.py`, `features.py` (los sube Terraform) |
| `code/` | Código del training job |
| `models/` | Artefactos `model.tar.gz` y métricas |
| `lakehouse/` | Datos y metadata de Iceberg |
| `results/<job_run_id>.json` | Resumen de cada run del Glue job |
| `incidents/<correlation_id>.json` | Incidentes |
| `quarantine/<fecha>/<run>/` | Batches que fallaron una rule |

## Ejemplos de incidentes

Ambos son salidas reales de la demo en el sandbox. El contrato completo está en [docs/plan.md](docs/plan.md#contrato-de-integración-con-soba-propuesta).

**S1, carga incompleta (lo detecta Data Quality):**

```json
{
  "schema_version": "1.0",
  "correlation_id": "booking_events-2026-12-14-s1-03523c0d",
  "detected_at": "2026-12-14T03:19:21Z",
  "dataset": "booking_events",
  "batch_date": "2026-12-14",
  "severity": "medium",
  "quarantined": false,
  "findings": [
    {
      "source": "glue_dq_anomaly",
      "rule": "DetectAnomalies \"RowCount\"",
      "message": "RowCount of 1200.0 is lower than the detected lower bound of 2805.0."
    }
  ]
}
```

**S4, asientos no disponibles (lo detecta el modelo):**

```json
{
  "schema_version": "1.0",
  "correlation_id": "booking_events-2026-12-14-s4-d13db230",
  "detected_at": "2026-12-14T03:22:49Z",
  "dataset": "booking_events",
  "batch_date": "2026-12-14",
  "severity": "medium",
  "quarantined": false,
  "findings": [
    {
      "source": "isolation_forest",
      "model_version": 1,
      "anomalous_windows": ["13:00", "14:00", "15:00", "16:00"],
      "reason": "unav_count",
      "top_route": "JFK-LAX",
      "min_score": -0.7767,
      "threshold": -0.6854,
      "sample": [
        {"event_id": "booking.seats_unavailable-1797289127986"},
        {"event_id": "booking.seats_unavailable-1797288857379"}
      ]
    }
  ]
}
```

- `severity`: `high` si falla una rule estática (`source: glue_dq_rule`); `medium` si solo hay anomalías (`glue_dq_anomaly` o `isolation_forest`). La calcula la Lambda con reglas fijas, no el LLM.
- `correlation_id`: `<dataset>-<fecha>-<escenario>-<últimos 8 del job run>`. Aparece en todos los logs y sirve para no duplicar tickets.
- `sample`: hasta 5 eventos de las horas marcadas.

## Cómo correr la demo

Requisitos: Python 3.11, AWS CLI v2 con el perfil `sandbox`, Terraform ≥ 1.6 y Git Bash (Windows) o bash.

```bash
# Entorno local y pruebas
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # en Linux/Mac: .venv/bin/python
.venv/Scripts/python -m pytest

# Validar credenciales del sandbox
aws sts get-caller-identity --profile sandbox

# Demo en AWS (Git Bash)
scripts/deploy.sh            # terraform apply; pide "yes"
scripts/backfill.sh          # historia de DQ (14 runs) + entrenamiento y registro, ~45 min
scripts/run_scenario.sh S0   # luego S1 y S4
scripts/destroy.sh           # borra model packages y luego terraform destroy; pide "yes"
```

Importante:

- **Cada escenario se corre una sola vez por backfill.** Una anomalía sin feedback entra a la historia de Data Quality como valor normal. Para repetir la demo con resultados limpios: sesión nueva del sandbox, `deploy.sh` y `backfill.sh`.
- El sandbox de Pluralsight dura 3 horas y se borra. Correr el backfill al menos 1 hora antes de la demo.
- `backfill.sh` salta los días que ya terminaron bien, así que se puede reanudar. Para no gastar otro training job (el sandbox permite 3): `scripts/backfill.sh --training-job <nombre>`. Plan B sin SageMaker: `scripts/backfill.sh --local-train`.
- La Lambda puede tardar hasta ~1 minuto en escribir el incidente después de que el job termina.

## Dónde ver las salidas

### En la consola de AWS (us-east-1)

| Qué | Dónde |
| --- | --- |
| Runs del job, duración y errores | AWS Glue → ETL jobs → `mlops-demo-etl` → Runs |
| Logs del Glue job | CloudWatch → Log groups → `/aws-glue/jobs/output` (buscar `correlation_id`) y `/aws-glue/jobs/error` |
| Métricas de Data Quality | CloudWatch → Metrics (namespace de Glue Data Quality) |
| Resúmenes, incidentes y cuarentena | S3 → bucket `mlops-demo-<cuenta>-us-east-1` → `results/`, `incidents/`, `quarantine/` |
| Lakehouse | Athena → base `mlops_demo` → `select scenario, count(*) from booking_events group by 1` |
| Modelo | SageMaker → Model registry → `mlops-demo-isolation-forest` (métricas y metadata en cada versión) |
| Entrenamiento | SageMaker → Training jobs → `mlops-demo-train-*` |
| Lambda | Lambda → `mlops-demo-incident` → Monitor → logs de CloudWatch |
| Disparador | EventBridge → Rules → `mlops-demo-glue-succeeded` |

> Los resultados de Data Quality **no** aparecen en la pestaña "Data quality" de la tabla del Data Catalog: el job lee el CSV de S3, no una tabla del catálogo, así que los resultados quedan ligados al job y al contexto `booking_events_dq`. Se consultan con la CLI (abajo), en `results/` o en CloudWatch.

### Con AWS CLI

En Git Bash, anteponer `MSYS_NO_PATHCONV=1` a los comandos que llevan rutas como `/aws-glue/...`; si no, Git Bash las convierte en rutas de Windows.

```bash
B=mlops-demo-$(aws sts get-caller-identity --profile sandbox --query Account --output text)-us-east-1

# Runs del Glue job
aws glue get-job-runs --profile sandbox --job-name mlops-demo-etl \
  --query 'JobRuns[].[StartedOn,JobRunState,ExecutionTime,Arguments."--SCENARIO"]' --output table

# Resultados de Data Quality publicados en Glue
aws glue list-data-quality-results --profile sandbox --query 'Results[].[StartedOn,JobRunId,ResultId]' --output table
aws glue get-data-quality-result --profile sandbox --result-id <ResultId>

# Resumen de un run e incidentes
aws s3 ls s3://$B/results/ --profile sandbox
aws s3 cp s3://$B/results/<job_run_id>.json - --profile sandbox
aws s3 ls s3://$B/incidents/ --profile sandbox
aws s3 cp s3://$B/incidents/<correlation_id>.json - --profile sandbox

# Logs de la Lambda (todos llevan correlation_id)
MSYS_NO_PATHCONV=1 aws logs filter-log-events --profile sandbox \
  --log-group-name /aws/lambda/mlops-demo-incident --filter-pattern '"incidente generado"' \
  --query 'events[].message' --output text

# Versiones del modelo
aws sagemaker list-model-packages --profile sandbox --model-package-group-name mlops-demo-isolation-forest \
  --query 'ModelPackageSummaryList[].[ModelPackageVersion,ModelApprovalStatus,CreationTime]' --output table
```

## Estructura del repo

| Carpeta | Contenido |
| --- | --- |
| `data_generator/` | Datos sintéticos (14 días + escenarios S0 a S8) y prueba local del modelo |
| `ml/` | Features, entrenamiento y scoring del Isolation Forest (lo comparten SageMaker, Glue y los tests) |
| `glue/` | Glue ETL job y reglas de Data Quality |
| `lambda/` | Lambda que arma el JSON de incidente |
| `infra/` | Terraform: bucket, Glue, Lambda, EventBridge, Model Registry y roles |
| `scripts/` | `deploy.sh`, `backfill.sh`, `run_scenario.sh`, `destroy.sh` y `demo.py` (boto3) |
| `tests/` | Pruebas con pytest (no tocan AWS) |
| `docs/` | Plan, decisiones y contrato con SOBA |

Versiones fijadas: scikit-learn **1.4.2** debe ser igual en `requirements-dev.txt`, en `infra/variables.tf` (Glue) y en el contenedor de SageMaker `1.4-2`; si cambian por separado, el modelo puede no cargar.

Cada carpeta tiene un `CLAUDE.md` con el contexto para trabajar en ella con Claude Code.
