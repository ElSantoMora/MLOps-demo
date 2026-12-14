variable "region" {
  description = "Región de AWS (el sandbox permite us-east-1 y us-west-2)"
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "Perfil del AWS CLI"
  type        = string
  default     = "sandbox"
}

variable "prefix" {
  description = "Prefijo de todos los nombres"
  type        = string
  default     = "mlops-demo"
}

variable "dataset" {
  description = "Nombre del dataset y de la tabla Iceberg"
  type        = string
  default     = "booking_events"
}

variable "glue_version" {
  description = "Versión de Glue; 5.1 usa Python 3.11, compatible con scikit-learn 1.4.2"
  type        = string
  default     = "5.1"
}

variable "sklearn_version" {
  description = "Debe coincidir con el contenedor de SageMaker (1.4-2)"
  type        = string
  default     = "1.4.2"
}

variable "glue_workers" {
  description = "Workers G.1X del Glue job (el sandbox permite 4 DPU en total)"
  type        = number
  default     = 2
}

variable "soba_webhook_url" {
  description = "Webhook de SOBA; vacío = el incidente solo se guarda en S3"
  type        = string
  default     = ""
}

variable "log_retention_days" {
  type    = number
  default = 7
}
