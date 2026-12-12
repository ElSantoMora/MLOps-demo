# Datos de prueba: POC de deteccion de anomalias

Datos sinteticos con las mismas 25 columnas del CSV de eventos de sftk-airlines.

- `data/baseline/`: 14 dias normales (2026-11-30 a 2026-12-13), un CSV por dia.
- `data/scenarios/`: S0 a S5, cada uno una version del dia 2026-12-14.
- `data/scenarios.csv`: que se inyecta, quien lo detecta y las horas anomalas (ground truth).
- `generate.py`: `python3 generate.py --seed 7 --events-per-day 10000 --days 30`
- `check_detection.py`: `python3 check_detection.py data`

Supuestos: 3% de intentos de pago con seats_unavailable, 30% de busquedas sin resultados.
Hora local UTC-6 en `timestamp`; `event.id` lleva milisegundos UTC.
Nombres y correos son ficticios.
