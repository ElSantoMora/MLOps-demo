# infra/

Terraform de toda la POC. State **local** a propósito (`terraform.tfstate`, no versionado): el sandbox de Pluralsight se borra cada 3 h y se recrea desde cero.

- `versions.tf`: providers `aws` (6.x) y `archive`; perfil y región por variable.
- `variables.tf`: `region` (us-east-1), `aws_profile` (sandbox), `prefix` (mlops-demo), `glue_version` (5.1), `sklearn_version` (1.4.2), `glue_workers` (2), `soba_webhook_url`.
- `main.tf`: bucket (`force_destroy`), objetos con el código del Glue job, base del catálogo, Glue job, Model Package Group, Lambda + log group, regla de EventBridge.
- `iam.tf`: 3 roles con permisos mínimos (Glue, Lambda, SageMaker). El sandbox permite 10 roles.
- `outputs.tf`: lo lee `scripts/demo.py`; si renombras un output, actualiza `demo.py`.

## Reglas

- **Nunca `apply` ni `destroy` sin confirmación del usuario.** Primero `terraform plan -out=build/<nombre>.tfplan`, mostrar el resumen, y aplicar ese plan.
- La tabla Iceberg la crea el Glue job, no Terraform. Los model packages los crea `demo.py`: `scripts/destroy.sh` los borra antes de `terraform destroy` (si no, falla el borrado del grupo).
- Si el sandbox expiró, el state apunta a recursos que ya no existen: borrar `terraform.tfstate*` y volver a `deploy.sh`.
- `.terraform.lock.hcl` sí se versiona.

## Cuenta permanente `poc-airlines`

- Workspace `poc-airlines` + `env/poc-airlines.tfvars`; el workspace `default` es el sandbox. Antes de cualquier comando: `terraform -chdir=infra workspace show`.
- Plan: `terraform -chdir=infra plan -var-file=env/poc-airlines.tfvars -out=build/poc.tfplan`. Los scripts necesitan `export AWS_PROFILE=poc-airlines`.
- El permission set no tiene IAM de escritura ni `iam:PassRole`: hasta que el admin aplique `permisos_despliegue.json`, solo se pueden crear recursos sin rol (bucket, objetos, catálogo, model package group, log group).
