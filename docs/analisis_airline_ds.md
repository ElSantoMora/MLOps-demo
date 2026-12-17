# Análisis del dataset `airline_ds` (métricas técnicas de la plataforma)

Dec 16, 2026. Dataset recibido como `airline_ds.7z` (322 MB comprimido, 368 MB en Parquet). No se versiona en el repo.

## Resumen

- **Es otro tipo de dato.** El dataset actual de la POC son eventos de negocio (búsquedas, reservas, pagos). Este son **métricas técnicas de infraestructura** (AIOps): latencia, errores, CPU, colas, pods, bases de datos y red de 93 componentes durante 6 meses.
- **Está limpio en estructura:** 61.8 millones de filas, sin duplicados, sin huecos y sin nulos en `value`. Las sumas SHA256 cuadran.
- **Trae incidentes reales "sembrados"** con causa y propagación visibles: una saturación de capacidad en cascada (18 y 19 de julio), la caída de un proveedor de pagos con failover (11 de septiembre) y un failover regional de bases de datos (20 de octubre). Sirven como **escenarios con verdad de terreno**, en lugar de inyectar fallas a mano.
- **Trae trampas de calidad de datos** que una regla ingenua convertiría en falsas alarmas: el cambio de resolución de 5 a 1 minuto multiplica por 5 las filas por día, hay un sensor con p95 < p50 y hay métricas que nunca cambian.

## 1. Estructura

| Aspecto | Valor |
| --- | --- |
| Archivos | `month=YYYY-MM/part.parquet`, 7 particiones (2026-06 a 2026-12), `README.md`, `SHA256SUMS` |
| Ventana | 2026-06-15 a 2026-12-14, días locales `America/Mexico_City` (UTC-6); `@timestamp` en UTC |
| Formato | Largo: una fila por (`@timestamp`, `entity_id`, `metric`) |
| Filas | 61,801,920 |
| Series | 690 (entidad × métrica), todas presentes todos los días |
| Columnas | `@timestamp` (timestamp tz), `entity_id`, `entity_kind`, `metric`, `value` (double), `region`, `az`, `replicas` (int), `resolution_s` (60 o 300) |

### Entidades (93)

| Tipo | Cuántas | Ejemplos |
| --- | --- | --- |
| `service` | 65: 30 por región + 5 globales | `api-gateway`, `flight-search`, `booking`, `seat-hold`, `payment-orchestrator`, `psp-connector`, `bookings-db`; globales: `psp-a`, `psp-b`, `gds-provider`, `fraud-scoring`, `cdn-waf` |
| `node_pool` | 8 | `np-booking`, `np-edge`, `np-platform`, `np-shopping` (por región) |
| `stateful_host` | 12 | `db-bookings`, `db-inventory`, `db-payments`, `kafka`, `redis-availability`, `redis-session` (por región) |
| `network` | 8 | `ingress-lb`, `nat-gateway`, `dns-resolver` (por región), `global-dns`, `inter-region-link` |

**us-west-2 es una región pasiva:** su tráfico es ~1% del de us-east-1 (6 contra ~610 rps semanales). Es una arquitectura activo-pasivo para recuperación ante desastres.

### Métricas (24) por tipo de entidad

| Tipo | Métricas |
| --- | --- |
| `service` | `rps`, `error_rate`, `latency_p50_ms`, `latency_p95_ms`, `cpu_pct`, `cpu_pct_of_limit`, `cpu_throttled_pct`, `mem_pct`, `queue_depth`; según el servicio: `cache_hit_ratio`, `db_conn_pool_pct`, `quota_used_pct` |
| `node_pool` | `node_count`, `node_cpu_pct`, `node_mem_pct`, `pod_count`, `pending_pods`, `pod_pending_s`, `pod_restarts` |
| `stateful_host` | `cpu_pct`, `mem_pct`, `disk_io_util_pct`, `disk_used_pct`, `net_mbps`, `replication_lag_s`, `failover_duration_s` |
| `network` | `rps`, `error_rate`, `latency_p50_ms`, `latency_p95_ms`, `net_mbps` |

### Resolución y volumen por día

La resolución base es de 300 s. Pasa a 60 s solo en los días de incidente (18 y 19 de julio, 11 de septiembre y 20 de octubre) y **de forma permanente desde el 17 de noviembre**. Ese cambio no coincide con más tráfico: es un cambio de configuración del monitoreo.

| Resolución | Filas por día |
| --- | --- |
| 300 s | 198,720 |
| 60 s | 993,600 |

