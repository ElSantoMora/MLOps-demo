# ml/

Modelo custom: Isolation Forest sobre ventanas de 1 hora.

- `features.py`: **módulo compartido**. Lo importan `ml/train.py` (SageMaker), `glue/etl_job.py` (Terraform lo sube como `--extra-py-files`) y los tests. Solo puede depender de numpy, pandas y scikit-learn: Glue no tiene otras librerías instaladas.
  - `normalize()` acepta columnas con punto o con guion bajo y agrega `hour`.
  - `hourly_features()` → `unav_count`, `unav_rate` (`seats_unavailable` / (pagos + 5)), `zero_rate` (búsquedas sin resultados / (búsquedas + 5)), `ci_fail_rate` (fallas / (check-ins iniciados + 5)), `ci_bp_gap` (completados sin pase / (completados + 5)).
- `DETECTORS`: un Isolation Forest por proceso (`booking`, `checkin`). El bundle guarda `detectors[nombre]` con modelo, umbral y features. `COLUMNS` son las columnas que el Glue job pasa a pandas.
  - `train()` devuelve un *bundle* dict: modelo, umbral (percentil 2 del score de entrenamiento), medias y desviaciones para elegir la feature que más se desvía, versión de scikit-learn y métricas.
  - `model_finding()` devuelve el hallazgo del contrato con SOBA o `None`: el del detector más alejado de su umbral. Los hallazgos de check-in agregan `process`, `top_reason`, `top_channel`, `top_origin` (≥60%) y pasajeros/vuelos afectados. Solo hay incidente con 2 o más horas seguidas marcadas. `top_route` solo si una ruta concentra ≥30% de los eventos.
- `train.py`: script mode de SageMaker (lee `SM_CHANNEL_TRAIN`, escribe `model.joblib` y `metrics.json` en `SM_MODEL_DIR`) y también corre en local. Las métricas se imprimen como `metric nombre=valor` para las `MetricDefinitions` de `scripts/demo.py`.

## Reglas

- scikit-learn 1.4.2 fijado (ver CLAUDE.md raíz). Si cambia, cambia en los tres lugares y se reentrena.
- El bundle se serializa con joblib dentro de `model.tar.gz`; el Glue job espera el archivo `model.joblib` en la raíz del tar.
- Si cambias features o umbral: corre `check_detection.py` con varias seeds (`generate.py --seed 1/2/3 --out <tmp>`) y los tests. La calibración se hizo contra estos mismos escenarios; con datos reales hay que recalibrar.
- Cambios en las claves del hallazgo afectan el contrato JSON con SOBA.
