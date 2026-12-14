# MLOps-demo

POC de detección de anomalías en AWS. El diseño y el plan están en [docs/plan.md](docs/plan.md).

| Carpeta | Contenido |
| --- | --- |
| `data_generator/` | Datos sintéticos (14 días + escenarios S0 a S5) y prueba local del modelo |
| `ml/` | Features, entrenamiento y scoring del Isolation Forest (compartido por SageMaker y Glue) |
| `lambda/` | Lambda que arma el JSON de incidente a partir del resumen del Glue job |
| `tests/` | Pruebas con pytest |

## Entorno local

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

scikit-learn está fijado en 1.4.2: debe ser la misma versión en el training job (contenedor `1.4-2`) y en el Glue job (5.1).