## 2. Calidad de datos

| Hallazgo | Detalle | Implicación |
| --- | --- | --- |
| Sin duplicados ni huecos | 690 series completas todos los días; timestamps alineados a `resolution_s` | Bien. El README advierte que "pueden faltar filas", así que una regla de completitud sigue siendo útil |
| **Cambio de resolución** | Las filas por día se multiplican por 5 el 17 de noviembre y en los días de incidente | Una regla de `RowCount` sin normalizar daría falsas alarmas. Hay que contar **series** o filas × `resolution_s` |
| **p95 < p50** | `inter-region-link`: 1,080 filas (1.2%) en todo el periodo | Sensor defectuoso o error de agregación. Debe ser una regla de calidad |
| `cpu_pct` = 2 × `cpu_pct_of_limit` | Se cumple en las 4.3 millones de filas | Métrica redundante: límite de CPU de 2 cores. Sirve como regla de consistencia |
| Métricas constantes | `pod_restarts` siempre 0 (8 series); `cpu_throttled_pct` 0 en 34 de 48 series; `replication_lag_s` solo toma 2 valores (0.25 y 4.2) | Sensor muerto o métrica sin señal. No usar como feature; vigilar que "despierte" |
| Saturaciones exactas | `cpu_pct` llega a 200, y `cpu_pct_of_limit`, `db_conn_pool_pct` y `quota_used_pct` llegan a 100 | Topes reales: son señal de incidente, no error |
| AZ fija | La AZ primaria de cada host nunca cambia, ni durante el failover del 20 de octubre | Posible inconsistencia: un failover suele mover la primaria. Preguntar al proveedor del dataset |
| Columnas por tipo | `replicas` solo en services (48 de 65); `az` solo en stateful hosts; la región siempre coincide con el sufijo `-east`/`-west` | Reglas de esquema condicionales |

## 3. Incidentes encontrados

Se marcaron puntos con desviación robusta |z| > 12 respecto a la mediana de su serie y se agruparon en ventanas de 15 minutos. Los episodios con 3 o más series afectadas son 4. Horas en hora local (UTC-6).

### 3.1 Saturación de capacidad en cascada, us-east-1: 18 y 19 de julio (sábado y domingo)

| Hora local | Qué pasa |
| --- | --- |
| 09:39 | `np-shopping-east` acumula pods pendientes (`pending_pods`, `pod_pending_s`); el pool sube de 6 a 7 nodos, su máximo en todo el periodo |
| 09:52 | `gds-connector-east`: se dispara `queue_depth` y la CPU |
| 10:08 a 10:40 | Sube la CPU de `auth-service`, `ancillaries` y `api-gateway`; `booking-east` muestra errores y latencia |
| 10:35 a 10:52 | Se degradan `bookings-db`, `inventory-db` (pool de conexiones) e `inventory-service`, y siguen `seat-hold`, `seat-selection` e `itinerary` |
| ~11:50 | Recuperación |

- Afecta a 31 entidades y se repite al día siguiente casi a la misma hora.
- Son los días de **mayor tráfico** del periodo (19 de julio: el más alto), en la temporada de verano (+15% del 13 de julio al 9 de agosto).
- **Lectura:** un pico de demanda con un node pool sin capacidad suficiente. La causa raíz probable es el autoscaling de `np-shopping-east`.

### 3.2 Caída del proveedor de pagos `psp-a`: 11 de septiembre

| Hora local | Qué pasa |
| --- | --- |
| 13:00 | `psp-a`: `error_rate` de 0.2% a **89%**; `psp-connector` y `payment-orchestrator` de ambas regiones con latencia y errores |
| 13:20 | El tráfico pasa a `psp-b` (de 0 a 0.47 rps) |
| 13:30 | Los errores vuelven a lo normal |
| 13:50 | El tráfico regresa a `psp-a` |

- **Lectura:** una dependencia externa caída. **El failover tardó 20 minutos**, que es el dato de negocio relevante: pagos fallando durante 20 minutos.

### 3.3 Failover regional de bases de datos, us-west-2: 20 de octubre

| Hora local | Qué pasa |
| --- | --- |
| 10:00 | `db-bookings-west`, `db-inventory-west` y `db-payments-west`: `failover_duration_s` = 300, sube `replication_lag_s` (4.2 s), y se disparan disco y red |
| 10:00 a 10:01 | Toda la región oeste: `booking`, `seat-hold`, `flight-search`, `offer-builder`, `fare-pricing`, `api-gateway` y otros con más tráfico, *throttling* de CPU, errores y latencia; `np-shopping-west` y `np-edge-west` escalan (hasta 5 y 4 nodos) |
| 11:16 | Fin |

