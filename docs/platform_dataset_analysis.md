# Analysis of the `airline_ds` dataset (platform technical metrics)

Dec 16, 2026. Dataset received as `airline_ds.7z` (322 MB compressed, 368 MB as Parquet). It is not versioned in the repo.

## Summary

- **It is a different kind of data.** The POC's current dataset is business events (searches, bookings, payments). This one is **technical infrastructure metrics** (AIOps): latency, errors, CPU, queues, pods, databases and network for 93 components over 6 months.
- **It is structurally clean:** 61.8 million rows, no duplicates, no gaps and no nulls in `value`. The SHA256 checksums match.
- **It contains real "seeded" incidents** with visible cause and propagation: a cascading capacity saturation (July 18 and 19), a payment provider outage with failover (September 11) and a regional database failover (October 20). They work as **scenarios with ground truth**, instead of injecting failures by hand.
- **It contains data quality traps** that a naive rule would turn into false alarms: the change of resolution from 5 to 1 minute multiplies rows per day by 5, there is a sensor with p95 < p50, and there are metrics that never change.

## 1. Structure

| Aspect | Value |
| --- | --- |
| Files | `month=YYYY-MM/part.parquet`, 7 partitions (2026-06 to 2026-12), `README.md`, `SHA256SUMS` |
| Window | 2026-06-15 to 2026-12-14, local days in `America/Mexico_City` (UTC-6); `@timestamp` in UTC |
| Format | Long: one row per (`@timestamp`, `entity_id`, `metric`) |
| Rows | 61,801,920 |
| Series | 690 (entity × metric), all present every day |
| Columns | `@timestamp` (timestamp tz), `entity_id`, `entity_kind`, `metric`, `value` (double), `region`, `az`, `replicas` (int), `resolution_s` (60 or 300) |

### Entities (93)

| Kind | How many | Examples |
| --- | --- | --- |
| `service` | 65: 30 per region + 5 global | `api-gateway`, `flight-search`, `booking`, `seat-hold`, `payment-orchestrator`, `psp-connector`, `bookings-db`; global: `psp-a`, `psp-b`, `gds-provider`, `fraud-scoring`, `cdn-waf` |
| `node_pool` | 8 | `np-booking`, `np-edge`, `np-platform`, `np-shopping` (per region) |
| `stateful_host` | 12 | `db-bookings`, `db-inventory`, `db-payments`, `kafka`, `redis-availability`, `redis-session` (per region) |
| `network` | 8 | `ingress-lb`, `nat-gateway`, `dns-resolver` (per region), `global-dns`, `inter-region-link` |

**us-west-2 is a passive region:** its traffic is ~1% of us-east-1's (6 versus ~610 rps weekly). It is an active-passive architecture for disaster recovery.

### Metrics (24) by entity kind

| Kind | Metrics |
| --- | --- |
| `service` | `rps`, `error_rate`, `latency_p50_ms`, `latency_p95_ms`, `cpu_pct`, `cpu_pct_of_limit`, `cpu_throttled_pct`, `mem_pct`, `queue_depth`; depending on the service: `cache_hit_ratio`, `db_conn_pool_pct`, `quota_used_pct` |
| `node_pool` | `node_count`, `node_cpu_pct`, `node_mem_pct`, `pod_count`, `pending_pods`, `pod_pending_s`, `pod_restarts` |
| `stateful_host` | `cpu_pct`, `mem_pct`, `disk_io_util_pct`, `disk_used_pct`, `net_mbps`, `replication_lag_s`, `failover_duration_s` |
| `network` | `rps`, `error_rate`, `latency_p50_ms`, `latency_p95_ms`, `net_mbps` |

### Resolution and volume per day

The base resolution is 300 s. It switches to 60 s only on incident days (July 18 and 19, September 11 and October 20) and **permanently from November 17**. That change does not coincide with more traffic: it is a monitoring configuration change.

| Resolution | Rows per day |
| --- | --- |
| 300 s | 198,720 |
| 60 s | 993,600 |

## 2. Data quality

| Finding | Detail | Implication |
| --- | --- | --- |
| No duplicates or gaps | 690 complete series every day; timestamps aligned to `resolution_s` | Good. The README warns that "rows may be missing", so a completeness rule is still useful |
| **Resolution change** | Rows per day multiply by 5 on November 17 and on incident days | A raw `RowCount` rule would raise false alarms. Count **series**, or rows × `resolution_s` |
| **p95 < p50** | `inter-region-link`: 1,080 rows (1.2%) over the whole period | Faulty sensor or aggregation error. It should be a quality rule |
| `cpu_pct` = 2 × `cpu_pct_of_limit` | Holds in all 4.3 million rows | Redundant metric: a CPU limit of 2 cores. Useful as a consistency rule |
| Constant metrics | `pod_restarts` always 0 (8 series); `cpu_throttled_pct` 0 in 34 of 48 series; `replication_lag_s` takes only 2 values (0.25 and 4.2) | Dead sensor or metric without signal. Do not use as a feature; watch for it to "wake up" |
| Exact saturations | `cpu_pct` reaches 200, and `cpu_pct_of_limit`, `db_conn_pool_pct` and `quota_used_pct` reach 100 | Real caps: they signal an incident, not an error |
| Fixed AZ | Each host's primary AZ never changes, not even during the October 20 failover | Possible inconsistency: a failover usually moves the primary. Ask the dataset provider |
| Columns by kind | `replicas` only on services (48 of 65); `az` only on stateful hosts; the region always matches the `-east`/`-west` suffix | Conditional schema rules |

