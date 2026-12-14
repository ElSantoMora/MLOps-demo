#!/usr/bin/env bash
# Crea la infraestructura con Terraform (también sube el código del Glue job y la Lambda).
# Terraform muestra el plan y pide "yes" antes de crear nada.
source "$(dirname "$0")/_common.sh"
check_identity
"$TF" -chdir="$ROOT/infra" init -input=false
"$TF" -chdir="$ROOT/infra" apply "$@"