- 52 entidades afectadas, el episodio más grande. Esa semana el tráfico de la región oeste se duplica.
- **Lectura:** un failover de las bases de datos en la región pasiva con tráfico dirigido hacia ella. Puede ser un simulacro de DR o un incidente real; vale la pena preguntarlo.

### 3.4 Saturación crónica en el pico de la noche: `np-shopping-east`

- Hay pods pendientes **de 19:00 a 21:00 hora local en 33 días** del periodo (48 episodios cortos).
- No es un incidente aislado: es un **problema recurrente de capacidad** en el pico diario de tráfico (20:00 local).
- **Lectura:** un detector debe reconocer este patrón como "conocido" y no abrir 33 tickets. Pero sí conviene reportarlo una vez, como recomendación de capacidad.

### 3.5 Lo que NO es incidente (y no debe alertar)

| Caso | Por qué importa |
| --- | --- |
| Días de mucho tráfico sin errores (por ejemplo, el **14 de diciembre**: +8% de rps contra los lunes anteriores, errores normales) | Negativo útil: más demanda no es una falla |
| Estacionalidad: pico diario a las 20:00 local, valle a las 03:00; el domingo es el día más alto | Hay que comparar contra la misma hora y el mismo día de la semana |
| Crecimiento lento de `disk_used_pct` (45% a 50.4% en 6 meses, igual en todos los hosts) | Tendencia para pronóstico de capacidad, no anomalía |
| Cambio de resolución del 17 de noviembre | Cambio de metadata: puede reportarse como aviso de calidad de datos, no como incidente operativo |

No se encontraron fugas de memoria: `mem_pct` está estable en todas las entidades.

## 4. Reglas de Data Quality propuestas

Por batch diario (un día local). Las que se pueden escribir en DQDL las marco así; las demás requieren una columna derivada en el Glue job, igual que hoy con `booking_flight_id_complete`.

| # | Regla | Tipo | DQDL o implementación |
| --- | --- | --- | --- |
| R1 | Columnas obligatorias completas | Estática | `IsComplete "@timestamp"`, `IsComplete "entity_id"`, `IsComplete "metric"`, `IsComplete "value"` |
| R2 | Sin duplicados por serie y timestamp | Estática | Columna `series_ts = entity_id\|metric\|@timestamp` → `IsUnique "series_ts"` |
| R3 | Enumeraciones válidas | Estática | `ColumnValues "entity_kind" in ["service","node_pool","stateful_host","network"]`, igual con `region` y `resolution_s in [60, 300]` |
| R4 | Métrica dentro del catálogo de 24 | Estática | `ColumnValues "metric" in [...]` |
| R5 | Rangos físicos | Estática | Columnas derivadas por familia: porcentajes en [0, 100] (o [0, 200] para `cpu_pct`), ratios en [0, 1], el resto ≥ 0 → `ColumnValues "pct_ok" = 1` |
| R6 | **p95 ≥ p50** | Estática | Columna `latency_order_ok` tras pivotear por (entidad, ts). Hoy fallaría en `inter-region-link` (1.2% de filas) |
| R7 | `cpu_pct` = 2 × `cpu_pct_of_limit` | Estática | Columna derivada con tolerancia; detecta si cambia el límite de CPU |
| R8 | Región coherente con el nombre | Estática | `-east` → `us-east-1`, `-west` → `us-west-2` |
| R9 | Columnas condicionales | Estática | `az` solo y siempre en `stateful_host`; `replicas` solo en `service` |
| R10 | Timestamp alineado a la resolución | Estática | `epoch(ts) % resolution_s = 0` |
| R11 | **Completitud por series** | Estática | `CustomSQL` no está disponible en Glue 5.1: contar series distintas en el job → 690 esperadas (o el catálogo vigente) |
| R12 | **Volumen normalizado** | Anomalía | `DetectAnomalies` sobre filas × `resolution_s` / 86,400 (≈ 690), no sobre `RowCount` crudo |
| R13 | Frescura | Estática | El último timestamp del batch llega a las 23:55 o 23:59 local |
| R14 | Sensor sin señal | Aviso | Serie constante durante el día (por ejemplo, `pod_restarts`); reportar sin marcar como incidente |

## 5. Tipos de anomalía y cómo detectarlos

