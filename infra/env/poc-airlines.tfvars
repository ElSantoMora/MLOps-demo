# Cuenta permanente de la POC (158711196925). Se usa con el workspace "poc-airlines":
#   terraform -chdir=infra workspace select poc-airlines
#   terraform -chdir=infra plan -var-file=env/poc-airlines.tfvars
# Mismo prefijo y región que el sandbox: los demás recursos de la cuenta están en us-east-1
# y la imagen de scikit-learn de SageMaker ya está probada ahí.
aws_profile        = "poc-airlines"
region             = "us-east-1"
log_retention_days = 30
