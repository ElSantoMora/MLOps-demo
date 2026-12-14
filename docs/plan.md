# POC MLOps: detección de anomalías en AWS (Etapa 1)

Dec 12, 2026 · @Santiago

## Objetivo y alcance

El lunes 14 de diciembre se muestra un flujo en AWS que detecta anomalías en datos ficticios de una aerolínea y genera un incidente estructurado. La presentación final es el 21 de diciembre.

| Dentro (nuestro equipo) | Fuera (otros compañeros) |
| --- | --- |
| Datos sintéticos y escenarios | Agentes LLM en SOBA |
| Lakehouse en S3 (Iceberg) y Glue Data Catalog | Tickets en ServiceNow |
| Reglas y Anomaly Detection con Glue Data Quality | Monitoreo de logs en Elasticsearch |
| Modelo custom en SageMaker con Model Registry |  |
| JSON de incidente, logs estructurados e IaC |  |

Mensaje para el cliente: las reglas detectan si el batch llegó mal; el modelo detecta comportamientos raros, como un pico de asientos no disponibles, que pasan todas las reglas.

## Arquitectura

```text
Generador de datos (Python, S0 a S5)
  -> S3 raw/ (un batch por día)
  -> Glue ETL job: rules, Anomaly Detection y scoring con el modelo
       -> Lakehouse Iceberg (Glue Data Catalog)
  -> EventBridge (job en estado SUCCEEDED)
  -> Lambda: arma el JSON de incidente y calcula severity
  -> SOBA (agente LLM) -> ServiceNow        [otros compañeros]

SageMaker training (Isolation Forest) -> Model Registry (versión Approved) -> Glue ETL job
Logs de Glue y Lambda -> CloudWatch Logs -> Elasticsearch   [otros compañeros]
```

El Glue job deja un resumen único; la Lambda lo convierte en un incidente para SOBA.

## Datos y escenarios

Los datos usan el esquema de eventos de `sftk-airlines-backend` con el que prueba el equipo de SOBA: un CSV por día, unos 3,000 eventos, seed fija.

Columnas principales: `timestamp`, `event.type`, `event.id`, `origin`, `destination`, `results_count`, `total_price`, `flight_id`. En total son 25. El Glue job cambia los puntos por guion bajo (`event_type`).

Hay 14 días normales (42,465 eventos) como historia y seis escenarios, cada uno una versión del día siguiente. Supuestos: 3% de pagos con `seats_unavailable` y 30% de búsquedas sin resultados.

| ID | Escenario | Inyección | Lo detecta | Resultado esperado |
| --- | --- | --- | --- | --- |
| S0 | Día normal | Ninguna | Nadie | Sin incidente |
| S1 | Carga incompleta | Llega 40% de las filas | `RowCount` | Incidente |
| S2 | Booking sin vuelo | 30% sin `flight_id` | `Completeness` | Incidente |
| S3 | Moneda equivocada | `total_price` x18 en 30% | Rule `Mean` de `total_price` (rango fijo) | Incidente |
| S4 | Asientos no disponibles | Pico en JFK-LAX, 13:00 a 17:00 (sin cambiar la conversión a booking) | Modelo | Incidente |
| S5 | Búsquedas sin resultados | Pico de 09:00 a 12:00 | Modelo | Incidente |

`scenarios.csv` guarda las horas anómalas (ground truth). El CSV original (286 eventos) solo sirve como referencia de formato: es muy chico para entrenar.

## Data Quality y modelo

**Glue Data Quality** corre dentro del Glue ETL job:

