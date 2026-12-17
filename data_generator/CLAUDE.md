# data_generator/

Genera los datos sintéticos de la POC con el esquema de bizevents de `sftk-airlines-backend` (25 columnas, nombres con punto como `event.type`; el Glue job los cambia a guion bajo).

- `generate.py`: 14 días normales en `data/baseline/` y los escenarios S0 a S8 en 4 juegos (`--scenario-sets`, fechas 2026-12-14 a 2026-12-17; cada juego son versiones alternas de su día) en `data/scenarios/`, más `data/scenarios.csv` con la verdad de terreno. Seed fija por día (`f"{seed}-{i}"`) y por escenario (`f"{seed}-{S}"` en el primer juego, `f"{seed}-{S}-{fecha}"` en los demás). En los juegos extra el volumen de reservas se ajusta para que el día tenga el promedio de filas de la historia (si no, el check-in de algunas fechas deja `RowCount` 2-3 desviaciones abajo).
- `check_detection.py`: entrena y puntúa en local con `ml/features.py` (el mismo código que AWS). Salida esperada: S4 marca 13-16 (JFK-LAX), S5 marca 9-11, S6 10-13 (check-in, `DOC_VALIDATION`, MEX), S7 15-18 (check-in, app); S0 a S3 y S8 sin incidente del modelo (S1 y S8 los detecta Data Quality).
- `data/` no se versiona; se recrea con `python generate.py`.

## Cuidado al cambiar el generador

- Cambiar la lógica de días normales o la seed cambia la historia: en AWS hay que repetir el backfill y reentrenar. Antes de cambiar, guarda los md5 de `data/baseline/*.csv` y comprueba después cuáles cambiaron.
- Un escenario debe mover solo lo que pretende detectar. S4 no cambia la conversión a booking a propósito: si lo hiciera, movería la completitud de `flight_id` y la media de precio (ver `tests/test_generator.py::test_s4_passes_data_quality_metrics`).
- Check-in: `checkin_events()` corre después de las reservas y con semilla propia por vuelo, para no mover el azar de búsquedas y reservas. Un pasajero se sortea completo antes de decidir en qué día cae, así se comporta igual en cualquier archivo.
- S1 corta el archivo por horas completas (no filas al azar): el muestreo al azar rompe las parejas check-in completado / pase y el modelo lo confunde con S7.
- Supuestos: 3% de pagos con `seats_unavailable`, 30% de búsquedas sin resultados, hora local UTC-6 en `timestamp`, `event.id` con milisegundos UTC.
- Después de cualquier cambio: `pytest` y `check_detection.py`.
