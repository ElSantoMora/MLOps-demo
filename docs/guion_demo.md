# Guion de la demo: detección de anomalías en AWS

Duración: ~40 minutos más preguntas. Audiencia: cliente y equipos de SOBA, ServiceNow y Elasticsearch.
Ambiente: cuenta permanente `poc-airlines` (158711196925), región `us-east-1`. Actualizado el 17 de diciembre con los resultados reales de esa cuenta.

**Idea central (repetirla al inicio y al cierre):**
> Las reglas detectan si el batch llegó mal. El modelo detecta comportamientos raros que pasan todas las reglas, como pasajeros que no pueden hacer check-in. Y todo termina en un incidente estructurado, con severidad y trazabilidad, listo para que un agente abra el ticket.

| # | Bloque | Min | Se muestra |
| --- | --- | --- | --- |
| 0 | Preparación (antes de la reunión) | — | — |
| 1 | El problema | 2 | Nada (solo hablar) |
| 2 | Arquitectura | 3 | Diagrama del README |
| 3 | Los datos y los escenarios | 3 | S3 `raw/`, tabla de escenarios |
| 4 | Lo que se preparó antes: historia y modelo | 4 | Glue runs, training job, versión del modelo |
| 5 | S0: un día normal | 3 | Run en vivo, resumen, sin incidente |
| 6 | S1: llega un batch incompleto | 4 | Run en vivo, pestaña Data quality, incidente |
| 7 | S4: algo raro que pasa todas las reglas | 6 | Run en vivo, resultado del modelo, Athena |
| 8 | S6: pasajeros que no pueden hacer check-in | 6 | Run en vivo, incidente de check-in, Athena |
| 9 | Trazabilidad | 3 | CloudWatch Logs Insights con `correlation_id` |
| 10 | Integración y siguientes pasos | 3 | Contrato con SOBA |
| 11 | Preguntas | — | — |

---

## 0. Preparación

**Por qué importa:** la cuenta es permanente, así que la historia de Data Quality y el modelo ya están listos (no hace falta backfill). Pero cada juego de escenarios se corre una sola vez: hay 4 juegos con fechas distintas y cada sesión usa uno.

| Juego (`--date`) | Uso |
| --- | --- |
| 2026-12-14 | Ya corrido el 17 de diciembre (S0 a S8). Sus incidentes quedan en S3 como **respaldo** |
| 2026-12-15 | Sesión de pruebas con el equipo |
| **2026-12-16** | **Demo del 21** (el más limpio: todos los escenarios marcan exactamente sus horas) |
| 2026-12-17 | Sesión extra o ensayo (S7 marca además las 19:00) |

| Cuándo | Qué |
| --- | --- |
| T-60 min | Renovar las llaves del perfil `poc-airlines` (portal de AWS → *Access keys*, o `aws sso login` si ya se configuró SSO). Validar: `aws sts get-caller-identity --profile poc-airlines`. Deben durar al menos 2 horas |
| T-50 min | En la terminal: `$env:AWS_PROFILE = "poc-airlines"` y `terraform -chdir=infra workspace show` debe decir `poc-airlines` (los scripts leen los nombres de ahí) |
| T-45 min | Confirmar que el juego de la demo no se ha corrido: `aws s3 ls s3://mlops-demo-158711196925-us-east-1/incidents/ \| findstr 2026-12-16` no debe mostrar nada |
| T-30 min | Abrir las pestañas de la consola (lista abajo) en **N. Virginia (us-east-1)**. La cuenta es compartida: filtrar por `mlops-demo` |
| T-15 min | Athena: probar la consulta del bloque 7 con el juego 2026-12-14. Si la consola pide ubicación de resultados y no deja guardarla (el permission set no tiene `athena:UpdateWorkGroup`), pedirla al administrador o usar el respaldo de la tabla del guion |
| T-10 min | Logs Insights: seleccionar los grupos `/aws-glue/jobs/output` y `/aws/lambda/mlops-demo-incident` |
| T-5 min | Tener a mano el respaldo: incidentes del 2026-12-14 en `incidents/`, screenshots y los JSON del README |

**Pestañas abiertas en el orden en que se usan:**

1. README en GitHub (diagrama)
2. S3 → bucket `mlops-demo-158711196925-us-east-1`
3. AWS Glue → ETL jobs → `mlops-demo-etl` → Runs
4. SageMaker AI → Training → Training jobs → `mlops-demo-train-20261217-194432`
5. Athena → editor de consultas, base `mlops_demo`
6. CloudWatch → Logs Insights
7. Lambda → `mlops-demo-incident` → Monitor
8. Terminal (PowerShell) en la raíz del repo, con `AWS_PROFILE` definido