- Rules: `IsComplete "event_id"`, `IsUnique "event_id"`, completitud de `flight_id` > 0.95 solo en eventos `booking.*` (columna derivada `booking_flight_id_complete` con `Mean`; Glue 5.1 rechazó `CustomSQL`) y `Mean "total_price" between 100 and 1000`.
- Resultados publicados en Glue (API `list-data-quality-results`, contexto `booking_events_dq`) y como métricas en CloudWatch. No aparecen en la pestaña de la tabla del catálogo porque el job lee el CSV de S3.
- Anomaly Detection solo con `DetectAnomalies "RowCount"`. Revisión del 13 de diciembre: la completitud global de `flight_id` y la media de `total_price` de S0 quedan fuera del rango de la historia (falso positivo) y en S4 la completitud sube por el pico de bookings, así que esas dos no se usan con `DetectAnomalies`.
- Analyzers: `RowCount`, `Completeness "flight_id"`, `Mean "total_price"`.
- Anomaly Detection activado. Probar el modo FIXED, porque los datos sintéticos no tienen tendencia.
- Requiere al menos 3 data points ([AWS](https://docs.aws.amazon.com/glue/latest/dg/data-quality-anomaly-detection.html)); usamos 14.
- Una anomalía se incorpora como valor normal si no se da feedback. Antes de cada ensayo hay que excluirla o reconstruir la historia.

**Modelo custom:** Isolation Forest (scikit-learn).

- Unidad de análisis: ventanas de 1 hora.
- Features: `unav_count`, `unav_rate` (`seats_unavailable` entre pagos + 5) y `zero_rate` (búsquedas sin resultados entre búsquedas + 5).
- Umbral: percentil 2 del score de entrenamiento. Solo hay incidente con 2 o más horas seguidas marcadas.
- Entrenamiento en un SageMaker training job con los 14 días normales.
- El modelo se registra en Model Registry con sus métricas; el Glue job usa la última versión `Approved`.
- Scoring en batch dentro del Glue job, sin endpoint. Usar la misma versión de scikit-learn al entrenar y al hacer scoring: 1.4.2 (contenedor de SageMaker `1.4-2` y Glue 5.1 con `--additional-python-modules`).
- Cada ventana marcada lleva un score y la feature que más se desvía.

Prueba local (scikit-learn 1.9.1, repetida el 13 de diciembre con 1.4.2 y seeds 42, 1, 2 y 3 con el mismo resultado): marca las horas de S4 y S5 y no genera incidente en S0 a S3. La configuración se ajustó contra estos mismos escenarios; con datos reales hay que recalibrar.

Retraining automático y monitoreo de drift quedan como siguiente fase.

## Contrato de integración con SOBA (propuesta)

La Lambda siempre guarda el JSON en `s3://<bucket>/incidents/`. Si existe `SOBA_WEBHOOK_URL`, además lo envía por HTTP POST. Así la demo funciona aunque SOBA no esté listo.

```json
{
  "schema_version": "1.0",
  "correlation_id": "booking_events-2026-12-14-run-001",
  "detected_at": "2026-12-15T10:00:00Z",
  "dataset": "booking_events",
  "batch_date": "2026-12-14",
  "severity": "medium",
  "findings": [
    {
      "source": "isolation_forest",
      "model_version": 1,
      "anomalous_windows": ["13:00", "14:00", "15:00", "16:00"],
      "reason": "unav_rate",
      "top_route": "JFK-LAX",
      "sample": [{"event_id": "booking.seats_unavailable-<ms>"}]
    }
  ]
}
```

- `severity` la calcula la Lambda con reglas fijas, no el LLM: `high` si falla una rule estática (y el batch va a `quarantine/`), `medium` si solo hay anomalías (`DetectAnomalies` o modelo). Por eso S1 sale `medium`.
- `correlation_id` sirve para no duplicar tickets y para rastrear logs en Elasticsearch.
- La muestra lleva máximo 5 registros.

## Ambiente e IaC

Ambiente confirmado el 12 de diciembre: AI cloud sandbox de Pluralsight. Pasaron las pruebas de S3, IAM, CloudFormation, Glue con Data Quality, EventBridge, Lambda, un SageMaker training job y Model Registry.

| Tema | Límite publicado |
| --- | --- |
| Glue | 3 jobs, 4 DPU en total, 6 DPU-hours en job runs ([AWS sandbox](https://help.pluralsight.com/hc/en-us/articles/24425443133076-AWS-cloud-sandbox)) |
| Lambda e IAM | 10 functions y 10 roles |
| Regiones | `us-east-1` y `us-west-2` |
| SageMaker | Solo AI sandbox: 3 horas por sesión, 3 training jobs, sin GPU ([AI sandboxes](https://help.pluralsight.com/hc/en-us/articles/24564569570580-AI-sandboxes)) |
| Acceso al AI sandbox | Plan Skills Enterprise o AI + Data |

Los límites de Glue de la tabla son los publicados para el sandbox estándar; no hay cifras para el AI sandbox. La prueba usó el contenedor scikit-learn 1.2-1 y `ml.m5.large`. Falta probar Anomaly Detection: la documentación de AWS no dice en qué versiones de Glue funciona en ETL, así que es lo primero que se prueba en Glue 5.1.

**IaC:** Terraform (decidido el 13 de diciembre, en lugar de CloudFormation), con state local en `infra/` porque el sandbox es efímero. CDK se descarta porque su bootstrap crea roles adicionales.

- `deploy.sh`: `terraform apply` y sube scripts.
- `backfill.sh`: genera los 14 días, entrena, registra el modelo y construye la historia de Data Quality.
- `run_scenario.sh S1`: ejecuta un escenario.
- `destroy.sh`: borra los model packages (los crea el entrenamiento, no Terraform) y luego corre `terraform destroy`; el bucket usa `force_destroy`.

Al borrar el sandbox se pierden la historia y el modelo, por eso `backfill.sh` es obligatorio. Un run de prueba tardó 154 s con 2 DPU. A ese ritmo, 20 runs (14 de historia y 6 escenarios) suman unas 1.7 DPU-hours y los 14 del backfill unos 36 minutos, dentro de la sesión de 3 horas.

## Plan y criterios de aceptación

| Cuándo | Trabajo |
| --- | --- |
| Sábado 12 | Prueba de permisos, repo, CloudFormation base, generador de datos |
| Domingo 13 | Glue job con Data Quality, modelo, Lambda, backfill, escenarios |
| Lunes 14 | Demo parcial: S0, S1 y S4; acordar contrato con SOBA |
| 15 al 18 | Integración con SOBA, ServiceNow y Elasticsearch; S2 y S3 |
| 19 y 20 | Ensayo desde un ambiente vacío, screenshots y video de respaldo |
| Lunes 21 | Presentación |

La primera etapa está lista cuando:

- [ ] `deploy.sh` y `backfill.sh` levantan todo desde cero
- [ ] S0 no genera incidente
- [ ] S1 a S5 generan cada uno un JSON válido en `incidents/`
- [ ] El modelo marca las horas 13 a 16 en S4 y 9 a 11 en S5
- [ ] Todos los logs incluyen `correlation_id`
- [ ] `destroy.sh` no deja recursos activos

## Riesgos y pendientes

| Riesgo o pendiente | Plan |
| --- | --- |
| La sesión de 3 horas expira antes o durante la demo | Abrir sesión nueva y correr el backfill al menos 1 hora antes; video de respaldo |
| No se sabe cómo recibe datos SOBA | Llevar el lunes el contrato propuesto |
| Falsos positivos en S0 | Ajustar rules, variación de los datos y umbral del modelo |
| SageMaker tarda más de lo previsto | Entrenar local para el lunes y migrar después |
| ServiceNow y Elasticsearch sin definir | Confirmar el lunes quién provee las instancias |

## Instrucciones para Claude Code

1. Leer este documento completo y proponer un plan antes de escribir código.
2. Verificar en la documentación vigente de AWS la configuración de Anomaly Detection en Glue ETL y las versiones de Glue y scikit-learn.
3. Usar Python y Terraform, con region y nombres como variables. Usar scikit-learn 1.4.2 en el training job (contenedor 1.4-2) y en Glue 5.1.
4. Estructura del repo: `infra/`, `data_generator/`, `glue/`, `ml/`, `lambda/`, `scripts/`, `tests/`, `docs/`.
5. El generador ya está en `data_generator/` (`generate.py` y `check_detection.py`); agregar tests. Los CSV de `data_generator/data/` no se versionan: se crean con `python3 generate.py` desde esa carpeta. Después: infraestructura, Glue job, modelo, Lambda, scripts.
6. El Glue job valida, hace scoring, escribe en Iceberg y deja un resumen JSON en `results/`. Si falla una rule, el batch va a `quarantine/`.
7. EventBridge escucha el `SUCCEEDED` del Glue job y la Lambda lee ese resumen. Así un incidente reúne rules, anomalías y modelo.
8. Sin credenciales en el repo; roles con permisos mínimos.
9. Pedir confirmación antes de crear o borrar recursos en AWS.