## 3. Incidents found

Points with a robust deviation |z| > 12 from the median of their series were flagged and grouped into 15-minute windows. There are 4 episodes with 3 or more affected series. Times are local (UTC-6).

### 3.1 Cascading capacity saturation, us-east-1: July 18 and 19 (Saturday and Sunday)

| Local time | What happens |
| --- | --- |
| 09:39 | `np-shopping-east` accumulates pending pods (`pending_pods`, `pod_pending_s`); the pool grows from 6 to 7 nodes, its maximum for the whole period |
| 09:52 | `gds-connector-east`: `queue_depth` and CPU spike |
| 10:08 to 10:40 | CPU rises on `auth-service`, `ancillaries` and `api-gateway`; `booking-east` shows errors and latency |
| 10:35 to 10:52 | `bookings-db`, `inventory-db` (connection pool) and `inventory-service` degrade, followed by `seat-hold`, `seat-selection` and `itinerary` |
| ~11:50 | Recovery |

- It affects 31 entities and repeats the next day at almost the same time.
- These are the **highest-traffic** days of the period (July 19: the highest), in the summer season (+15% from July 13 to August 9).
- **Reading:** a demand spike with a node pool lacking capacity. The likely root cause is the autoscaling of `np-shopping-east`.

### 3.2 Outage of payment provider `psp-a`: September 11

| Local time | What happens |
| --- | --- |
| 13:00 | `psp-a`: `error_rate` from 0.2% to **89%**; `psp-connector` and `payment-orchestrator` in both regions show latency and errors |
| 13:20 | Traffic moves to `psp-b` (from 0 to 0.47 rps) |
| 13:30 | Errors return to normal |
| 13:50 | Traffic returns to `psp-a` |

- **Reading:** an external dependency went down. **The failover took 20 minutes**, which is the relevant business fact: payments failing for 20 minutes.

### 3.3 Regional database failover, us-west-2: October 20

| Local time | What happens |
| --- | --- |
| 10:00 | `db-bookings-west`, `db-inventory-west` and `db-payments-west`: `failover_duration_s` = 300, `replication_lag_s` rises (4.2 s), and disk and network spike |
| 10:00 to 10:01 | The whole west region: `booking`, `seat-hold`, `flight-search`, `offer-builder`, `fare-pricing`, `api-gateway` and others with more traffic, CPU throttling, errors and latency; `np-shopping-west` and `np-edge-west` scale out (up to 5 and 4 nodes) |
| 11:16 | End |

- 52 affected entities, the largest episode. That week the west region's traffic doubles.
- **Reading:** a database failover in the passive region with traffic directed to it. It could be a DR drill or a real incident; worth asking.

### 3.4 Chronic saturation at the evening peak: `np-shopping-east`

- There are pending pods **from 19:00 to 21:00 local time on 33 days** of the period (48 short episodes).
- It is not an isolated incident: it is a **recurring capacity problem** at the daily traffic peak (20:00 local).
- **Reading:** a detector should recognize this pattern as "known" and not open 33 tickets. It is still worth reporting once, as a capacity recommendation.

### 3.5 What is NOT an incident (and must not alert)

| Case | Why it matters |
| --- | --- |
| High-traffic days without errors (for example, **December 14**: +8% rps versus previous Mondays, normal errors) | Useful negative: more demand is not a failure |
| Seasonality: daily peak at 20:00 local, trough at 03:00; Sunday is the busiest day | Compare against the same hour and the same day of the week |
| Slow growth of `disk_used_pct` (45% to 50.4% in 6 months, the same on every host) | A trend for capacity forecasting, not an anomaly |
| Resolution change on November 17 | A metadata change: it can be reported as a data quality notice, not an operational incident |

No memory leaks were found: `mem_pct` is stable across all entities.

## 4. Proposed Data Quality rules

Per daily batch (one local day). The ones that can be written in DQDL are marked as such; the others require a derived column in the Glue job, as is done today with `booking_flight_id_complete`.

