# Guion de la demo: detección de anomalías en AWS

Duración: ~35 minutos más preguntas. Audiencia: cliente y equipos de SOBA, ServiceNow y Elasticsearch.

**Idea central (repetirla al inicio y al cierre):**
> Las reglas detectan si el batch llegó mal. El modelo detecta comportamientos raros que pasan todas las reglas. Y todo termina en un incidente estructurado, con severidad y trazabilidad, listo para que un agente abra el ticket.

| # | Bloque | Min | Se muestra |
| --- | --- | --- | --- |
| 0 | Preparación (antes de la reunión) | — | — |
| 1 | El problema | 2 | Nada (solo hablar) |
| 2 | Arquitectura | 3 | Diagrama del README |
| 3 | Los datos y los escenarios | 3 | S3 `raw/`, tabla de escenarios |
| 4 | Lo que se preparó antes: historia y modelo | 4 | Glue runs, SageMaker, Model Registry |
| 5 | S0: un día normal | 4 | Run en vivo, resumen, sin incidente |
| 6 | S1: llega un batch incompleto | 5 | Run en vivo, incidente, Data Quality |
| 7 | S4: algo raro que pasa todas las reglas | 6 | Run en vivo, Athena, incidente del modelo |
| 8 | Trazabilidad | 3 | CloudWatch Logs con `correlation_id` |
| 9 | Integración y siguientes pasos | 3 | Contrato con SOBA |
| 10 | Preguntas | — | — |

---

## 0. Preparación

**Por qué importa:** el sandbox dura 3 horas, y una anomalía que ya corrió entra a la historia de Data Quality como normal. Para correr S1 y S4 en vivo hace falta un ambiente recién creado.

| Cuándo | Qué |
| --- | --- |
| T-90 min | Abrir sesión nueva del sandbox y actualizar el perfil: `aws configure --profile sandbox`. Validar con `aws sts get-caller-identity --profile sandbox` |
| T-85 min | `scripts/deploy.sh` (~1 min) y `scripts/backfill.sh` (~45 min). **No correr ningún escenario** |
| T-30 min | Revisar que el backfill dijo "backfill listo" y que el modelo está `Approved` |
| T-20 min | Abrir las pestañas de la consola (lista abajo) en `us-east-1` y una terminal Git Bash en la raíz del repo |
| T-10 min | Configurar Athena la primera vez (Settings → ubicación de resultados `s3://<bucket>/athena/`) y en Logs Insights seleccionar los grupos `/aws-glue/jobs/output` y `/aws/lambda/mlops-demo-incident` |
| T-5 min | Tener a mano el respaldo: screenshots y video del ensayo, y los JSON reales del README |

**Pestañas abiertas en el orden en que se usan:**

1. README en GitHub (diagrama)
2. S3 → bucket `mlops-demo-<cuenta>-us-east-1`
3. AWS Glue → ETL jobs → `mlops-demo-etl` → Runs
4. SageMaker → Training jobs, y SageMaker → Model registry → `mlops-demo-isolation-forest`
5. Athena → editor de consultas, base `mlops_demo`
6. CloudWatch → Logs Insights
7. Lambda → `mlops-demo-incident` → Monitor

**Truco de tiempo:** cada escenario tarda ~3 min en Glue y hasta 1 min más en la Lambda. Lanzarlo **al inicio** de su bloque y explicar mientras corre.

---

## 1. El problema (2 min)

**Qué decir:**
- Una aerolínea recibe todos los días miles de eventos: búsquedas, reservas, pagos.
- Hay dos tipos de problemas distintos:
  - **El batch llegó mal:** incompleto, con campos vacíos o con precios en otra moneda. Se detecta con reglas.
  - **El negocio se comporta raro:** por ejemplo, de pronto muchos clientes no encuentran asiento en una ruta. Los datos están "bien formados" y pasan cualquier regla, pero algo está pasando.
- Hoy eso lo descubre una persona tarde. La POC lo detecta automáticamente y genera un incidente que un agente (SOBA) convierte en ticket.

**Pregunta para enganchar:** "¿Cuánto tardan hoy en enterarse de que una ruta empezó a fallar en pagos?"

## 2. Arquitectura (3 min)

**Mostrar:** el diagrama del flujo en el README.

