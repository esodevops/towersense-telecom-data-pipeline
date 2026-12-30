"""One-time Terraform orchestration for the dedicated local scheduler."""
import os
from datetime import datetime, timezone

try:
    from airflow.sdk import DAG
    from airflow.providers.standard.operators.bash import BashOperator
except ImportError:
    from airflow import DAG
    from airflow.operators.bash import BashOperator


def step(name, folder, command):
    return BashOperator(
        task_id=name,
        cwd=f"/opt/infra/{folder}",
        env={"TF_DATA_DIR": f"/opt/airflow/terraform-{folder}"},
        append_env=True,
        bash_command="set -euo pipefail\n" + command,
        do_xcom_push=False,
    )


# A normal Airflow installation must never schedule this DAG by discovery.
if os.getenv("TOWERSENSE_SETUP") == "true" and os.getenv("TOWERSENSE_MANAGED") != "true":
    with DAG(
        "towersense_setup",
        schedule="@once",
        start_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
        is_paused_upon_creation=False,
        catchup=False,
        max_active_runs=1,
    ) as dag:
        verify = step("verify_account_and_subnet", "hybrid", "python verify.py")
        init = step("bootstrap_init", "bootstrap", "terraform init -lockfile=readonly")
        validate = step("bootstrap_validate", "bootstrap", "terraform validate")
        plan = step("bootstrap_plan", "bootstrap", "bash ../hybrid/plan.sh bootstrap")
        apply = step("bootstrap_apply", "bootstrap", "terraform apply /opt/airflow/bootstrap.tfplan")
        verify >> init >> validate >> plan >> apply

        backend = step("production_init", "production", "python ../hybrid/backend.py")
        check = step("production_validate", "production", "terraform validate")
        preview = step("production_plan", "production", "bash ../hybrid/plan.sh production")
        provision = step("production_apply", "production", "terraform apply /opt/airflow/production.tfplan")
        handoff = step("verify_host", "production", "python ../hybrid/verify.py --host")
        apply >> backend >> check >> preview >> provision >> handoff
