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
Generador de datos (Python, S0 a S8)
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

Los datos usan el esquema de eventos de `sftk-airlines-backend` con el que prueba el equipo de SOBA: un CSV por día, unos 3,000 eventos de búsqueda y reserva más unos 6,000 de check-in, seed fija.

Columnas principales: `timestamp`, `event.type`, `event.id`, `origin`, `destination`, `results_count`, `total_price`, `flight_id`. En total son 28: las 25 del backend y 3 de check-in (`departure_time`, `checkin.channel`, `checkin.failure_reason`). El Glue job cambia los puntos por guion bajo (`event_type`).

Hay 14 días normales como historia y nueve escenarios, cada uno una versión del día siguiente. Supuestos: 3% de pagos con `seats_unavailable` y 30% de búsquedas sin resultados.

### Check-in (agregado el 17 de diciembre)

Motivo: el equipo pidió demostrar una falla que todo el mundo entienda ("sin check-in no se aborda"). Es una falla de **proceso de negocio**: el servicio responde, pero un grupo de pasajeros no puede completar el check-in, y el monitoreo técnico no lo ve. No había referencia en el backend, así que los eventos los definimos nosotros con el mismo esquema de bizevents.

- Eventos: `checkin.started` → `checkin.documents_validated` (solo vuelos internacionales) → `checkin.seat_confirmed` → `checkin.completed` → `checkin.boarding_pass_issued`; o `checkin.failed` con `checkin.failure_reason` (`DOC_VALIDATION`, `SEAT_UNAVAILABLE`, `TIMEOUT`, `PAYMENT_PENDING`).
- Itinerario: un vuelo por ruta y día (mismo `flight_id` que las reservas), de 110 a 160 pasajeros, salida entre 06:00 y 22:45. A las 8 rutas se agregan MEX-JFK y MEX-LAX solo para check-in; internacionales son las que tocan MEX.
- Ventana: de 24 h a 1 h antes de la salida. Canal: app 45%, web 30%, kiosco 15% y mostrador 10% (estos dos solo en las últimas 3 h).
- Supuestos: 3% de intentos fallan, la mitad reintenta entre 10 y 40 min después, 2% abandona.
- El check-in se genera después de las reservas y con su propia semilla por vuelo: búsquedas y reservas de S0, S2 a S5 y la historia quedan idénticas a la versión anterior. Igual hay que repetir el backfill, porque cambian `RowCount` y el esquema.
- **S1 cambió:** antes eran filas al azar; ahora el archivo se corta y llegan las primeras horas completas (~40% de las filas). El muestreo al azar rompía las parejas check-in completado / pase de abordar y el modelo lo confundía con S7. Un archivo truncado es además el caso realista.

| ID | Escenario | Inyección | Lo detecta | Resultado esperado |
| --- | --- | --- | --- | --- |
| S0 | Día normal | Ninguna | Nadie | Sin incidente |
| S1 | Carga incompleta | El archivo se corta: llegan las primeras horas (~40% de las filas) | `RowCount` | Incidente |
| S2 | Booking sin vuelo | 30% sin `flight_id` | `Completeness` | Incidente |
| S3 | Moneda equivocada | `total_price` x18 en 30% | Rule `Mean` de `total_price` (rango fijo) | Incidente |
| S4 | Asientos no disponibles | Pico en JFK-LAX, 13:00 a 17:00 (sin cambiar la conversión a booking) | Modelo | Incidente |
| S5 | Búsquedas sin resultados | Pico de 09:00 a 12:00 | Modelo | Incidente |
| S6 | Check-in internacional bloqueado | 60% de intentos en vuelos desde MEX fallan por `DOC_VALIDATION`, 10:00 a 14:00 | Modelo (detector de check-in) | Incidente `medium` |
| S7 | Pase de abordar no emitido | En la app, el check-in se completa pero no se emite el pase, 15:00 a 19:00 | Modelo (detector de check-in) | Incidente `medium` |
| S8 | Pases sin check-in | 4% de los pasajeros recibe pase sin check-in completado | Rule `checkin_bp_has_checkin` | Incidente `high` + cuarentena |

**Juegos de escenarios para varias sesiones (17 de diciembre).** La cuenta permanente no se borra, así que cada escenario corrido queda en la historia. Se generan 4 juegos de S0 a S8 (2026-12-14 a 2026-12-17): mismas fallas, otra semilla y otra fecha, para que cada sesión de pruebas sea "un día nuevo" y no se mezcle en la tabla Iceberg. En los juegos extra el volumen de reservas se ajusta al promedio de la historia (8,767 filas), porque el check-in de algunas fechas dejaba `RowCount` 2-3 desviaciones abajo. Validación local: los 4 juegos dan el mismo resultado (S7 del 12-17 suma la hora 19). Uso acordado: 2026-12-14 ya corrido (respaldo), 2026-12-15 y 2026-12-17 para sesiones de prueba, **2026-12-16 para la demo del 21** (el más limpio).