| Tipo | Ejemplo en el dataset | Enfoque propuesto |
| --- | --- | --- |
| **Saturación de un componente** | CPU al 100% del límite, pool de conexiones al 100%, `pending_pods` > 0 | Umbrales de saturación (reglas) más z-score robusto por serie |
| **Degradación de golden signals** | `error_rate`, `latency_p95_ms` y `queue_depth` de un servicio | Isolation Forest **por servicio** sobre `rps`, `error_rate`, `latency_p95`, `cpu_pct_of_limit` y `queue_depth`, normalizados contra la misma hora de la semana |
| **Cascada / propagación** | 18-19 de julio (31 entidades), 20 de octubre (52) | Agrupar anomalías en la misma ventana y **ordenarlas por la primera en aparecer**: la primera es la causa raíz probable (`np-shopping-east`, `psp-a`, `db-*-west`) |
| **Dependencia externa caída** | `psp-a` al 89% de errores | Reglas sobre servicios globales; además medir el **tiempo hasta el failover** (`psp-b` recibe tráfico) |
| **Failover / evento de infraestructura** | `failover_duration_s` > 0, `replication_lag_s` alto | Regla directa: cualquier `failover_duration_s` > 0 es un evento |
| **Patrón recurrente** | `np-shopping-east` de 19 a 21 h en 33 días | Separar "recurrente conocido" de "nuevo"; reportar una sola recomendación de capacidad |
| **Tendencia lenta** | `disk_used_pct` creciendo | Regresión lineal y días hasta llegar al 80 o 90% |
| **Calidad de datos** | p95 < p50, sensor muerto, cambio de resolución | Reglas R6, R12 y R14 |

**Valor agregado para SOBA:** con este dataset el incidente puede incluir la **causa raíz probable** (la primera entidad afectada), la **lista de entidades impactadas** y la **duración**. Eso es mucho más útil para el ticket que una ventana anómala aislada.

## 6. Qué implica para la POC

La arquitectura actual sirve (S3 → Glue con Data Quality y modelo → EventBridge → Lambda → incidente), pero cambian los datos, las reglas y el modelo:

| Pieza | Hoy | Con `airline_ds` |
| --- | --- | --- |
| Entrada | CSV de eventos de negocio, ~3,000 filas por día | Parquet de métricas, 0.2 a 1 millón de filas por día |
| Data Quality | 4 rules + `RowCount` | R1 a R14; volumen normalizado por resolución |
| Modelo | Un Isolation Forest por hora del día | Uno por servicio (o por familia de servicio) con features normalizadas por hora de la semana; agregación por ventana para la cascada |
| Escenarios | Inyectados por el generador | **Días reales del dataset:** normal, cascada (18 de julio), proveedor caído (11 de septiembre), failover (20 de octubre), tráfico alto sano (14 de diciembre), cambio de resolución (17 de noviembre) |
| Historia | 14 días sintéticos | Meses reales; el backfill de Data Quality se puede hacer con días normales previos a cada escenario |
| Incidente | Hallazgos por regla o modelo | Además: causa raíz probable, entidades afectadas, duración y región |

**Ventaja grande:** los incidentes ya están en los datos, así que se puede **medir** la detección (qué incidentes se encontraron, a qué hora y con cuántas falsas alarmas) en lugar de solo mostrarla.

## 7. Preguntas para quien entregó el dataset

1. ¿Reemplaza al dataset de eventos de negocio o se suma a él (negocio más plataforma)?
2. ¿Los episodios del 18-19 de julio, 11 de septiembre y 20 de octubre son incidentes sembrados a propósito? ¿Hay una lista oficial (ground truth) para medir la detección?
3. ¿El 20 de octubre fue un simulacro de DR o un incidente? ¿La AZ primaria debería cambiar en un failover?
4. ¿El cambio a 60 s del 17 de noviembre es intencional (cambio de monitoreo) o parte de una prueba?
5. ¿`pod_restarts` siempre en 0 y el p95 < p50 de `inter-region-link` son defectos intencionales para probar la calidad de datos?
6. ¿Llegarán datos nuevos diarios con este mismo formato, o el dataset es fijo?

## Cómo se hizo el análisis

DuckDB 2.0 sobre los Parquet, en un entorno aparte (sin tocar el venv del proyecto). Las consultas cubren estructura y volumen, rangos por métrica, invariantes entre métricas (con un pivote por entidad y timestamp), detección de episodios con z-score robusto (mediana y MAD por serie, |z| > 12, ventanas de 15 minutos) y patrones temporales (hora, día de la semana, tendencias y días específicos).
