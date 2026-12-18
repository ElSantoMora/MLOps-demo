data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  bucket     = "${var.prefix}-${local.account_id}-${var.region}"
  database   = replace(var.prefix, "-", "_")
  job_name   = "${var.prefix}-etl"
}

# ---------------- S3 ----------------
resource "aws_s3_bucket" "lake" {
  bucket        = local.bucket
  force_destroy = true # the sandbox is ephemeral; destroy.sh empties everything
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Glue job code: the script and the modules it imports.
resource "aws_s3_object" "glue_script" {
  bucket = aws_s3_bucket.lake.id
  key    = "scripts/glue/etl_job.py"
  source = "${path.module}/../glue/etl_job.py"
  etag   = filemd5("${path.module}/../glue/etl_job.py")
}

resource "aws_s3_object" "glue_modules" {
  for_each = {
    "dq.py"       = "${path.module}/../glue/dq.py"
    "features.py" = "${path.module}/../ml/features.py"
  }
  bucket = aws_s3_bucket.lake.id
  key    = "scripts/glue/${each.key}"
  source = each.value
  etag   = filemd5(each.value)
}

# ---------------- Glue ----------------
resource "aws_glue_catalog_database" "lake" {
  name = local.database
}

resource "aws_glue_job" "etl" {
  name              = local.job_name
  role_arn          = aws_iam_role.glue.arn
  glue_version      = var.glue_version
  worker_type       = "G.1X"
  number_of_workers = var.glue_workers
  timeout           = 30
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${aws_s3_bucket.lake.id}/${aws_s3_object.glue_script.key}"
  }

  execution_property {
    max_concurrent_runs = 1
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--datalake-formats"                 = "iceberg"
    "--additional-python-modules"        = "scikit-learn==${var.sklearn_version}"
    "--extra-py-files"                   = join(",", [for o in aws_s3_object.glue_modules : "s3://${aws_s3_bucket.lake.id}/${o.key}"])
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-metrics"                   = "true"
    "--TempDir"                          = "s3://${aws_s3_bucket.lake.id}/tmp/"
    "--BUCKET"                           = aws_s3_bucket.lake.id
    "--DATASET"                          = var.dataset
    "--DATABASE"                         = aws_glue_catalog_database.lake.name
    "--MODEL_PACKAGE_GROUP"              = aws_sagemaker_model_package_group.model.model_package_group_name
    # Default values; run_scenario.sh and backfill.sh override them on each run.
    "--INPUT_KEY"  = "raw/scenarios/S0_2026-12-14.csv"
    "--BATCH_DATE" = "2026-12-14"
    "--SCENARIO"   = "S0"
    "--MODE"       = "scenario"
  }
}

# ---------------- SageMaker ----------------
resource "aws_sagemaker_model_package_group" "model" {
  model_package_group_name        = "${var.prefix}-isolation-forest"
  # Description kept in Spanish: changing it would replace the group (and its model versions).
  model_package_group_description = "Isolation Forest por ventanas de 1 hora (booking events)"
}

# ---------------- Lambda ----------------
data "archive_file" "lambda" {
  type        = "zip"
  output_path = "${path.module}/build/incident_lambda.zip"
  source {
    content  = file("${path.module}/../lambda/handler.py")
    filename = "handler.py"
  }
  source {
    content  = file("${path.module}/../lambda/incident.py")
    filename = "incident.py"
  }
}

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${var.prefix}-incident"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "incident" {
  function_name    = "${var.prefix}-incident"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  timeout          = 30
  memory_size      = 256

  environment {
    variables = {
      BUCKET           = aws_s3_bucket.lake.id
      RESULTS_PREFIX   = "results/"
      INCIDENTS_PREFIX = "incidents/"
      SOBA_WEBHOOK_URL = var.soba_webhook_url
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda]
}

# ---------------- EventBridge ----------------
resource "aws_cloudwatch_event_rule" "glue_succeeded" {
  name        = "${var.prefix}-glue-succeeded"
  # Description kept in Spanish so the deployed rule does not change.
  description = "El Glue job terminó bien: la Lambda arma el incidente con su resumen"
  event_pattern = jsonencode({
    source        = ["aws.glue"]
    "detail-type" = ["Glue Job State Change"]
    detail = {
      jobName = [aws_glue_job.etl.name]
      state   = ["SUCCEEDED"]
    }
  })
}

resource "aws_cloudwatch_event_target" "lambda" {
  rule = aws_cloudwatch_event_rule.glue_succeeded.name
  arn  = aws_lambda_function.incident.arn
}

resource "aws_lambda_permission" "events" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.incident.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.glue_succeeded.arn
}