Studio de SageMaker no está disponible en la cuenta: la versión registrada del modelo se muestra por CLI (bloque 4).

**Comandos de la demo** (desde PowerShell; corren en Git Bash por debajo):

```powershell
bash scripts/run_scenario.sh S0 --date 2026-12-16
```

**Truco de tiempo:** cada escenario tarda 2 a 4 min en Glue y alrededor de 1 min más en la Lambda. Lanzarlo **al inicio** de su bloque y explicar mientras corre.

---

## 1. El problema (2 min)

**Qué decir:**
- Una aerolínea recibe todos los días miles de eventos: búsquedas, reservas, pagos y check-in.
- Hay dos tipos de problemas distintos:
  - **El batch llegó mal:** incompleto, con campos vacíos o con precios en otra moneda. Se detecta con reglas.
  - **El negocio se comporta raro:** de pronto muchos clientes no encuentran asiento en una ruta, o los pasajeros de un vuelo internacional no pueden completar su check-in. Los datos están "bien formados" y pasan cualquier regla, pero algo está pasando.
- El caso del check-in lo entiende cualquiera: **sin check-in no se aborda**. Y el sistema puede estar "arriba", respondiendo sin errores, mientras un grupo de pasajeros no logra terminar. El monitoreo técnico no lo ve.
- Hoy eso lo descubre una persona tarde. La POC lo detecta automáticamente y genera un incidente que un agente (SOBA) convierte en ticket.

**Pregunta para enganchar:** "¿Cuánto tardan hoy en enterarse de que los pasajeros de una ruta no pueden hacer check-in?"

## 2. Arquitectura (3 min)

**Mostrar:** el diagrama del flujo en el README.

**Qué decir, siguiendo el diagrama de izquierda a derecha:**
1. Cada día llega un CSV a S3 (`raw/`).
2. Un **Glue job** hace todo el procesamiento en un paso:
   - **Glue Data Quality**: reglas fijas y detección de anomalías contra la historia.
   - **Modelo propio** (Isolation Forest) entrenado en **SageMaker** y versionado en **Model Registry**. El job lo descarga y lo ejecuta en el mismo paso: no hay endpoint encendido.
   - Guarda los datos buenos en un **lakehouse Iceberg** consultable con Athena; los malos van a cuarentena.
3. Cuando el job termina, **EventBridge** dispara una **Lambda** que arma el incidente.
4. El incidente queda en S3 y, cuando SOBA esté listo, se envía por webhook.

**Remarcar:**
- **Serverless:** no hay servidores ni endpoints prendidos; se paga por ejecución.
- **Todo es código:** Terraform crea el ambiente completo (21 recursos). El mismo código levanta un sandbox o esta cuenta permanente.
- La **severidad** la decide la Lambda con reglas fijas, no el LLM: es auditable.

## 3. Los datos y los escenarios (3 min)

**Mostrar:** S3 → `raw/baseline/` (14 archivos) y `raw/scenarios/` (36 archivos: 9 escenarios × 4 fechas). Luego la tabla de escenarios del README.

**Qué decir:**
- Los datos son sintéticos, pero usan **el mismo esquema** que el backend de la aerolínea con el que prueba el equipo de SOBA, más 3 columnas de check-in que definimos nosotros (28 en total). Unos 9,000 eventos por día: ~3,000 de búsqueda y reserva y ~5,800 de check-in.
- El check-in sigue el proceso real: inicio → validación de documentos (vuelos internacionales) → asiento → check-in completado → pase de abordar, o una falla con su motivo. Por canal: app, web, kiosco y mostrador.
- Hay **14 días normales** que sirven de historia y **9 versiones de cada día de prueba**, cada una con un problema inyectado. Así se sabe exactamente qué debería detectarse (ground truth).
- Hoy se muestran cuatro: **S0** (normal), **S1** (lo detectan las reglas), **S4** y **S6** (solo los detecta el modelo).

## 4. Lo que se preparó antes: historia y modelo (4 min)

