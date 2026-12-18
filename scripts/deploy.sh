#!/usr/bin/env bash
# Creates the infrastructure with Terraform (it also uploads the Glue job and Lambda code).
# Terraform shows the plan and asks for "yes" before creating anything.
source "$(dirname "$0")/_common.sh"
check_identity
"$TF" -chdir="$ROOT/infra" init -input=false
"$TF" -chdir="$ROOT/infra" apply "$@"
