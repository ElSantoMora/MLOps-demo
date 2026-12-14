#!/usr/bin/env bash
# Corre un escenario y muestra el incidente. Uso: scripts/run_scenario.sh S4
source "$(dirname "$0")/_common.sh"
[[ $# -eq 1 ]] || { echo "uso: $0 S0..S5" >&2; exit 2; }
"$PY" "$ROOT/scripts/demo.py" scenario "$1"
