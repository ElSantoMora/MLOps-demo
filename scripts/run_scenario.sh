#!/usr/bin/env bash
# Corre un escenario y muestra el incidente. Uso: scripts/run_scenario.sh S4 [--date 2026-12-15]
source "$(dirname "$0")/_common.sh"
[[ $# -ge 1 ]] || { echo "uso: $0 S0..S8 [--date AAAA-MM-DD]" >&2; exit 2; }
"$PY" "$ROOT/scripts/demo.py" scenario "$@"
