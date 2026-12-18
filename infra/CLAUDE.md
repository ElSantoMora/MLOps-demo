# infra/

Terraform for the whole POC. **Local** state on purpose (`terraform.tfstate`, not versioned): the Pluralsight sandbox is deleted every 3 h and recreated from scratch.

- `versions.tf`: providers `aws` (6.x) and `archive`; profile and region as variables.
- `variables.tf`: `region` (us-east-1), `aws_profile` (sandbox), `prefix` (mlops-demo), `glue_version` (5.1), `sklearn_version` (1.4.2), `glue_workers` (2), `soba_webhook_url`.
- `main.tf`: bucket (`force_destroy`), objects with the Glue job code, catalog database, Glue job, Model Package Group, Lambda + log group, EventBridge rule.
- `iam.tf`: 3 least-privilege roles (Glue, Lambda, SageMaker). The sandbox allows 10 roles.
- `outputs.tf`: read by `scripts/demo.py`; if you rename an output, update `demo.py`.

## Rules

- **Never `apply` or `destroy` without the user's confirmation.** First `terraform plan -out=build/<name>.tfplan`, show the summary, and apply that plan.
- The Glue job creates the Iceberg table, not Terraform. `demo.py` creates the model packages: `scripts/destroy.sh` deletes them before `terraform destroy` (otherwise deleting the group fails).
- If the sandbox expired, the state points to resources that no longer exist: delete `terraform.tfstate*` and run `deploy.sh` again.
- `.terraform.lock.hcl` is versioned.

## Permanent account `poc-airlines`

- Workspace `poc-airlines` + `env/poc-airlines.tfvars`; the `default` workspace is the sandbox. Before any command: `terraform -chdir=infra workspace show`.
- Plan: `terraform -chdir=infra plan -var-file=env/poc-airlines.tfvars -out=build/poc.tfplan`. The scripts need `export AWS_PROFILE=poc-airlines`.
- IAM: the administrator added `IAMFullAccess` to the permission set on December 17, so Terraform can manage the roles. `deploy_permissions.json` is the narrower policy that was originally requested.
