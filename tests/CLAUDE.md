# tests/

`pytest` desde la raíz (`pytest.ini` agrega `ml`, `lambda`, `glue` y `data_generator` al `pythonpath`). Ningún test toca AWS; `conftest.py` fija `AWS_DEFAULT_REGION` y genera los datos una vez por sesión en un directorio temporal con la seed por defecto.

| Archivo | Cubre |
| --- | --- |
| `test_generator.py` | Esquema, unicidad de `event.id`, inyección de cada escenario, determinismo, S4 dentro del rango de DQ |
| `test_features.py` | Features, regla de horas seguidas, resultados del modelo por escenario, ida y vuelta con joblib |
| `test_train.py` | `ml/train.py` produce bundle, métricas y líneas `metric` |
| `test_glue_dq.py` | Ruleset DQDL, parseo de resultados, cuarentena, `correlation_id`, resumen → Lambda |
| `test_lambda.py` | Severidad, backfill sin incidente, handler con S3 falso, webhook que falla, logs con `correlation_id` |

`glue/etl_job.py` no tiene test unitario (necesita `awsglue`); su lógica testeable vive en `glue/dq.py`. Antes de subir el job: `python -m py_compile glue/etl_job.py`.
