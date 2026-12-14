# MLOps-demo

POC de detección de anomalías en AWS. El diseño y el plan están en [docs/plan.md](docs/plan.md).

| Carpeta | Contenido |
| --- | --- |
| `data_generator/` | Datos sintéticos (14 días + escenarios S0 a S5) y prueba local del modelo |
| `ml/` | Features, entrenamiento y scoring del Isolation Forest (compartido por SageMaker y Glue) |
| `glue/` | Glue ETL job (Data Quality, scoring, Iceberg, resumen) |
| `infra/` | Terraform: bucket, Glue, Lambda, EventBridge, Model Registry y roles |
| `scripts/` | `deploy.sh`, `backfill.sh`, `run_scenario.sh`, `destroy.sh` (Git Bash, perfil `sandbox`) |
| `lambda/` | Lambda que arma el JSON de incidente a partir del resumen del Glue job |
| `tests/` | Pruebas con pytest |

## Entorno local

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

scikit-learn está fijado en 1.4.2: debe ser la misma versión en el training job (contenedor `1.4-2`) y en el Glue job (5.1).

## Demo en AWS (Git Bash)

```bash
scripts/deploy.sh            # terraform apply (pide "yes")
scripts/backfill.sh          # 14 días de historia de DQ + entrenamiento y registro (~40 min)
scripts/run_scenario.sh S0   # luego S1 y S4; cada escenario se corre una sola vez por backfill
scripts/destroy.sh           # borra model packages y luego terraform destroy (pide "yes")
```
