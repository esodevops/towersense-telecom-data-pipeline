"""Provision AWS before running the three daily data tasks."""
import os
from datetime import datetime, timezone

try:
    # Airflow 3 in the local virtual environment
    from airflow.sdk import DAG, Param
    from airflow.providers.standard.operators.bash import BashOperator
except ImportError:
    # Airflow 2 in Docker
    from airflow import DAG
    from airflow.models.param import Param
    from airflow.operators.bash import BashOperator


MANAGED = os.getenv("TOWERSENSE_MANAGED") == "true"


def task(step):
    # Airflow starts a new shell for each task. Read the current resource names.
    return BashOperator(
        task_id=step,
        env={"STEP": step},
        append_env=True,
        cwd="/opt/towersense",
        bash_command="""
            set -eu
            if [ "${TOWERSENSE_MANAGED:-}" != true ]; then
                S3_BUCKET=$(terraform -chdir=terraform output -raw bucket_name)
                ALERT_FUNCTION=$(terraform -chdir=terraform output -raw alert_function)
            fi
            export S3_BUCKET ALERT_FUNCTION
            python3 pipeline.py --step "$STEP" --date {{ ds }}
        """,
    )


with DAG(
    "towersense",
    schedule="@daily",
    is_paused_upon_creation=not MANAGED,
    start_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
) as dag:
    bronze = task("bronze")
    bronze >> task("silver") >> task("gold")

    # Production infrastructure is already provisioned by GitHub Actions.
    if not MANAGED:
        terraform = BashOperator(
            task_id="terraform",
            cwd="/opt/towersense/terraform",
            bash_command="""
                set -euo pipefail
                export TF_VAR_region="${AWS_DEFAULT_REGION:-eu-north-1}"
                terraform init -input=false -no-color
                terraform validate -no-color
                terraform plan -input=false -no-color -out=daily.tfplan
                # Leave deletions and replacements for manual review.
                terraform show -json daily.tfplan | python3 -c '
import json, sys
plan = json.load(sys.stdin)
for resource in plan.get("resource_changes", []):
    if "delete" in resource["change"]["actions"]:
        sys.exit("Review the proposed deletion of " + resource["address"])
'
                terraform apply -input=false -no-color daily.tfplan
            """,
        )

        terraform >> bronze


if not MANAGED:
    # Cleanup is manual. A normal pipeline run never triggers this DAG.

    with DAG(
        "towersense_cleanup",
        schedule=None,
        start_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        catchup=False,
        max_active_runs=1,
        params={
            "action": Param("preview", enum=["preview", "DELETE"], type="string",
                            description="DELETE permanently removes all TowerSense AWS data and resources.")
        },
    ) as cleanup_dag:
        cleanup = BashOperator(
            task_id="cleanup",
            cwd="/opt/towersense",
            env={"ACTION": "{{ params.action }}"},
            append_env=True,
            bash_command="""
                set -eu
                export TF_VAR_region="${AWS_DEFAULT_REGION:-eu-north-1}"
                if [ "$ACTION" = DELETE ]; then
                    python3 -c '
from airflow.models import DagModel, DagRun
from airflow.utils.session import create_session
with create_session() as session:
    daily = session.query(DagModel).filter_by(dag_id="towersense").one()
    active = session.query(DagRun).filter_by(dag_id="towersense").filter(
        DagRun.state.in_(["queued", "running"])
    ).count()
    if not daily.is_paused or active:
        raise SystemExit("Pause towersense and wait for all runs to finish first.")
'
                    python3 terraform/cleanup.py --destroy
                else
                    python3 terraform/cleanup.py
                fi
            """,
        )
