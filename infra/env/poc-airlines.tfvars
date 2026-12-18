# Permanent POC account (158711196925). Used with the "poc-airlines" workspace:
#   terraform -chdir=infra workspace select poc-airlines
#   terraform -chdir=infra plan -var-file=env/poc-airlines.tfvars
# Same prefix and region as the sandbox: the account's other resources are in us-east-1
# and the SageMaker scikit-learn image is already tested there.
aws_profile        = "poc-airlines"
region             = "us-east-1"
log_retention_days = 30
