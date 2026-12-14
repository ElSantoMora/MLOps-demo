#!/usr/bin/env bash
# Borra los model packages (no los maneja Terraform) y luego toda la infraestructura.
# Terraform muestra el plan de borrado y pide "yes".
source "$(dirname "$0")/_common.sh"
check_identity
"$PY" "$ROOT/scripts/demo.py" purge-models || echo "No se borraron model packages (¿no hay outputs de Terraform?); se sigue con destroy" >&2
"$TF" -chdir="$ROOT/infra" destroy "$@"