**Qué decir, siguiendo el diagrama de izquierda a derecha:**
1. Cada día llega un CSV a S3 (`raw/`).
2. Un **Glue job** hace todo el procesamiento en un paso:
   - **Glue Data Quality**: reglas fijas y detección de anomalías contra la historia.
   - **Modelo propio** (Isolation Forest) entrenado en **SageMaker** y versionado en **Model Registry**.
   - Guarda los datos buenos en un **lakehouse Iceberg** consultable con Athena; los malos van a cuarentena.
3. Cuando el job termina, **EventBridge** dispara una **Lambda** que arma el incidente.
4. El incidente queda en S3 y, cuando SOBA esté listo, se envía por webhook.

**Remarcar:**
- **Serverless:** no hay servidores ni endpoints prendidos; se paga por ejecución.
- **Todo es código:** Terraform crea y destruye el ambiente completo. Hoy se levantó desde cero en ~1 hora.
- La **severidad** la decide la Lambda con reglas fijas, no el LLM: es auditable.

## 3. Los datos y los escenarios (3 min)

**Mostrar:** S3 → `raw/baseline/` (14 archivos) y `raw/scenarios/` (6 archivos). Luego la tabla de escenarios del README.

**Qué decir:**
- Los datos son sintéticos, pero usan **el mismo esquema** que el backend de la aerolínea con el que prueba el equipo de SOBA (25 columnas). Unos 3,000 eventos por día.
- Hay **14 días normales** que sirven de historia y **6 versiones del día siguiente**, cada una con un problema inyectado. Así se sabe exactamente qué debería detectarse (ground truth).
- Hoy se muestran tres: **S0** (normal), **S1** (lo detectan las reglas) y **S4** (solo lo detecta el modelo).

## 4. Lo que se preparó antes: historia y modelo (4 min)

**Mostrar:**
1. **Glue → Runs:** los 14 runs del backfill, todos `Succeeded`, de ~2 minutos cada uno.
2. **SageMaker → Training jobs:** el job `mlops-demo-train-*` en `Completed`, en una instancia `ml.m5.large` sin GPU.
3. **Model registry → `mlops-demo-isolation-forest` → versión 1:** estado `Approved` y la metadata del modelo (`threshold`, `train_windows` = 338 horas, `train_days` = 14).

**Qué decir:**
- **Data Quality necesita historia** para saber qué es normal. Por eso corrimos el job 14 veces, una por día. Desde el cuarto día ya puede decir si un valor es anómalo.
- El **modelo** aprende cómo se ve una hora normal a partir de 3 señales: cuántos pagos fallan por asiento no disponible, qué proporción representan y qué proporción de búsquedas no encuentra vuelos.
- El modelo queda **versionado y aprobado** en Model Registry. El Glue job siempre usa la última versión aprobada: para cambiar de modelo, se registra y se aprueba uno nuevo, sin tocar el pipeline.

## 5. S0: un día normal (4 min)

**Lanzar al inicio del bloque:** `scripts/run_scenario.sh S0`

**Mientras corre, explicar las reglas de Data Quality** (ver `README.md`, "Qué detecta cada parte"):
- `event_id` completo y único.
- `flight_id` presente en las reservas.
- Precio promedio en un rango razonable.
- Número de filas comparado con la historia (Anomaly Detection).

**Mostrar el resultado:**
1. Glue → Runs: el run de S0 en `Succeeded`.
2. S3 → `results/<run>.json`: todas las reglas `Passed` y `"model": null`.
3. S3 → `incidents/`: **no hay nada nuevo**.

**Qué decir:**
- "Este es tal vez el resultado más importante: **un día normal no genera ruido.** Un sistema que alerta todos los días termina ignorado."
- Durante el diseño **quitamos dos detectores** que daban falsos positivos en días normales. Fue una decisión consciente para que la alerta sea creíble.

## 6. S1: llega un batch incompleto (5 min)

**Lanzar al inicio del bloque:** `scripts/run_scenario.sh S1`

**Mientras corre, explicar:**
- Llegó solo el 40% de las filas: por ejemplo, un proceso de carga que se cortó.
- Ninguna regla fija lo atrapa, porque nadie escribió "deben llegar al menos 2,800 filas". **Glue lo aprendió de la historia.**

