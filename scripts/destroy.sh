#!/usr/bin/env bash
# Deletes the model packages (Terraform does not manage them) and then the whole infrastructure.
# Terraform shows the destroy plan and asks for "yes".
source "$(dirname "$0")/_common.sh"
check_identity
"$PY" "$ROOT/scripts/demo.py" purge-models || echo "No se borraron model packages (¿no hay outputs de Terraform?); se sigue con destroy" >&2
"$TF" -chdir="$ROOT/infra" destroy "$@"
