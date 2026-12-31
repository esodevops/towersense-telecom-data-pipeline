#!/usr/bin/env bash
set -euo pipefail

# Mount only test inputs missing from the release image.
docker run --rm --network none \
  -v "$PWD/dags/towersense_setup.py:/tmp/towersense_setup.py:ro" \
  -v "$PWD/dags/towersense_cleanup.py:/tmp/towersense_cleanup.py:ro" \
  -v "$PWD/infrastructure/cleanup:/opt/towersense/infrastructure/cleanup:ro" \
  -v "$PWD/tests:/opt/towersense/tests:ro" \
  -v "$PWD/infrastructure/aws/alerts.yaml:/opt/towersense/infrastructure/aws/alerts.yaml:ro" \
  -v "$PWD/infrastructure/terraform/cleanup.py:/opt/towersense/infrastructure/terraform/cleanup.py:ro" \
  --entrypoint bash "${1:-towersense:ci}" -ec '
    python -m unittest discover -s tests -v
    python -m unittest infrastructure.cleanup.test_cleanup
    TOWERSENSE_CLEANUP=true python /tmp/towersense_cleanup.py
    python pipeline.py --help
    python /opt/airflow/dags/towersense.py
    TOWERSENSE_MANAGED=true python /opt/airflow/dags/towersense.py
    TOWERSENSE_SETUP=true python /tmp/towersense_setup.py
  '
