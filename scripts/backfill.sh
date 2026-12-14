#!/usr/bin/env bash
# Sube los datos, corre los 14 días de historia de Data Quality y entrena y registra el modelo.
# Uso: scripts/backfill.sh            (entrena en SageMaker, en paralelo con el backfill)
#      scripts/backfill.sh --local-train   (plan B: entrena en local)
source "$(dirname "$0")/_common.sh"
check_identity
"$PY" "$ROOT/scripts/demo.py" backfill "$@"
