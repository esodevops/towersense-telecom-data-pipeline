#!/usr/bin/env bash
# Run from the repository root. Keep GitHub credentials on the host.
set -euo pipefail
: "${AWS_PROFILE:?Choose your local AWS profile}"
: "${EXPECTED_ACCOUNT:?Set the expected 12-digit AWS account ID}"
: "${PRIVATE_SUBNET_ID:?Choose the private subnet in eu-north-1}"
export AWS_DEFAULT_REGION=eu-north-1
export EXPECTED_ACCOUNT PRIVATE_SUBNET_ID
repo=esodevops/towersense-telecom-data-pipeline
compose=(docker compose --env-file /dev/null -f infrastructure/hybrid/compose.yaml)

# Confirm access before creating billable resources.
gh api "repos/$repo/environments/production" --silent
if [[ $(aws sts get-caller-identity --query Account --output text) != "$EXPECTED_ACCOUNT" ]]; then
  echo "Wrong AWS account." >&2
  exit 1
fi

# Export the selected profile only in this process and its setup container.
session=$(aws configure export-credentials --profile "$AWS_PROFILE" --format process)
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
AWS_ACCESS_KEY_ID=$(jq -er .AccessKeyId <<< "$session")
AWS_SECRET_ACCESS_KEY=$(jq -er .SecretAccessKey <<< "$session")
AWS_SESSION_TOKEN=$(jq -r '.SessionToken // ""' <<< "$session")
unset session

"${compose[@]}" up -d --build
echo "Watch towersense_setup at http://localhost:8081"
echo "Read the initial admin password with docker exec towersense-setup-setup-1 cat /opt/airflow/standalone_admin_password.txt"

# Wait for the scheduler's one-time run. Never push code from the setup script.
for attempt in {1..180}; do
  sleep 20
  runs=$("${compose[@]}" exec -T setup airflow dags list-runs -d towersense_setup -o json 2>/dev/null) || continue
  status=$(jq -r '.[0].state // "waiting"' <<< "$runs") || continue
  echo "Setup: $status"
  case "$status" in
    success)
      target=$("${compose[@]}" exec -T setup cat /opt/airflow/verified-target)
      if [[ "$target" != "$EXPECTED_ACCOUNT/$PRIVATE_SUBNET_ID" ]]; then
        echo "The completed setup belongs to another account or subnet." >&2
        exit 1
      fi
      role=$("${compose[@]}" exec -T setup terraform -chdir=/opt/infra/bootstrap output -raw aws_deploy_role_arn)
      [[ "$role" == "arn:aws:iam::$EXPECTED_ACCOUNT:role/TowerSenseGitHubProduction" ]]
      gh variable set AWS_DEPLOY_ROLE_ARN --repo "$repo" --env production --body "$role"
      gh variable set PRIVATE_SUBNET_ID --repo "$repo" --env production --body "$PRIVATE_SUBNET_ID"
      "${compose[@]}" down
      echo "Ready. Push cicd-pipeline to deploy the application."
      exit 0 ;;
    failed) echo "Review the failed task in Airflow and clear it before retrying."; exit 1 ;;
  esac
done
echo "Timed out. Check the setup DAG before retrying." >&2
exit 1