**Mostrar:**
1. **Glue → Runs:** los 14 runs del backfill (`--MODE backfill` en *Input arguments*), todos `Succeeded`, de 2 a 4 minutos cada uno.
2. **SageMaker AI → Training jobs → `mlops-demo-train-20261217-194432`:** `Completed` en 90 s, imagen scikit-learn 1.4-2, instancia `ml.m5.large` sin GPU. Pestaña **Metrics**: `threshold` = −0.7142 (reservas), `checkin_threshold` = −0.6889 (check-in), `train_windows` = 339 horas, `train_days` = 14.
3. **La versión aprobada**, en la terminal:
   ```powershell
   aws sagemaker list-model-packages --model-package-group-name mlops-demo-isolation-forest --query "ModelPackageSummaryList[].[ModelPackageVersion,ModelApprovalStatus]" --output table
   ```
   Resultado: versión `1`, `Approved`.

**Qué decir:**
- **Data Quality necesita historia** para saber qué es normal. Por eso corrimos el job 14 veces, una por día. Desde el cuarto día ya puede decir si un valor es anómalo.
- El **modelo** son **dos detectores**, uno por proceso de negocio:
  - **Reservas:** cuántos pagos fallan por asiento no disponible, qué proporción representan y qué proporción de búsquedas no encuentra vuelos.
  - **Check-in:** qué proporción de intentos falla y cuántos check-ins completados no reciben pase de abordar.
  - Separarlos fue una decisión de diseño: con un solo modelo, la falla de check-in quedaba diluida entre las señales de reservas y no se detectaba.
- El modelo queda **versionado y aprobado** en Model Registry. El Glue job siempre usa la última versión aprobada: para cambiar de modelo, se registra y se aprueba uno nuevo, sin tocar el pipeline.
- Las métricas del training job en AWS son **idénticas** a las de la prueba local: el mismo código corre en los dos lados.

## 5. S0: un día normal (3 min)

**Lanzar al inicio del bloque:** `bash scripts/run_scenario.sh S0 --date 2026-12-16`

**Mientras corre, explicar las reglas de Data Quality** (ver `README.md`, "Qué detecta cada parte"):
- `event_id` completo y único.
- `flight_id` presente en las reservas.
- Precio promedio en un rango razonable.
- Todo pase de abordar tiene un check-in completado, y todo check-in empieza entre 24 h y 1 h antes del vuelo.
- Número de filas comparado con la historia (Anomaly Detection).

**Mostrar el resultado:**
1. Glue → Runs → el run de S0 → pestaña **Data quality**: las 7 reglas en *Passed*.
2. S3 → `results/<run>.json`: todas las reglas `Passed` y `"model": null`.
3. S3 → `incidents/`: **no hay nada nuevo** (el script espera 3 minutos y lo confirma).

**Qué decir:**
- "Este es tal vez el resultado más importante: **un día normal no genera ruido.** Un sistema que alerta todos los días termina ignorado."
- Durante el diseño **quitamos dos detectores** que daban falsos positivos en días normales. Fue una decisión consciente para que la alerta sea creíble.

## 6. S1: llega un batch incompleto (4 min)

**Lanzar al inicio del bloque:** `bash scripts/run_scenario.sh S1 --date 2026-12-16`

**Mientras corre, explicar:**
- El archivo se cortó a media carga: solo llegaron las primeras horas del día (~40% de las filas).
- Ninguna regla fija lo atrapa, porque nadie escribió "deben llegar al menos 8,500 filas". **Glue lo aprendió de la historia.**

**Mostrar el resultado:**
1. Glue → Runs → el run de S1 → pestaña **Data quality**: `DetectAnomalies "RowCount"` en *Failed*, las demás en *Passed*.
2. S3 → `incidents/booking_events-2026-12-16-s1-*.json`. Abrirlo y leer:
   - `"source": "glue_dq_anomaly"`
   - `"message": "RowCount of 3482.0 is lower than the detected lower bound of …"` (en el ensayo del 17: 3,500 contra un límite de 8,525)
   - `"severity": "medium"`
3. En la terminal, la línea del script: **"feedback a Data Quality: run … excluido de la historia"**.

**Qué decir:**
- El mensaje es **legible por una persona y por un LLM**: dice qué se midió, cuál era el límite y cuánto llegó.
- **Severidad:** si falla una regla fija (datos corruptos), es `high` y el batch va a cuarentena para que no contamine el lakehouse. Si es una anomalía estadística, es `medium`.
- **Feedback:** si nadie le dice a Glue que eso fue una anomalía, la incorpora como "normal" y la próxima vez ya no la detecta. El pipeline marca ese run como excluido de la historia automáticamente. En producción ese paso lo confirmaría una persona o el agente.

