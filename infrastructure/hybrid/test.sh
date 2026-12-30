#!/usr/bin/env bash
# Exercise the launcher offline. The fake tools never contact AWS or GitHub.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export PATH="$tmp:$PATH" AWS_PROFILE=test EXPECTED_ACCOUNT=123456789012
export PRIVATE_SUBNET_ID=subnet-abc LOG="$tmp/changes"

cat > "$tmp/aws" <<'MOCK'
#!/bin/bash
if [[ $1 == sts ]]; then echo 123456789012; else echo '{"AccessKeyId":"test","SecretAccessKey":"test"}'; fi
MOCK
cat > "$tmp/gh" <<'MOCK'
#!/bin/bash
if [[ $1 == variable ]]; then echo "$*" >> "$LOG"; fi
MOCK
cat > "$tmp/docker" <<'MOCK'
#!/bin/bash
case "$*" in
  *list-runs*) echo "[{\"state\":\"$RUN_STATUS\"}]" ;;
  *verified-target*) echo 123456789012/subnet-abc ;;
  *aws_deploy_role_arn*) echo arn:aws:iam::123456789012:role/TowerSenseGitHubProduction ;;
esac
MOCK
printf '#!/bin/bash\nexit 0\n' > "$tmp/sleep"
chmod +x "$tmp"/*

if RUN_STATUS=failed bash infrastructure/hybrid/start.sh; then exit 1; fi
test ! -e "$LOG"
RUN_STATUS=success bash infrastructure/hybrid/start.sh
grep -q 'variable set AWS_DEPLOY_ROLE_ARN' "$LOG"
grep -q 'variable set PRIVATE_SUBNET_ID' "$LOG"