- Solo S1 depende de la historia (`DetectAnomalies`); S2, S3 y S8 usan umbrales fijos y S4 a S7 un modelo que no cambia al correr escenarios.
- **Feedback a Data Quality:** cuando falla `DetectAnomalies`, `demo.py scenario` marca el perfil del run con `EXCLUDE` (`put_data_quality_profile_annotation`), para que la anomalía no entre a la historia y S1 se pueda repetir con otra fecha. Comprobado el 17 de diciembre con S1 del 2026-12-14: las 9 estadísticas del perfil quedaron con `InclusionAnnotation = EXCLUDE`.

`scenarios.csv` guarda las horas anómalas (ground truth). El CSV original (286 eventos) solo sirve como referencia de formato: es muy chico para entrenar.

## Data Quality y modelo

**Glue Data Quality** corre dentro del Glue ETL job:

- Rules: `IsComplete "event_id"`, `IsUnique "event_id"`, completitud de `flight_id` > 0.95 solo en eventos `booking.*` (columna derivada `booking_flight_id_complete` con `Mean`; Glue 5.1 rechazó `CustomSQL`) y `Mean "total_price" between 100 and 1000`.
- Rules de check-in (columnas derivadas en el Glue job, null fuera de los eventos que aplican):
  - `Mean "checkin_bp_has_checkin" > 0.99`: todo pase de abordar tiene un `checkin.completed` de la misma reserva y vuelo en el batch. Falla en S8 (0.96).
  - `Mean "checkin_in_window" > 0.99`: todo `checkin.started` cae entre 24 h y 1 h antes de la salida.
  - Pendiente: "todo check-in corresponde a una reserva existente". Las reservas del generador son para vuelos de 1 a 45 días después, así que no hay cruce dentro del batch; requiere leer la tabla Iceberg.
