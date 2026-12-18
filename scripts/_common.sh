# Common variables; the other scripts load this file with "source".
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export AWS_PROFILE="${AWS_PROFILE:-sandbox}"
if [[ -x "$ROOT/.venv/Scripts/python" ]]; then PY="$ROOT/.venv/Scripts/python"   # Windows
elif [[ -x "$ROOT/.venv/bin/python" ]]; then PY="$ROOT/.venv/bin/python"
else PY="python3"; fi
TF="${TERRAFORM:-terraform}"

check_identity() {
  echo "Perfil $AWS_PROFILE:"
  aws sts get-caller-identity --query '[Account,Arn]' --output text || {
    echo "Las credenciales del perfil $AWS_PROFILE no sirven: actualízalas con 'aws configure --profile $AWS_PROFILE'" >&2
    exit 1
  }
}