## 7. S4: algo raro que pasa todas las reglas (6 min) ★ momento clave

**Lanzar al inicio del bloque:** `bash scripts/run_scenario.sh S4 --date 2026-12-16`

**Mientras corre, explicar:**
- Entre la 1 y las 5 de la tarde, en la ruta **Nueva York → Los Ángeles**, muchos pagos fallan porque el asiento ya no está disponible. Puede ser un problema de inventario, una integración caída o un bug.
- **El batch está perfecto:** mismo número de filas, todos los campos llenos, precios normales. **Ninguna regla lo va a detectar.**

**Mostrar el resultado:**
1. Glue → Runs → el run de S4 → pestaña **Data quality**: **las 7 reglas en *Passed***. Data Quality no ve nada.
2. S3 → `results/<run>.json` → sección `"model"`. Aquí está el resultado del modelo (no aparece en la pestaña de Data quality porque es código propio, no una regla de Glue):
   - `"model_version": 1` y `"detector": "booking"`
   - `"anomalous_windows": ["13:00", "14:00", "15:00", "16:00"]`: exactamente las horas inyectadas.
   - `"top_route": "JFK-LAX"`: dónde mirar.
   - `"reason": "unav_count"`: qué señal disparó la alerta.
   - `"min_score"` (≈ −0.79) contra `"threshold"` (−0.7142): qué tan lejos de lo normal quedó la peor hora.
   - `"sample"`: 5 eventos concretos para que el agente o el analista vaya directo al dato.
3. S3 → `incidents/booking_events-2026-12-16-s4-*.json`: el mismo hallazgo con `"severity": "medium"`.
4. **Athena (visual de impacto):** comparar S0 y S4 hora por hora.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hora,
          count_if(scenario = 'S0' AND event_type = 'booking.seats_unavailable') AS s0_normal,
          count_if(scenario = 'S4' AND event_type = 'booking.seats_unavailable') AS s4_pico
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-16' AND scenario IN ('S0', 'S4')
   GROUP BY 1
   ORDER BY 1;
   ```
   Resultado esperado con el juego 2026-12-16 (filas clave):

   | hora | s0_normal | s4_pico |
   | --- | --- | --- |
   | 12 | 0 | 0 |
   | **13** | 0 | **13** |
   | **14** | 0 | **11** |
   | **15** | 0 | **10** |
   | **16** | 1 | **9** |
   | 17 | 0 | 0 |

   Señalar que fuera de 13 a 16 ambos escenarios andan entre 0 y 1, y que en esas cuatro horas S4 se dispara: son las mismas horas que marcó el modelo.

**Qué decir:**
- "Esto es lo que las reglas no pueden hacer: **detectar un comportamiento**, no un dato mal formado."
- El modelo no solo dice "hay algo raro": dice **cuándo, dónde y por qué**, que es lo que necesita quien va a investigar.
- Solo alerta si hay **2 o más horas seguidas** raras: una hora aislada puede ser ruido.

## 8. S6: pasajeros que no pueden hacer check-in (6 min) ★ el caso que todos entienden

**Lanzar al inicio del bloque:** `bash scripts/run_scenario.sh S6 --date 2026-12-16`

**Mientras corre, explicar:**
- De 10:00 a 14:00 falla la **validación de documentos** en los vuelos internacionales que salen de la Ciudad de México. El servicio responde, no hay errores técnicos: simplemente el 60% de esos pasajeros no logra terminar su check-in.
- Para el monitoreo técnico todo está en verde. Para el pasajero, no puede abordar.

**Mostrar el resultado:**
1. Glue → Runs → el run de S6 → pestaña **Data quality**: otra vez, **todo en *Passed***.
2. S3 → `incidents/booking_events-2026-12-16-s6-*.json`. Leer en lenguaje de negocio:
   - `"detector": "checkin"`, `"process": "checkin"`
   - `"anomalous_windows": ["10:00", "11:00", "12:00", "13:00"]`
   - `"top_reason": "DOC_VALIDATION"`: el motivo de la falla.
   - `"top_origin": "MEX"`: de dónde salen los vuelos afectados.
   - `"top_channel": null`: no es un problema de la app o de la web; falla en todos los canales.
   - `"affected_passengers"` y `"affected_flights"`: el impacto (con el juego 2026-12-16: 55 pasajeros en 7 vuelos; en el ensayo del 17: 91 en 7).
   - Frase para cerrar: *"Desde las 10:00 falla la validación de documentos en salidas de MEX: 55 pasajeros en 7 vuelos no pudieron hacer check-in."*
3. **Athena:** fallas de check-in por hora, S0 contra S6.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hora,
          count_if(scenario = 'S0' AND event_type = 'checkin.failed') AS s0_fallas,
          count_if(scenario = 'S6' AND event_type = 'checkin.failed') AS s6_fallas
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-16' AND scenario IN ('S0', 'S6')
   GROUP BY 1
   ORDER BY 1;
   ```
   Resultado esperado con el juego 2026-12-16 (filas clave):

   | hora | s0_fallas | s6_fallas |
   | --- | --- | --- |
   | 10 | 2 | 7 |
   | **11** | 0 | **19** |
   | **12** | 1 | **39** |
   | **13** | 1 | **19** |
   | 14 | 2 | 3 |