- Resultados publicados en Glue (API `list-data-quality-results`, contexto `booking_events_dq`) y como métricas en CloudWatch. No aparecen en la pestaña de la tabla del catálogo porque el job lee el CSV de S3.
- Anomaly Detection solo con `DetectAnomalies "RowCount"`. Revisión del 13 de diciembre: la completitud global de `flight_id` y la media de `total_price` de S0 quedan fuera del rango de la historia (falso positivo) y en S4 la completitud sube por el pico de bookings, así que esas dos no se usan con `DetectAnomalies`.
- Analyzers: `RowCount`, `Completeness "flight_id"`, `Mean "total_price"`, `Completeness "checkin_channel"`.
- Anomaly Detection activado. Probar el modo FIXED, porque los datos sintéticos no tienen tendencia.
- Requiere al menos 3 data points ([AWS](https://docs.aws.amazon.com/glue/latest/dg/data-quality-anomaly-detection.html)); usamos 14.
- Una anomalía se incorpora como valor normal si no se da feedback. Antes de cada ensayo hay que excluirla o reconstruir la historia.

**Modelo custom:** Isolation Forest (scikit-learn).

- Unidad de análisis: ventanas de 1 hora.
- **Un detector por proceso** (cambio del 17 de diciembre), cada uno con su Isolation Forest y su umbral, en el mismo `model.joblib`:
  - `booking`: `unav_count`, `unav_rate` (`seats_unavailable` entre pagos + 5) y `zero_rate` (búsquedas sin resultados entre búsquedas + 5).
  - `checkin`: `ci_fail_rate` (`checkin.failed` entre `checkin.started` + 5) y `ci_bp_gap` (check-ins completados sin pase entre completados + 5).
  - Por qué: con un solo modelo de 5 features, S6 (tasa de fallas de 0.02 a 0.37) no bajaba del umbral: una feature fuera de rango queda diluida entre las demás.
  - `model_finding` corre los dos y devuelve el hallazgo más alejado de su umbral (el contrato lleva uno solo). Agrega `detector`, y en check-in: `process`, `top_reason`, `top_channel`, `top_origin` (si concentran ≥60%), `affected_passengers` y `affected_flights`.
- Umbral: percentil 2 del score de entrenamiento. Solo hay incidente con 2 o más horas seguidas marcadas.
- Entrenamiento en un SageMaker training job con los 14 días normales.
- El modelo se registra en Model Registry con sus métricas; el Glue job usa la última versión `Approved`.
- Scoring en batch dentro del Glue job, sin endpoint. Usar la misma versión de scikit-learn al entrenar y al hacer scoring: 1.4.2 (contenedor de SageMaker `1.4-2` y Glue 5.1 con `--additional-python-modules`).
- Cada ventana marcada lleva un score y la feature que más se desvía.

Prueba local (scikit-learn 1.9.1, repetida el 13 de diciembre con 1.4.2 y seeds 42, 1, 2 y 3 con el mismo resultado): marca las horas de S4 y S5 y no genera incidente en S0 a S3. La configuración se ajustó contra estos mismos escenarios; con datos reales hay que recalibrar.

Prueba local del 17 de diciembre (con check-in, 1.4.2): con la seed 42, S4 marca 13-16, S5 9-11, S6 10-13 (`DOC_VALIDATION`, MEX, 91 pasajeros, 7 vuelos), S7 15-18 (canal app, 127 pasajeros) y S0 a S3 y S8 sin incidente del modelo. Con las seeds 1, 2 y 3 se detectan igual; en dos casos S6 o S7 suman la hora contigua, y con la seed 1 S6 marca además 06:00 y 07:00 (pocos check-ins a esa hora).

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
- Hallazgos de check-in (17 de diciembre): campos **opcionales** nuevos en el hallazgo del modelo (`detector`, `process`, `top_reason`, `top_channel`, `top_origin`, `affected_passengers`, `affected_flights`). No quitan ni cambian campos, así que `schema_version` sigue en 1.0; hay que avisar al equipo de SOBA. Ejemplo S6: `"reason": "ci_fail_rate", "top_reason": "DOC_VALIDATION", "top_origin": "MEX", "affected_passengers": 91`.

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

### Cuenta permanente `poc-airlines` (17 de diciembre)

Motivo: nos dieron una cuenta permanente (158711196925) para la POC, así que la historia de Data Quality y el modelo ya no se pierden cada 3 horas. El sandbox queda como plan B.

- **Región `us-east-1`**, aunque el perfil trae `us-east-2`: los demás recursos de la cuenta están en `us-east-1` y la imagen de scikit-learn de SageMaker ya está probada ahí.
- **Terraform con workspace `poc-airlines`** y `infra/env/poc-airlines.tfvars`. El state queda en `infra/terraform.tfstate.d/poc-airlines/` (local, no versionado); el workspace `default` sigue siendo el sandbox. Pendiente: mover el state de la cuenta permanente a un bucket S3.
- **Cuenta compartida:** hay buckets y Lambdas de otros proyectos; todo lo nuestro lleva el prefijo `mlops-demo`.
- **Bloqueo de IAM:** el permission set `data-management` permite S3, Glue, SageMaker, Lambda, EventBridge y CloudWatch, pero solo lectura en IAM. Terraform no puede crear los 3 roles y, sin `iam:PassRole`, no se puede asignar un rol al Glue job, a la Lambda ni al training job. Se pidió al administrador la política de `infra/permisos_despliegue.json` (roles `mlops-demo-*` y `PassRole` solo hacia Glue, Lambda y SageMaker).
- **Desplegado sin IAM:** bucket, código del Glue job, base del catálogo, Model Package Group y log group de la Lambda; datos subidos a `raw/`. Faltan los 3 roles, el Glue job, la Lambda, la regla de EventBridge y el entrenamiento.
- **IAM resuelto el 17 de diciembre:** el administrador agregó la política administrada `IAMFullAccess` al permission set (más amplia que la pedida). Sin reiniciar la sesión, el `apply` creó los 12 recursos restantes; la infraestructura está completa (21 recursos). Studio no está disponible en la cuenta: el modelo se muestra desde el training job y con `aws sagemaker list-model-packages`.
- **Credenciales:** el perfil tiene llaves temporales copiadas del portal de SSO (caducan); para renovarlas sin copiar a mano, configurar `aws configure sso`.

### Resultados en la cuenta permanente (17 de diciembre)

Backfill: 14 runs `SUCCEEDED` (92 a 244 s cada uno), training job con las mismas métricas que en local (umbral de reservas −0.7142, de check-in −0.6889, 339 ventanas) y modelo v1 `Approved`. Juego 2026-12-14:

| ID | Reglas fallidas | Modelo | Incidente |
| --- | --- | --- | --- |
| S0 | Ninguna | Sin hallazgo | Ninguno |
| S1 | `DetectAnomalies "RowCount"` (3,500 contra límite inferior de 8,525) | Sin hallazgo | `medium` |
| S2 | `Mean "booking_flight_id_complete" > 0.95` | Sin hallazgo | `high` + cuarentena |
| S3 | `Mean "total_price_num" between 100 and 1000` | Sin hallazgo | `high` + cuarentena |
| S4 | Ninguna | `booking`, 13-16, JFK-LAX, score −0.7861 | `medium` |
| S5 | Ninguna | `booking`, 9-11, `zero_rate` | `medium` |
| S6 | Ninguna | `checkin`, 10-13, `DOC_VALIDATION`, MEX, 91 pasajeros, 7 vuelos | `medium` |
| S7 | Ninguna | `checkin`, 15-18, canal app, 127 pasajeros, 13 vuelos | `medium` |
| S8 | `Mean "checkin_bp_has_checkin" > 0.99` | Sin hallazgo | `high` + cuarentena |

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
- [x] S0 no genera incidente
- [x] S1 a S8 generan cada uno un JSON válido en `incidents/` (17 de diciembre, cuenta permanente)
- [x] El modelo marca las horas 13 a 16 en S4, 9 a 11 en S5, 10 a 13 en S6 y 15 a 18 en S7
- [x] S8 sale `high` y en cuarentena por la rule de pases sin check-in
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