| # | Rule | Type | DQDL or implementation |
| --- | --- | --- | --- |
| R1 | Mandatory columns complete | Static | `IsComplete "@timestamp"`, `IsComplete "entity_id"`, `IsComplete "metric"`, `IsComplete "value"` |
| R2 | No duplicates per series and timestamp | Static | Column `series_ts = entity_id\|metric\|@timestamp` → `IsUnique "series_ts"` |
| R3 | Valid enumerations | Static | `ColumnValues "entity_kind" in ["service","node_pool","stateful_host","network"]`, likewise for `region` and `resolution_s in [60, 300]` |
| R4 | Metric within the catalog of 24 | Static | `ColumnValues "metric" in [...]` |
| R5 | Physical ranges | Static | Derived columns per family: percentages in [0, 100] (or [0, 200] for `cpu_pct`), ratios in [0, 1], the rest ≥ 0 → `ColumnValues "pct_ok" = 1` |
| R6 | **p95 ≥ p50** | Static | Column `latency_order_ok` after pivoting by (entity, ts). Today it would fail on `inter-region-link` (1.2% of rows) |
| R7 | `cpu_pct` = 2 × `cpu_pct_of_limit` | Static | Derived column with tolerance; detects whether the CPU limit changes |
| R8 | Region consistent with the name | Static | `-east` → `us-east-1`, `-west` → `us-west-2` |
| R9 | Conditional columns | Static | `az` only and always on `stateful_host`; `replicas` only on `service` |
| R10 | Timestamp aligned to the resolution | Static | `epoch(ts) % resolution_s = 0` |
| R11 | **Completeness by series** | Static | `CustomSQL` is not available on Glue 5.1: count distinct series in the job → 690 expected (or the current catalog) |
| R12 | **Normalized volume** | Anomaly | `DetectAnomalies` on rows × `resolution_s` / 86,400 (≈ 690), not on raw `RowCount` |
| R13 | Freshness | Static | The last timestamp of the batch reaches 23:55 or 23:59 local |
| R14 | Sensor without signal | Warning | Series constant during the day (for example, `pod_restarts`); report without flagging it as an incident |

## 5. Anomaly types and how to detect them

| Type | Example in the dataset | Proposed approach |
| --- | --- | --- |
| **Component saturation** | CPU at 100% of the limit, connection pool at 100%, `pending_pods` > 0 | Saturation thresholds (rules) plus a robust z-score per series |
| **Golden signal degradation** | `error_rate`, `latency_p95_ms` and `queue_depth` of a service | Isolation Forest **per service** on `rps`, `error_rate`, `latency_p95`, `cpu_pct_of_limit` and `queue_depth`, normalized against the same hour of the week |
| **Cascade / propagation** | July 18-19 (31 entities), October 20 (52) | Group anomalies in the same window and **sort them by the first to appear**: the first is the likely root cause (`np-shopping-east`, `psp-a`, `db-*-west`) |
| **External dependency down** | `psp-a` at 89% errors | Rules on global services; also measure the **time to failover** (`psp-b` receives traffic) |
| **Failover / infrastructure event** | `failover_duration_s` > 0, high `replication_lag_s` | Direct rule: any `failover_duration_s` > 0 is an event |
| **Recurring pattern** | `np-shopping-east` from 19:00 to 21:00 on 33 days | Separate "known recurring" from "new"; report a single capacity recommendation |
| **Slow trend** | Growing `disk_used_pct` | Linear regression and days until reaching 80 or 90% |
| **Data quality** | p95 < p50, dead sensor, resolution change | Rules R6, R12 and R14 |

**Added value for SOVA:** with this dataset the incident can include the **likely root cause** (the first affected entity), the **list of impacted entities** and the **duration**. That is far more useful for the ticket than an isolated anomalous window.

## 6. What it means for the POC

The current architecture works (S3 → Glue with Data Quality and model → EventBridge → Lambda → incident), but the data, the rules and the model change:

| Piece | Today | With `airline_ds` |
| --- | --- | --- |
| Input | CSV of business events, ~9,000 rows per day | Parquet of metrics, 0.2 to 1 million rows per day |
| Data Quality | 6 rules + `RowCount` | R1 to R14; volume normalized by resolution |
| Model | One Isolation Forest per business process, hourly windows | One per service (or per service family) with features normalized by hour of the week; aggregation per window for the cascade |
| Scenarios | Injected by the generator | **Real days from the dataset:** normal, cascade (July 18), provider down (September 11), failover (October 20), healthy high traffic (December 14), resolution change (November 17) |
| History | 14 synthetic days | Real months; the Data Quality backfill can use the normal days before each scenario |
| Incident | Findings per rule or model | Also: likely root cause, affected entities, duration and region |

**Big advantage:** the incidents are already in the data, so detection can be **measured** (which incidents were found, at what time and with how many false alarms) instead of only shown.

## 7. Questions for whoever delivered the dataset

1. Does it replace the business events dataset, or add to it (business plus platform)?
2. Are the episodes of July 18-19, September 11 and October 20 incidents seeded on purpose? Is there an official list (ground truth) to measure detection?
3. Was October 20 a DR drill or an incident? Should the primary AZ change during a failover?
4. Is the switch to 60 s on November 17 intentional (a monitoring change) or part of a test?
5. Are `pod_restarts` always at 0 and the p95 < p50 of `inter-region-link` intentional defects to test data quality?
6. Will new data arrive daily in this same format, or is the dataset fixed?

## How the analysis was done

DuckDB 2.0 on the Parquet files, in a separate environment (without touching the project's venv). The queries cover structure and volume, ranges per metric, invariants between metrics (with a pivot by entity and timestamp), episode detection with a robust z-score (median and MAD per series, |z| > 12, 15-minute windows) and temporal patterns (hour, day of the week, trends and specific days).