**Qué decir:**
- El incidente ya trae lo que un agente necesita para abrir el ticket: **qué proceso, desde cuándo, por qué motivo, dónde y a cuántos pasajeros afecta**.
- Con el check-in abierto 24 h antes del vuelo, detectar esto en la hora siguiente deja tiempo para actuar antes de que salgan los vuelos. En producción el mismo job corre cada hora.

**Si sobra tiempo (o en las sesiones de prueba):**
- **S7:** la app completa el check-in pero no emite el pase de abordar (15:00 a 19:00). El incidente dice `top_reason: BOARDING_PASS_NOT_ISSUED` y `top_channel: app` (juego 2026-12-16: 168 pasajeros en 14 vuelos).
- **S8:** se emiten pases de abordar sin check-in completado. Lo atrapa una **regla fija** (`checkin_bp_has_checkin`), así que es `high` y el batch va a **cuarentena**: mostrar S3 → `quarantine/2026-12-16/`.

## 9. Trazabilidad (3 min)

**Mostrar:** CloudWatch → Logs Insights. Seleccionar los grupos `/aws-glue/jobs/output` y `/aws/lambda/mlops-demo-incident`, y buscar el `correlation_id` de S6:

```
fields @timestamp
| filter @message like /2026-12-16-s6-/
| parse @message '"msg": "*"' as paso
| parse @message '"component": "*"' as componente
| sort @timestamp asc
| display @timestamp, componente, paso
```

(Rango de tiempo: última hora.)

Resultado del ensayo del 17 de diciembre (S6 del juego 2026-12-14): 7 filas que cuentan el recorrido completo.

| @timestamp (UTC) | componente | paso |
| --- | --- | --- |
| 21:28:51 | glue-etl | inicio |
| 21:29:41 | glue-etl | data quality |
| 21:29:43 | glue-etl | scoring |
| 21:29:51 | glue-etl | escrito en Iceberg |
| 21:29:51 | glue-etl | resumen escrito |
| 21:31:10 | incident-lambda | resumen leído |
| 21:31:10 | incident-lambda | incidente generado |

(La consola puede mostrar "resumen le\u00eddo": la Lambda escapa los acentos en sus logs. Es cosmético.)

**Historial de ejecuciones del modelo** (opcional, grupo `/aws-glue/jobs/output`):

```
fields @timestamp, correlation_id, model_version, anomalous_windows
| filter msg = "scoring"
| sort @timestamp desc
```

**Qué decir:**
- Cada incidente tiene un **`correlation_id`** que aparece en los logs del Glue job, de la Lambda y en el JSON. Con él se reconstruye todo el recorrido: qué archivo llegó, qué reglas corrieron, qué versión del modelo se usó y qué incidente salió.
- Ese mismo id va al ticket de ServiceNow y a Elasticsearch, y **evita tickets duplicados** si el proceso se reintenta.

## 10. Integración y siguientes pasos (3 min)

**Mostrar:** la sección "Contrato de integración con SOBA" de `docs/plan.md`.

**Qué decir:**
- El JSON es un **contrato propuesto** para SOBA: versión del esquema, severidad, hallazgos y muestra. Los hallazgos de check-in agregan campos opcionales (motivo, canal, origen, pasajeros y vuelos afectados) sin romper la versión 1.0. Hoy queda en S3; con una variable de configuración (`SOBA_WEBHOOK_URL`) se envía por HTTP sin cambiar código.
- **Validado en la cuenta permanente:** los 9 escenarios (S0 a S8) dieron el resultado esperado.
- **Qué falta:**
  - Integración con SOBA, ServiceNow y Elasticsearch (definir con cada equipo quién provee las instancias).
  - Correr el job cada hora en lugar de una vez al día (EventBridge Scheduler), para detectar en menos de una hora.
