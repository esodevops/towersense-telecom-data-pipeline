#!/usr/bin/env bash
# Runs on the GitHub Actions runner.
set -euo pipefail

# 1. Check the destination and the Docker image ID.
if [[ ! $INSTANCE =~ ^i-[0-9a-f]{8,17}$ || ! $DIGEST =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Check EC2_INSTANCE_ID and the published image digest." >&2
  exit 1
fi

# 2. Package only the files needed on EC2. Leave credentials and state behind.
git archive --format=tar.gz --output=release.tar.gz HEAD \
  compose.yaml infrastructure/deploy/health.yaml infrastructure/deploy/apply.sh \
  dags/towersense.py

# Pass the Terraform outputs for this release, never AWS credentials.
[[ $BUCKET =~ ^[a-z0-9.-]+$ && $FUNCTION =~ ^[a-zA-Z0-9_-]+$ ]] || exit 1

# 3. Systems Manager sends text, so encode the archive for transport.
archive=$(base64 -w0 release.tar.gz)
cat > remote.sh <<EOF_REMOTE
set -e
mkdir -p /opt/towersense
cd /opt/towersense
release=\$(mktemp -d /opt/towersense/release.XXXXXXXX)
cd "\$release"
echo '$archive' | base64 -d | tar xz
cloud-init status --wait
echo 'S3_BUCKET=$BUCKET' > runtime.env
echo 'ALERT_FUNCTION=$FUNCTION' >> runtime.env
flock -n /opt/towersense/.deploy.lock bash infrastructure/deploy/apply.sh '$DIGEST'
EOF_REMOTE

# 4. Send the commands and save the tracking number.
jq -Rs '{commands: [.], executionTimeout: ["1200"]}' remote.sh > commands.json
aws ssm send-command \
  --instance-ids "$INSTANCE" \
  --document-name AWS-RunShellScript \
  --parameters file://commands.json \
  --timeout-seconds 120 \
  --query Command.CommandId \
  --output text > command-id.txt

command_id=$(cat command-id.txt)
echo "Systems Manager command $command_id"

# 5. Check every ten seconds. An accepted command can still fail on EC2.
for attempt in {1..135}; do
  sleep 10
  status=$(aws ssm get-command-invocation \
    --command-id "$command_id" \
    --instance-id "$INSTANCE" \
    --query Status --output text) || continue

  echo "Deployment status: $status"
  case "$status" in
    Success) exit 0 ;;
    Pending|InProgress|Delayed) continue ;;
    *) echo "Check command $command_id in Systems Manager."; exit 1 ;;
  esac
done

echo "Timed out waiting for EC2."
exit 1
