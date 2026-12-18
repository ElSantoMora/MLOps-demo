variable "region" {
  description = "AWS region (the sandbox allows us-east-1 and us-west-2)"
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "AWS CLI profile"
  type        = string
  default     = "sandbox"
}

variable "prefix" {
  description = "Prefix for every name"
  type        = string
  default     = "mlops-demo"
}

variable "dataset" {
  description = "Name of the dataset and of the Iceberg table"
  type        = string
  default     = "booking_events"
}

variable "glue_version" {
  description = "Glue version; 5.1 uses Python 3.11, compatible with scikit-learn 1.4.2"
  type        = string
  default     = "5.1"
}

variable "sklearn_version" {
  description = "Must match the SageMaker container (1.4-2)"
  type        = string
  default     = "1.4.2"
}

variable "glue_workers" {
  description = "G.1X workers of the Glue job (the sandbox allows 4 DPU in total)"
  type        = number
  default     = 2
}

variable "soba_webhook_url" {
  description = "SOBA webhook; empty = the incident is only stored in S3"
  type        = string
  default     = ""
}

variable "log_retention_days" {
  type    = number
  default = 7
}