- **Siguiente fase:** reentrenamiento automático, monitoreo de drift, recalibrar con datos reales y evaluar el dataset de métricas de plataforma (`docs/analisis_airline_ds.md`).

**Decisiones a pedir en la reunión:**
1. ¿El contrato JSON le sirve a SOBA tal como está, incluidos los campos de check-in?
2. ¿Quién provee ServiceNow y Elasticsearch, y cómo nos conectamos?
3. ¿S1 (carga incompleta) debería ser `high` en lugar de `medium`?
4. ¿El backend real emitirá eventos de check-in? Si sí, adoptamos sus nombres y campos.

## 11. Preguntas probables

| Pregunta | Respuesta corta |
| --- | --- |
| ¿Por qué no usar solo reglas? | Las reglas ven datos mal formados; S4 y S6 tienen datos perfectos y un comportamiento anómalo. Se necesitan las dos capas. |
| ¿Por qué Isolation Forest? | No necesita ejemplos etiquetados de fallas (casi nunca los hay), es rápido, explicable por feature y corre en batch sin endpoint. |
| ¿Por qué dos detectores y no uno? | Cada proceso tiene sus propias señales. Con un solo modelo, una falla de check-in quedaba diluida entre las señales de reservas y no cruzaba el umbral. |
| ¿Dónde se ven los resultados del modelo en AWS? | No en la pestaña de Data quality (esa es solo de reglas de Glue): en `results/<run>.json` (sección `model`), en el incidente y en el log `scoring` de CloudWatch. |
| ¿Por qué no un endpoint de SageMaker? | El scoring es por batch dentro del Glue job: no hay instancia encendida 24/7. SageMaker se usa para entrenar y versionar. |
| ¿El check-in no es un problema de sistema? | Una caída del servicio sí lo es, y la ve el monitoreo técnico. Lo que mostramos es una falla de **proceso**: el servicio responde, pero un grupo de pasajeros no termina. Eso solo se ve en los eventos de negocio. |
| ¿Por qué Glue si es por lotes? ¿No llega tarde? | En producción el mismo job corre cada hora (~2 DPU-hours al día). Un problema de check-in se detecta en menos de una hora, con margen antes de que salgan los vuelos. |
| ¿Funciona con datos reales? | La arquitectura sí. El umbral y las features se calibraron con datos sintéticos; con datos reales hay que recalibrar. |
| ¿Cuánto cuesta? | Todo es por uso: un run de Glue son 2 a 4 min con 2 DPU; la Lambda y EventBridge son centavos; sin endpoints ni servidores encendidos. |
| ¿Qué pasa si la anomalía se repite mañana? | Glue la incorporaría a la historia como normal; por eso el pipeline le da feedback (excluye el run anómalo) y la sigue detectando. En producción ese paso lo confirma una persona o el agente. |
| ¿Cómo se actualiza el modelo? | Se entrena una versión nueva, se registra y se aprueba en Model Registry; el job usa siempre la última aprobada, sin despliegues. |
| ¿Por qué la severidad no la pone el LLM? | Para que sea determinista y auditable. El LLM redacta el ticket, no decide la prioridad. |
| ¿Qué pasa si SOBA está caído? | El incidente siempre queda en S3; el envío al webhook es adicional y su fallo no rompe el flujo. |

## Plan B

| Si pasa | Hacer |
| --- | --- |
| Las llaves caducan durante la demo (`ExpiredTokenException`) | Renovarlas desde el portal (1 minuto) y repetir el comando; el run de Glue que ya arrancó sigue en AWS |
| Un run de Glue falla en vivo | Mostrar el error en Glue → Runs (también demuestra observabilidad) y pasar a los resultados del juego 2026-12-14, que ya están en `incidents/` |
| La Lambda tarda | Normal hasta ~1 min; mientras, mostrar `results/<run>.json`, que ya tiene el hallazgo |
| Athena no deja consultar (sin ubicación de resultados) | Mostrar las tablas de este guion; los números salen de los mismos CSV que se cargaron en la tabla |
| Alguien corrió por error el juego de la demo | Usar el juego 2026-12-17 (`--date 2026-12-17`); S7 marca además las 19:00, lo demás es igual |