**Mostrar el resultado:**
1. S3 → `incidents/booking_events-2026-12-14-s1-*.json`. Abrirlo y leer:
   - `"source": "glue_dq_anomaly"`
   - `"message": "RowCount of 1200.0 is lower than the detected lower bound of 2805.0."`
   - `"severity": "medium"`
2. Opcional, en la terminal, el detalle de Data Quality en Glue:
   ```bash
   aws glue list-data-quality-results --profile sandbox --max-items 1 --query 'Results[0].ResultId' --output text
   aws glue get-data-quality-result --profile sandbox --result-id <ResultId> --query 'RuleResults[].[Description,Result]' --output table
   ```

**Qué decir:**
- El mensaje es **legible por una persona y por un LLM**: dice qué se midió, cuál era el límite y cuánto llegó.
- **Severidad:** si falla una regla fija (datos corruptos), es `high` y el batch va a cuarentena para que no contamine el lakehouse. Si es una anomalía estadística, es `medium`.

## 7. S4: algo raro que pasa todas las reglas (6 min) ★ momento clave

**Lanzar al inicio del bloque:** `scripts/run_scenario.sh S4`

**Mientras corre, explicar:**
- Entre la 1 y las 5 de la tarde, en la ruta **Nueva York → Los Ángeles**, muchos pagos fallan porque el asiento ya no está disponible. Puede ser un problema de inventario, una integración caída o un bug.
- **El batch está perfecto:** mismo número de filas, todos los campos llenos, precios normales. **Ninguna regla lo va a detectar.**

**Mostrar el resultado:**
1. S3 → `results/<run>.json`: **todas las reglas `Passed`**. Esto refuerza el punto: Data Quality no ve nada.
2. S3 → `incidents/booking_events-2026-12-14-s4-*.json`. Leer:
   - `"source": "isolation_forest"` y `"model_version": 1`
   - `"anomalous_windows": ["13:00", "14:00", "15:00", "16:00"]`: exactamente las horas inyectadas.
   - `"top_route": "JFK-LAX"`: dónde mirar.
   - `"reason": "unav_count"`: qué señal disparó la alerta.
   - `"sample"`: 5 eventos concretos para que el agente o el analista vaya directo al dato.
