#!/usr/bin/env bash
set -euo pipefail
plan="/opt/airflow/$1.tfplan"
terraform plan -lock-timeout=5m -out="$plan"
terraform show -json "$plan" | python -c '
import json, sys
for resource in json.load(sys.stdin).get("resource_changes", []):
    if "delete" in resource["change"]["actions"]:
        sys.exit("Blocked deletion or replacement of " + resource["address"])
'
