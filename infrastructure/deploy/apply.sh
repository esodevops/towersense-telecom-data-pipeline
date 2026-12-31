#!/usr/bin/env bash
# Runs on EC2 from the newly unpacked release folder.
set -euo pipefail
root=/opt/towersense
release=$PWD
export COMPOSE_PROJECT_NAME=towersense
export COMPOSE_FILE=compose.yaml:infrastructure/deploy/health.yaml

# 1. Download the exact image tested by GitHub Actions.
image="topdandy/towersense-prod@$1"
docker pull "$image"
echo "$image" > image

# 2. Keep credentials and data outside the release.
chmod 755 "$release"
touch "$root/.env"
chmod 600 "$root/.env"
# The Airflow container runs as user 50000.
install -d -o 50000 -g 0 -m 0770 "$root/data"
mkdir -p infrastructure/aws infrastructure/terraform
ln -s "$root/.env" .env
ln -s "$root/data" data

# 3. Use the same startup commands for a new release and a rollback.
start_release() {
  cd "$1" || return 1
  TOWERSENSE_IMAGE=$(cat image) || return 1
  export TOWERSENSE_IMAGE
  docker compose config --quiet || return 1
  docker compose up -d --no-build --force-recreate --wait --wait-timeout 180
}

# 4. Save the new release only after Airflow and Spark are healthy.
if start_release "$release"; then
  ln -sfn "$release" "$root/current"
  echo "Deployment successful."
  exit 0
fi

# 5. Restore the last working release when one exists.
echo "Deployment failed."
if [[ -L "$root/current" ]]; then
  echo "Restoring the previous release."
  start_release "$(readlink -f "$root/current")"
fi
exit 1
