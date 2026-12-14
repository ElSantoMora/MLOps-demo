# data_generator/

Genera los datos sintéticos de la POC con el esquema de bizevents de `sftk-airlines-backend` (25 columnas, nombres con punto como `event.type`; el Glue job los cambia a guion bajo).

- `generate.py`: 14 días normales en `data/baseline/` y los escenarios S0 a S5 (versiones alternas del 2026-12-14) en `data/scenarios/`, más `data/scenarios.csv` con la verdad de terreno. Seed fija por día (`f"{seed}-{i}"`) y por escenario (`f"{seed}-{S}"`).
- `check_detection.py`: entrena y puntúa en local con `ml/features.py` (el mismo código que AWS). Salida esperada: S4 marca 13-16 (JFK-LAX), S5 marca 9-11, S0 a S3 sin incidente.
- `data/` no se versiona; se recrea con `python generate.py`.

## Cuidado al cambiar el generador

- Cambiar la lógica de días normales o la seed cambia la historia: en AWS hay que repetir el backfill y reentrenar. Antes de cambiar, guarda los md5 de `data/baseline/*.csv` y comprueba después cuáles cambiaron.
- Un escenario debe mover solo lo que pretende detectar. S4 no cambia la conversión a booking a propósito: si lo hiciera, movería la completitud de `flight_id` y la media de precio (ver `tests/test_generator.py::test_s4_passes_data_quality_metrics`).
- Supuestos: 3% de pagos con `seats_unavailable`, 30% de búsquedas sin resultados, hora local UTC-6 en `timestamp`, `event.id` con milisegundos UTC.
- Después de cualquier cambio: `pytest` y `check_detection.py`.
