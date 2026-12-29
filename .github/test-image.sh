#!/usr/bin/env bash
set -euo pipefail

# Mount only test inputs missing from the release image.
docker run --rm --network none \
  -v "$PWD/tests:/opt/towersense/tests:ro" \
  -v "$PWD/aws/alerts.yaml:/opt/towersense/aws/alerts.yaml:ro" \
  -v "$PWD/terraform/cleanup.py:/opt/towersense/terraform/cleanup.py:ro" \
  --entrypoint bash "${1:-towersense:ci}" -ec '
    python -m unittest discover -s tests -v
    python pipeline.py --help
    python /opt/airflow/dags/towersense.py
  '
