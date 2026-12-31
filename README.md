# TowerSense | Telecom network intelligence

TowerSense helps Duma Mobile investigate dropped calls, weak signals and customer complaints. It generates a day of synthetic telecom data, cleans it with PySpark, and produces reports and tower alerts. The [project brief](docs/towersense.pdf) describes the business case.

**Start locally.** You can run all three data tasks and query their results without an AWS account, Docker or a database server. For [production](#cicd-on-ec2), GitHub Actions provisions AWS and Airflow schedules the three daily Spark tasks.

[Quick start](#quick-start) · [Data pipeline](#data-pipeline) · [SQL examples](#query-the-data) · [Docker](#spark-in-docker) · [AWS](#aws-setup) · [Airflow](#schedule-with-airflow) · [Cleanup](#clean-up-aws) 

## Quick start

The default batch generates **1,000,000 session IDs and 2,000 complaint IDs**. With deliberate duplicates, Bronze writes 1,010,000 session rows and 2,020 complaint rows before cleaning. The quick start uses `--rows 10000` for a faster practice run.

Run the commands from the folder containing `pipeline.py`. The terminal examples use macOS or Linux.

### Existing checkout

If you already have the project's `venv/` environment, activate it and run a fixed example date.

```bash
source venv/bin/activate
unset S3_BUCKET ALERT_FUNCTION BEDROCK_MODEL MASTER_URL
python pipeline.py --date 2026-12-01 --rows 10000
```

The `unset` command clears cloud destinations and the cluster address for this terminal session. It leaves your `.env` file unchanged.

### First installation

Use Python 3.12 and Java 17 for the local walkthrough. If you already have the repository, skip the first two commands.

```bash
git clone https://github.com/esodevops/towersense-telecom-data-pipeline.git
cd towersense-telecom-data-pipeline
python3.12 --version
java -version
python3.12 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
unset S3_BUCKET ALERT_FUNCTION BEDROCK_MODEL MASTER_URL
python pipeline.py --date 2026-12-01 --rows 10000
```

In VS Code, choose **Python: Select Interpreter** and select `venv/bin/python`. The [requirements](requirements.txt) include PySpark 3.5.5, Faker, NumPy, Boto3, Airflow 3.0.6 and its standard provider. The Docker image runs Airflow 2.10.5 with Python 3.11. Use Docker for the scheduled workflows.

### Check the result

Look for the quality summary, two SQL reports and the alert file path in the terminal.

```bash
head -5 data/bronze/batch_id=2026-12-01/network_sessions.csv
cat data/alerts/batch_id=2026-12-01/alerts.json
```

The example contains 10,100 session rows. Removing 100 duplicates and rejecting 260 invalid records leaves **9,740 valid sessions**. The generator simulates faults on three towers.

| Tower | Sessions marked as dropped |
| ----- | -------------------------: |
| 1     |                     23.81% |
| 2     |                     29.73% |
| 3     |                     32.08% |

These are synthetic results for the example date and size. Other batches can produce different rates.

## Data pipeline

```mermaid
flowchart TD
    A[Airflow daily run] --> T[Terraform]
    T --> B[Bronze · generate CSV]
    L[Local Python run] --> B
    B --> S[Silver · clean and validate]
    S --> R[Rejected rows with reasons]
    S --> G[Gold · Spark SQL and MLlib]
    G --> J[Reports and JSON alerts]
    B -. upload .-> D[(Amazon S3)]
    S -. upload .-> D
    G -. upload .-> D
    G -. optional classification .-> M[Amazon Bedrock]
    G -. send alerts .-> F[AWS Lambda]
    F --> DB[(DynamoDB)]
    F --> C[CloudWatch logs and error alarm]
    C --> N[SNS]
```

[The entry point](pipeline.py) runs Bronze, Silver and Gold in order. Spark reads the **local** files in `data/`, including during Docker runs. [The AWS helper](src/cloud.py) copies outputs to S3 when enabled. A fresh machine needs the local inputs for the selected date before it can run Silver or Gold alone.

### Run individual tasks

```bash
python pipeline.py --step bronze --date 2026-12-01 --rows 10000
python pipeline.py --step silver --date 2026-12-01 --rows 10000
python pipeline.py --step gold --date 2026-12-01
```

| Option     | Default                     | Meaning                                           |
| ---------- | --------------------------- | ------------------------------------------------- |
| `--step` | `all`                     | Run `bronze`, `silver`, `gold` or all three |
| `--date` | Today's date                | Select a batch using `YYYY-MM-DD`               |
| `--rows` | `SESSION_COUNT` or 1,000,000 | Number of session IDs before duplicates           |

Use the same date and session count for Bronze and Silver. For the default batch, allow disk space for CSV files, Parquet and Spark temporary files.

```bash
python pipeline.py --date 2026-12-02
```

Each run overwrites the selected date's output partitions. Other dates remain separate. Writes across tasks are not atomic. After an interruption, rerun the same date and size. Avoid running two writers against the same batch.

### Bronze · generate the source files

[bronze.py](src/bronze.py) writes four linked CSV files, repeating every hundredth row. Session rows are written one at a time. The date seeds the random generator.

| Source                   | IDs in the default batch | Business key      | Example fields                                    |
| ------------------------ | -----------------------: | ----------------- | ------------------------------------------------- |
| `towers.csv`           |                      150 | `tower_id`      | Province, city, technology, site name             |
| `subscribers.csv`      |                    5,000 | `subscriber_id` | Name, phone number, plan                          |
| `network_sessions.csv` |                1,000,000 | `session_id`    | Tower, subscriber, duration, signal, dropped flag |
| `complaints.csv`       |                    2,000 | `complaint_id`  | Subscriber, timestamp, channel, message           |

### Silver · clean and validate

[silver.py](src/silver.py) standardizes column names, trims whitespace and removes duplicate IDs. It normalizes names, provinces and South African telephone numbers, then converts timestamps and numeric fields.

- Missing keys, invalid dates and invalid phone numbers go to the rejects table.
- Sessions must have a known subscriber and tower and a positive duration.
- Missing signal readings stay null and receive a `missing_signal` flag. SQL averages ignore nulls.
- Complaints must reference a known subscriber and contain text. Empty messages never reach classification.

The `quality` table records input counts, unique rows, rejects and reason counts. A rejected row receives the first applicable reason. The task checks saved counts, keys, references and audit fields before uploading Silver. Its expected counts assume the included generator.

### Gold · answer business questions

[gold.py](src/gold.py) builds five Parquet tables and checks totals and complaint labels before publishing alerts.

The [ai-ml](ai-ml/) folder contains [tower clustering](ai-ml/towers.py), [complaint classification](ai-ml/complaints.py), [Bedrock integration](ai-ml/bedrock.py) and [training examples](ai-ml/examples.py) shared with Bronze.

| Table                   | What one row represents | What to look for                                             |
| ----------------------- | ----------------------- | ------------------------------------------------------------ |
| `tower_health`        | One active tower        | Session count, drop percentage and average signal            |
| `regional_usage`      | One province            | Total data usage and session duration                        |
| `daily_network_score` | One network date        | Percentage of sessions without a drop                        |
| `triage`              | One accepted complaint  | Estimated tower, category, sentiment, urgency and classifier |
| `anomalies`           | One active tower        | Cluster assignment and alert flag                            |

**Drop rate.** The denominator includes voice and data sessions. For a voice-only metric, filter to `session_type = 'voice'` before aggregating.

**Complaint attribution.** The pipeline selects the subscriber's latest session in the batch at or before submission. An unmatched complaint retains a null tower. The ranking excludes unmatched cases. A match suggests where to investigate and cannot prove that the tower caused the complaint.

**Classification.** A local naive Bayes model learns from the synthetic phrases used by the generator. The text filter removes the generated identity suffix and keeps known words. Messages with no recognized words go to manual review. This is a training exercise. Use synthetic data only. The filter cannot guarantee anonymization of real complaints.

**Anomalies.** Spark MLlib KMeans divides towers into two groups using drop percentage and signal weakness. A tower must belong to the group with the higher average drop rate and have a drop rate of at least 10% to trigger an alert.

### File locations

| Contents                  | Local path under `data/`             | S3 path under `s3://<bucket>/towersense/` |
| ------------------------- | -------------------------------------- | ------------------------------------------- |
| Raw CSV                   | `bronze/batch_id=<date>/`            | `bronze/batch_id=<date>/`                 |
| Clean Parquet and quality | `silver/<table>/batch_id=<date>/`    | `silver/<table>/batch_id=<date>/`         |
| Rejected records          | `rejects/<table>/batch_id=<date>/`   | `silver/rejects/<table>/batch_id=<date>/` |
| Reports                   | `gold/<table>/batch_id=<date>/`      | `gold/<table>/batch_id=<date>/`           |
| Alert JSON                | `alerts/batch_id=<date>/alerts.json` | `gold/alerts/batch_id=<date>/alerts.json` |

Read a Parquet **table directory** to let Spark discover `batch_id` from its subfolders. The pipeline also records `source_file` and `processed_at` for auditing.

## Query the data

Run the quick start first. In the project terminal, start the interactive shell with `pyspark`.

```bash
source venv/bin/activate
pyspark
```

At the `>>>` prompt, paste the following Python commands. They register temporary SQL views for this session.

```python
spark.read.parquet("data/silver/network_sessions").createOrReplaceTempView("sessions")
spark.read.parquet("data/silver/towers").createOrReplaceTempView("towers")
spark.read.parquet("data/silver/quality").createOrReplaceTempView("quality")
spark.read.parquet("data/gold/triage").createOrReplaceTempView("triage")
spark.sql("SHOW TABLES").show()
```

### How many rows survived cleaning?

```python
spark.sql("""
    SELECT dataset, raw, raw - unique_rows AS duplicates,
           rejected, unique_rows - rejected AS accepted
    FROM quality
    WHERE batch_id = '2026-12-01'
    ORDER BY dataset
""").show()
```

### Which province and technology have the highest drop rate?

Join on both `tower_id` and `batch_id`. Otherwise, each session can match tower records from several dates and inflate the totals.

```python
spark.sql("""
    SELECT t.province, t.technology,
           COUNT(*) AS sessions,
           ROUND(100 * AVG(s.dropped_call_flag), 2) AS dropped_call_pct,
           ROUND(AVG(s.signal_dbm), 1) AS avg_signal_dbm
    FROM sessions s
    JOIN towers t ON t.tower_id = s.tower_id AND t.batch_id = s.batch_id
    WHERE s.batch_id = '2026-12-01'
    GROUP BY t.province, t.technology
    ORDER BY dropped_call_pct DESC
""").show()
```

### Which towers have the most urgent complaints?

```python
spark.sql("""
    SELECT t.tower_id, t.site_name, COUNT(*) AS urgent_complaints
    FROM triage c
    JOIN towers t ON c.tower_id = t.tower_id AND c.batch_id = t.batch_id
    WHERE c.batch_id = '2026-12-01' AND c.urgency = 'high'
    GROUP BY t.tower_id, t.site_name
    ORDER BY urgent_complaints DESC, t.tower_id
    LIMIT 10
""").show()
```

Type `exit()` to return to the terminal. Recreate the views when you start a new shell.

## Spark in Docker

[Compose](compose.yaml) uses the published Docker Hub image to run a Spark master, one worker with two cores and 2 GB of executor capacity, and Airflow. Start Docker Desktop first. Create `.env` only if you do not already have one.

```bash
test -f .env || cp .env.example .env
mkdir -p data
docker compose config --quiet
docker compose up -d --pull always master worker
docker compose ps
```

For interactive SQL, launch PySpark inside the worker. The worker mounts the project data at `/opt/towersense/data`. The master coordinates resources at `spark://master:7077`.

```bash
docker compose exec worker bash
pyspark --master spark://master:7077
```

At `>>>`, confirm the connection with `spark.sparkContext.master` and use the SQL examples above. Exit PySpark with `exit()`, then leave the container with `exit`. Close interactive sessions before running the daily pipeline so the worker has capacity.

## AWS setup

**For automated EC2 deployments, skip to [CI/CD on EC2](#cicd-on-ec2).** This section describes the separate local Terraform and Airflow workflow. Review the plan and potential charges before enabling it. Set a budget and use a dedicated training account. The templates do not configure a budget or automatic expiry for S3 data.

| File                                        | Responsibility                                                                                                                             |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| [infrastructure/terraform/main.tf](infrastructure/terraform/main.tf)       | Private S3 bucket with AES256 encryption, public access blocked and three layer prefixes                                                   |
| [infrastructure/terraform/alerts.tf](infrastructure/terraform/alerts.tf)   | Select two availability zones and manage the `towersense-cli-alerts` CloudFormation stack                                                |
| [infrastructure/aws/alerts.yaml](infrastructure/aws/alerts.yaml)           | Define the Lambda handler, DynamoDB table, IAM permissions, private subnets, DynamoDB gateway endpoint, KMS key, logs, alarm and SNS topic |
| [infrastructure/terraform/cleanup.py](infrastructure/terraform/cleanup.py) | Preview or remove project resources tracked by local Terraform state                                                                       |

The configured region is `eu-north-1`. The bucket name `towersense-bucket-esodevops` is fixed and must be globally available. For a **new deployment** in another account, choose a unique name in `infrastructure/terraform/main.tf` and update the matching safety check in `infrastructure/terraform/cleanup.py`. Changing an existing bucket name can cause replacement. Preserve `infrastructure/terraform/terraform.tfstate` and keep it out of Git.

### Configuration

Compose reads [.env.example](.env.example) after you copy it to `.env`. Local Python reads exported shell variables. It does not automatically load `.env`.

| Variable                        | Purpose                                                                                                                                               |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `SESSION_COUNT`               | Default session IDs per batch. The CLI flag takes precedence.                                                                                         |
| `MASTER_URL`                  | Defaults to `local[2]`. Compose sets `spark://master:7077` for Airflow.                                                                           |
| `AWS_DEFAULT_REGION`          | Region for Boto3. Airflow passes it to Terraform.                                                                                                     |
| `TF_VAR_region`               | Set this to the same region for terminal Terraform and cleanup commands.                                                                              |
| `S3_BUCKET`                   | Enables uploads. Reserve the `towersense/` prefix for this project.                                                                                 |
| `ALERT_FUNCTION`              | Enables synchronous Lambda calls after Gold.                                                                                                          |
| `BEDROCK_MODEL`, `AI_LIMIT` | Set both to enable Bedrock. The default limit is zero. Each Gold run caps requests at 300 and uses the local model for remaining recognized messages. |

Use an AWS identity authorized for the deployment. Keep credentials, state, saved plans and generated data out of source control. For Docker, supply temporary `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` values in the ignored `.env` file when using session credentials. The host's AWS profile directory is not mounted into Airflow.

### Provision from the terminal

Use Terraform and the AWS CLI with a configured profile. Check the account before applying. Skip manual provisioning if you plan to use the daily DAG for initial deployment.

```bash
export AWS_DEFAULT_REGION=eu-north-1
export TF_VAR_region=$AWS_DEFAULT_REGION
aws sts get-caller-identity
terraform -chdir=infrastructure/terraform init
terraform -chdir=infrastructure/terraform validate
terraform -chdir=infrastructure/terraform plan
terraform -chdir=infrastructure/terraform apply
terraform -chdir=infrastructure/terraform output
```

### Publish and verify one batch

```bash
export S3_BUCKET=$(terraform -chdir=infrastructure/terraform output -raw bucket_name)
export ALERT_FUNCTION=$(terraform -chdir=infrastructure/terraform output -raw alert_function)
export ALERT_TABLE=$(terraform -chdir=infrastructure/terraform output -raw alert_table)
python pipeline.py --date 2026-12-01 --rows 10000
aws s3 ls "s3://$S3_BUCKET/towersense/gold/"
aws dynamodb query --table-name "$ALERT_TABLE" \
  --key-condition-expression 'batch_id = :day' \
  --expression-attribute-values '{":day":{"S":"2026-12-01"}}' \
  --query Items --output table
```

Lambda writes one DynamoDB record per `batch_id` and `tower_id`. Repeating an alert updates its drop percentage. A rerun that omits a previous alert leaves that historical record in DynamoDB. The CloudWatch alarm publishes Lambda errors to SNS. Configure a subscription to receive notifications. Lambda logs have 14-day retention.

## Schedule with Airflow

1. Configure AWS access and the region in `.env`. Start all services from the project root.
2. Open [Airflow](http://localhost:8080). Sign in as `admin` using the generated password from the command below.
3. Unpause **towersense** and trigger a run. Open the graph and inspect each task's logs. Airflow passes the logical date as the batch date.

```bash
docker compose up -d --pull always
docker compose ps
docker compose exec airflow cat /opt/airflow/standalone_admin_password.txt
```

The [DAG file](dags/towersense.py) defines two workflows.

| DAG                    | Schedule                          | Execution                                                  |
| ---------------------- | --------------------------------- | ---------------------------------------------------------- |
| `towersense`         | Daily, no catchup, one active run | Terraform → Bronze → Silver → Gold                      |
| `towersense_cleanup` | Manual only                       | Preview by default, permanent removal only with `DELETE` |

The first task initializes and validates Terraform, saves a plan and applies it automatically unless it contains a deletion or replacement. Review CloudFormation template edits separately because a stack update can change resources within the stack. Each downstream task reads the current bucket and Lambda names from Terraform outputs. Avoid running terminal Terraform commands concurrently with the DAG.

```bash
docker compose logs --tail 50 airflow
docker compose logs --tail 50 master worker
docker compose down
```

Stopping Docker leaves AWS resources in place. For unpublished Python changes, run `docker build -t towersense:local .` and then `TOWERSENSE_IMAGE=towersense:local docker compose up -d --pull never`. The DAG, Terraform directory, AWS templates and local data are mounted into Airflow.

## Clean up AWS

These cleanup commands apply only to local state. For CI deployments use the [production state](#production-state-and-cleanup).

**Wait for the daily run to finish, then pause `towersense`.** Confirm there are no queued or running batches. Leave the main DAG paused after cleanup or the next run will recreate resources. Back up any data you want to keep.

### From Airflow

1. Enable `towersense_cleanup` and trigger it with **preview**.
2. Review the AWS account, region, bucket, file count and destroy plan in the task log.
3. If you intend to permanently delete the project data and infrastructure, trigger the cleanup DAG again with **DELETE**.

### From the project terminal

The terminal command does not check the Airflow scheduler. Pause the main DAG yourself first. Use the same AWS account, region and Terraform state as deployment.

```bash
source venv/bin/activate
export AWS_DEFAULT_REGION=eu-north-1
export TF_VAR_region=$AWS_DEFAULT_REGION
python infrastructure/terraform/cleanup.py
```

After reviewing the preview, the permanent removal command is `python infrastructure/terraform/cleanup.py --destroy`. It removes the layer files and applies the destroy plan, including the alert stack and its DynamoDB history. Local files remain. The script refuses unexpected resources, unfamiliar S3 prefixes and versioned buckets.

Verify with `terraform -chdir=infrastructure/terraform state list`. Empty output means no resources remain tracked in this state. If cleanup fails, retain the state file, correct the reported problem and preview again.

## Tests

Run these checks from the project root with `venv` active. The unit tests mock AWS calls and do not deploy infrastructure.

```bash
python -m unittest discover -s tests -v
python pipeline.py --help
docker compose config --quiet
terraform -chdir=infrastructure/terraform fmt -check
```

## CI/CD on EC2

[GitHub Actions](.github/workflows/cicd.yml) checks pull requests to `main` and pushes to `cicd-pipeline`. Only pushes to `cicd-pipeline` publish and deploy. Merging into main does not enable production deployment from main.

The `ci-pipeline` branch publishes `topdandy/towersense:ci`. The `cicd-pipeline` branch publishes to the separate `topdandy/towersense-prod` repository. Ensure the Docker Hub token can push there and the EC2 host can pull it. The local setup scheduler uses the image `towersense-production:latest` and container name `towersense-production`.

Terraform validation, Compose validation and tests inside both AMD64 and ARM64 images precede publication. Docker Hub gets architecture-specific staging tags plus `topdandy/towersense-prod:cicd` and `cicd-<commit-sha>`. Deployment uses the immutable multi-platform digest. Compose defaults to `topdandy/towersense-prod:cicd` for all three services. Use `docker compose up -d --pull always` to fetch the latest published build. Set `TOWERSENSE_IMAGE` to override the tag or pin a digest.

### Deploy from a push

Once the [GitHub identity](infrastructure/bootstrap/README.md) is in place, use the [automatic deployment](#automatic-deployment) for every release, including the first push after production cleanup. GitHub needs the production variable `AWS_DEPLOY_ROLE_ARN`, both Docker Hub secrets and access to the existing subnet. Local Airflow can stay off.

**Use production cleanup between deployments.** It removes application data and compute while retaining the GitHub identity and versioned Terraform state bucket. The bucket may incur storage and request charges. Reserve full cleanup for permanent decommissioning. After full cleanup, restore the [bootstrap identity](infrastructure/bootstrap/README.md) once before pushing again.

### Optional hybrid setup with local Airflow

Use this alternative for initial setup or recovery if you want to provision the application locally before the first push. The local scheduler provisions IAM, the data lake, alerts and EC2. A push to `cicd-pipeline` then delivers the containers. Production Airflow runs the daily batches. Your Mac can be off after the handoff.

**Before starting**

The setup applies Terraform automatically and creates billable resources. Review [bootstrap](infrastructure/bootstrap), [production](infrastructure/production) and both CloudFormation templates first. Existing stacks or buckets must be imported or migrated before use. Do not run the legacy local provisioning DAG or push a deployment during setup.

1. Restrict the GitHub `production` environment to the protected `cicd-pipeline` branch. The host needs Docker Desktop, AWS CLI v2, GitHub CLI and jq. Sign in to GitHub with permission to set environment variables. Keep the existing repository secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`. EC2 expects public pulls.
2. Select a local AWS profile with IAM provisioning, infrastructure and Systems Manager access. Use a session that lasts through setup. From the project root, check the account and available subnets.

```bash
export AWS_PROFILE=default
export AWS_DEFAULT_REGION=eu-north-1
aws sts get-caller-identity
aws iam list-open-id-connect-providers
aws ec2 describe-subnets --query 'Subnets[].[SubnetId,VpcId,MapPublicIpOnLaunch]' --output table
gh auth status
```

3. If this account already has an externally managed GitHub OIDC provider, set `reuse_github_provider = true` in `infrastructure/bootstrap/terraform.tfvars`. For an existing bootstrap state preserve its original choice. See the [bootstrap guide](infrastructure/bootstrap/README.md) for details. Skip its manual Terraform commands when using this launcher.
4. Replace the account placeholder below. The launcher and Terraform read [host-subnet.txt](infrastructure/production/host-subnet.txt). The selected subnet assigns the EC2 host a billable public IPv4 address. The launcher verifies an active internet gateway route. The security group allows no inbound connections. Use Session Manager for access. No NAT gateway is created. Changing the subnet can replace an existing host.

```bash
export EXPECTED_ACCOUNT=YOUR_12_DIGIT_ACCOUNT_ID
bash infrastructure/hybrid/start.sh
```

The [setup DAG](dags/towersense_setup.py) runs once automatically on a dedicated local Airflow instance at [localhost:8081](http://localhost:8081). To sign in as admin, open another terminal and run

```bash
docker exec towersense-production cat /opt/airflow/standalone_admin_password.txt
```

The launcher waits for SSM registration, updates `AWS_DEPLOY_ROLE_ARN` in the GitHub production environment and stops the setup containers. GitHub credentials stay on the host. Bootstrap state stays in `infrastructure/bootstrap/terraform.tfstate`. Back it up securely. Production uses the same versioned S3 state as CI. Both plan checks reject Terraform deletions and replacements. Changes inside CloudFormation can still replace resources.

If setup fails, inspect the task logs and clear the failed task and downstream tasks after correcting the issue. Run the launcher again to resume monitoring. The persistent setup volume remembers the first run. Restarting it does not automatically repeat provisioning. To remove the setup container after an interrupted run, use `docker rm -f towersense-production` only after confirming Terraform is no longer running. Keep the setup volume and state files.

### Automatic deployment

After committing your changes, push from the project directory. This can create billable AWS resources including a t3.large and a 50 GiB encrypted disk.

```bash
git push -u origin cicd-pipeline
```

Follow **Actions → TowerSense CI/CD**. No manual CloudFormation launch, instance ID entry or Airflow trigger is needed for a fresh deployment.

1. [state.sh](infrastructure/production/state.sh) creates or reuses a private, versioned state bucket. Terraform locks the state in S3.
2. [Production Terraform](infrastructure/production/main.tf) plans the [data lake](infrastructure/terraform/main.tf), [alert stack](infrastructure/aws/alerts.yaml) and [EC2 stack](infrastructure/deploy/host.yaml). CI rejects Terraform deletions and replacements before applying the saved plan. This check cannot detect replacements inside CloudFormation updates.
3. CI reads the instance ID, bucket and Lambda name from Terraform. It waits for SSM, then [send.sh](infrastructure/deploy/send.sh) delivers the release and [apply.sh](infrastructure/deploy/apply.sh) starts the tested image. An unhealthy release triggers an attempt to restore the previous containers. Infrastructure changes persist.
4. The EC2 instance profile grants access to the project S3 prefix and alert function. In production the daily DAG starts unpaused on first creation and schedules Bronze → Silver → Gold. Airflow preserves an existing pause. A push deploys code without forcing another batch.

To open Airflow, use the AWS CLI and Session Manager plugin with an authorized operator profile.

```bash
export AWS_DEFAULT_REGION=eu-north-1
INSTANCE=$(aws cloudformation describe-stacks --stack-name towersense-host --query 'Stacks[0].Outputs[?OutputKey==`EC2InstanceId`].OutputValue' --output text)
aws ssm start-session --target "$INSTANCE" --document-name AWS-StartPortForwardingSession --parameters '{"portNumber":["8080"],"localPortNumber":["18080"]}'
```

Open [Airflow](http://127.0.0.1:18080). In a separate Session Manager shell, run `sudo docker exec towersense-airflow-1 cat /opt/airflow/standalone_admin_password.txt` for the initial admin password.

### Production state and cleanup

Run [cleanup.py](infrastructure/cleanup/cleanup.py) from your Mac with an authorized operator profile. The GitHub role is deliberately insufficient. This tool is for the hybrid production deployment in `eu-north-1`. The [local-only cleanup](#clean-up-aws) handles the separate legacy state.

| Mode | Removed | Preserved |
|---|---|---|
| `preview` (default) | Nothing | All resources |
| `production` | Lake files and bucket, alert stack and history, host stack, retained root disk | Bootstrap IAM and versioned state bucket |
| `full` | Production plus bootstrap-managed IAM, all state versions and the state bucket | Existing network, externally managed OIDC provider, local files and GitHub settings |

**Before deleting anything**, stop deployment pushes and wait for GitHub Actions and setup runs to finish. Pause the production `towersense` DAG and wait for queued and running batches to finish. Back up any data, Terraform state and disk contents you need. A future push can recreate production. Destruction is permanent and can leave partial changes if AWS rejects a step.

#### Step 1. Preview on your Mac

From the repository root, replace the account placeholder using the original AWS account. Keep your bootstrap state in `infrastructure/bootstrap/terraform.tfstate`.

```bash
source venv/bin/activate
export AWS_PROFILE=default
export AWS_DEFAULT_REGION=eu-north-1
export EXPECTED_ACCOUNT=YOUR_12_DIGIT_ACCOUNT_ID
aws sts get-caller-identity
python infrastructure/cleanup/cleanup.py
```

Check the account, resource addresses, bucket file counts and disk IDs. The preview covers both scopes when bootstrap state is present. It does not send an SSM command or delete anything.

#### Step 2. Choose one removal mode

For a temporary teardown with the GitHub identity and Terraform backend available for redeployment, use

```bash
python infrastructure/cleanup/cleanup.py --mode production --confirm "DELETE production $EXPECTED_ACCOUNT"
```

For permanent teardown including bootstrap and remote state, use

```bash
python infrastructure/cleanup/cleanup.py --mode full --confirm "DELETE full $EXPECTED_ACCOUNT"
```

The script verifies the production scheduler through SSM on a running host. It checks the destroy plans, removes recognized lake data, applies production teardown, and deletes the verified root disk after detachment. It checks for remaining stacks. Full cleanup also checks for shared OIDC trust and removes bootstrap resources before deleting versioned state. Never run two cleanups concurrently. If a check fails, keep the state, fix the reported issue and preview again.

#### Alternative: manual local Airflow cleanup

Use the same account and subnet variables from step 1. Supply your AWS session to this dedicated local container from a subshell.

```bash
(
  eval "$(aws configure export-credentials --profile "$AWS_PROFILE" --format env)"
  docker compose --env-file /dev/null -f infrastructure/cleanup/compose.yaml up -d --build
)
docker exec towersense-cleanup-cleanup-1 cat /opt/airflow/standalone_admin_password.txt
```

Sign in as `admin` at [localhost:8082](http://localhost:8082). Trigger `towersense_infrastructure_cleanup` with `preview`. Review the log. For permanent removal, trigger again with mode `full` and confirmation `DELETE full 123456789012`, substituting your actual account. For production only, enter `DELETE production 123456789012`. This DAG has no schedule. After it finishes, stop and remove the credential-bearing container with `docker stop towersense-cleanup-cleanup-1` followed by `docker rm towersense-cleanup-cleanup-1`.

#### Step 3. Check what remains

Run preview again. AWS may keep a KMS key pending deletion. The tool does not search for orphaned disks from earlier host replacements, old retained keys, snapshots, unrelated buckets or separately created NAT gateways. Review those separately. A shared Terraform-owned OIDC provider blocks full cleanup until its ownership is resolved. Restore missing state from backups rather than guessing ownership from names.

After full cleanup, keep the empty bootstrap state and any backups secure. Before provisioning again, clear the old one-time setup run in the local setup scheduler so it cannot reuse a stale success.
