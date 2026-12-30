"""Manual cleanup in the isolated local operator container only."""
import os
from datetime import datetime, timezone

try:
    from airflow.sdk import DAG, Param
    from airflow.providers.standard.operators.bash import BashOperator
except ImportError:
    from airflow import DAG
    from airflow.models.param import Param
    from airflow.operators.bash import BashOperator

if os.getenv("TOWERSENSE_CLEANUP") == "true" and os.getenv("TOWERSENSE_MANAGED") != "true":
    with DAG(
        "towersense_infrastructure_cleanup",
        schedule=None,
        start_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=False,
        params={
            "mode": Param("preview", enum=["preview", "production", "full"]),
            "confirm": Param("", type=["string", "null"],
                             description="For deletion enter DELETE <mode> <12-digit account ID>"),
        },
    ) as dag:
        cleanup = BashOperator(
            task_id="cleanup",
            env={"MODE": "{{ params.mode }}", "CONFIRM": "{{ params.confirm or '' }}"},
            append_env=True,
            bash_command='python -u /opt/infrastructure/cleanup/cleanup.py --mode "$MODE" --confirm "$CONFIRM"',
            retries=0,
            do_xcom_push=False,
        )