3. **Athena (visual de impacto):** comparar S0 y S4 hora por hora, una fila por hora.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hora,
          count_if(scenario = 'S0' AND event_type = 'booking.seats_unavailable') AS s0_normal,
          count_if(scenario = 'S4' AND event_type = 'booking.seats_unavailable') AS s4_pico
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario IN ('S0', 'S4')
   GROUP BY 1
   ORDER BY 1;
   ```
   Resultado del ensayo del 13 de diciembre (filas clave):

   | hora | s0_normal | s4_pico |
   | --- | --- | --- |
   | 12 | 0 | 2 |
   | **13** | 1 | **16** |
   | **14** | 2 | **7** |
   | **15** | 2 | **12** |
   | **16** | 0 | **10** |
   | 17 | 1 | 0 |

   Señalar que fuera de 13 a 16 ambos escenarios andan entre 0 y 2, y que en esas cuatro horas S4 se dispara: son las mismas horas que marcó el modelo.

**Qué decir:**
- "Esto es lo que las reglas no pueden hacer: **detectar un comportamiento**, no un dato mal formado."
- El modelo no solo dice "hay algo raro": dice **cuándo, dónde y por qué**, que es lo que necesita quien va a investigar.
- Solo alerta si hay **2 o más horas seguidas** raras: una hora aislada puede ser ruido.

## 8. Trazabilidad (3 min)

**Mostrar:** CloudWatch → Logs Insights. Seleccionar los grupos `/aws-glue/jobs/output` y `/aws/lambda/mlops-demo-incident`, y buscar el `correlation_id` de S4:

```
fields @timestamp
| filter @message like /s4-d13db230/
| parse @message '"msg": "*"' as paso
| parse @message '"component": "*"' as componente
| sort @timestamp asc
| display @timestamp, componente, paso
```

(Reemplazar `s4-d13db230` por el sufijo del `correlation_id` de ese día; rango de tiempo: última hora.)

Resultado del ensayo: 7 filas que cuentan el recorrido completo.

| @timestamp (UTC) | componente | paso |
| --- | --- | --- |
| 03:20:51 | glue-etl | inicio |
| 03:21:19 | glue-etl | data quality |
| 03:21:21 | glue-etl | scoring |
| 03:21:31 | glue-etl | escrito en Iceberg |
| 03:21:31 | glue-etl | resumen escrito |
| 03:22:49 | incident-lambda | resumen leído |
| 03:22:49 | incident-lambda | incidente generado |

(La consola muestra "resumen le\u00eddo": la Lambda escapa los acentos en sus logs. Es cosmético.)

**Qué decir:**
- Cada incidente tiene un **`correlation_id`** que aparece en los logs del Glue job, de la Lambda y en el JSON. Con él se reconstruye todo el recorrido: qué archivo llegó, qué reglas corrieron, qué versión del modelo se usó y qué incidente salió.
- Ese mismo id va al ticket de ServiceNow y a Elasticsearch, y **evita tickets duplicados** si el proceso se reintenta.

## 9. Integración y siguientes pasos (3 min)

**Mostrar:** la sección "Contrato de integración con SOBA" de `docs/plan.md`.

**Qué decir:**
- El JSON es un **contrato propuesto** para SOBA: versión del esquema, severidad, hallazgos y muestra. Hoy queda en S3; con una variable de configuración (`SOBA_WEBHOOK_URL`) se envía por HTTP sin cambiar código.
- **Qué falta para el 21 de diciembre:**
  - Integración con SOBA, ServiceNow y Elasticsearch (definir con cada equipo quién provee las instancias).
  - Escenarios S2 y S3 (datos corruptos → severidad `high` y cuarentena) y S5 (búsquedas sin resultados).
  - Ensayo completo desde un ambiente vacío.
- **Siguiente fase:** reentrenamiento automático, monitoreo de drift y recalibrar con datos reales.

**Decisiones a pedir en la reunión:**
1. ¿El contrato JSON le sirve a SOBA tal como está?
2. ¿Quién provee ServiceNow y Elasticsearch, y cómo nos conectamos?
3. ¿S1 (carga incompleta) debería ser `high` en lugar de `medium`?

## 10. Preguntas probables

| Pregunta | Respuesta corta |
| --- | --- |
| ¿Por qué no usar solo reglas? | Las reglas ven datos mal formados; S4 tiene datos perfectos y un comportamiento anómalo. Se necesitan las dos capas. |
| ¿Por qué Isolation Forest? | No necesita ejemplos etiquetados de fallas (casi nunca los hay), es rápido, explicable por feature y corre en batch sin endpoint. |
| ¿Funciona con datos reales? | La arquitectura sí. El umbral y las features se calibraron con datos sintéticos; con datos reales hay que recalibrar. |
| ¿Cuánto cuesta? | Todo es por uso: un run de Glue son ~2 min con 2 DPU; la Lambda y EventBridge son centavos; sin endpoints ni servidores encendidos. |
| ¿Qué pasa si la anomalía se repite mañana? | Glue la incorpora a la historia si nadie le da feedback. En producción hace falta un paso de revisión que confirme o rechace la anomalía. |
| ¿Cómo se actualiza el modelo? | Se entrena una versión nueva, se registra y se aprueba en Model Registry; el job usa siempre la última aprobada, sin despliegues. |
| ¿Por qué la severidad no la pone el LLM? | Para que sea determinista y auditable. El LLM redacta el ticket, no decide la prioridad. |
| ¿Qué pasa si SOBA está caído? | El incidente siempre queda en S3; el envío al webhook es adicional y su fallo no rompe el flujo. |

## Plan B

| Si pasa | Hacer |
| --- | --- |
| El sandbox expiró o el backfill no terminó | Mostrar el video del ensayo y los JSON reales del README; explicar con screenshots |
| Un run de Glue falla en vivo | Mostrar el error en Glue → Runs (también demuestra observabilidad) y pasar a los resultados del ensayo |
| La Lambda tarda | Normal hasta ~1 min; mientras, mostrar `results/<run>.json`, que ya tiene el hallazgo |
| SageMaker no está disponible | `scripts/backfill.sh --local-train` registra el modelo entrenado en local con la misma imagen |
