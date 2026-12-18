#!/usr/bin/env bash
# Uploads the data, runs the 14 days of Data Quality history, and trains and registers the model.
# Usage: scripts/backfill.sh            (trains on SageMaker, in parallel with the backfill)
#        scripts/backfill.sh --local-train   (plan B: trains locally)
source "$(dirname "$0")/_common.sh"
check_identity
"$PY" "$ROOT/scripts/demo.py" backfill "$@"
