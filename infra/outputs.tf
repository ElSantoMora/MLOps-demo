output "region" { value = var.region }
output "prefix" { value = var.prefix }
output "bucket" { value = aws_s3_bucket.lake.id }
output "glue_job_name" { value = aws_glue_job.etl.name }
output "glue_database" { value = aws_glue_catalog_database.lake.name }
output "model_package_group" { value = aws_sagemaker_model_package_group.model.model_package_group_name }
output "sagemaker_role_arn" { value = aws_iam_role.sagemaker.arn }
output "lambda_name" { value = aws_lambda_function.incident.function_name }
