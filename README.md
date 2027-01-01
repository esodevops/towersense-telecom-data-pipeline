[![TowerSense CI/CD](https://github.com/esodevops/towersense-telecom-data-pipeline/actions/workflows/cicd.yml/badge.svg)](https://github.com/esodevops/towersense-telecom-data-pipeline/actions/workflows/cicd.yml)

# TowerSense | Telecom network intelligence

TowerSense helps Duma Mobile investigate dropped calls, weak signals and customer complaints. It generates a day of synthetic telecom data, cleans it with PySpark, and produces reports and tower alerts. The [project brief](docs/towersense.pdf) describes the business case.

**Start locally.** You can run all three data tasks and query their results without an AWS account, Docker or a database server. For scheduled runs, Airflow starts Terraform first and then runs the same Python tasks on a Docker Spark cluster.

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

| Option     | Default                        | Meaning                                           |
| ---------- | ------------------------------ | ------------------------------------------------- |
| `--step` | `all`                        | Run `bronze`, `silver`, `gold` or all three |
| `--date` | Today's date                   | Select a batch using `YYYY-MM-DD`               |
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

[Compose](compose.yaml) uses the [Dockerfile](Dockerfile) to run a Spark master, one worker with two cores and 2 GB of executor capacity, and Airflow. Start Docker Desktop first. Create `.env` only if you do not already have one.

```bash
test -f .env || cp .env.example .env
mkdir -p data
docker compose config --quiet
docker compose up -d --build master worker
docker compose ps
```

For interactive SQL, launch PySpark inside the worker. The worker mounts the project data at `/opt/towersense/data`. The master coordinates resources at `spark://master:7077`.

```bash
docker compose exec worker bash
pyspark --master spark://master:7077
```

At `>>>`, confirm the connection with `spark.sparkContext.master` and use the SQL examples above. Exit PySpark with `exit()`, then leave the container with `exit`. Close interactive sessions before running the daily pipeline so the worker has capacity.

## AWS setup

**AWS is optional for local Python runs. The scheduled Airflow DAG provisions AWS resources.** Review the plan and potential charges before enabling it. Set a budget and use a dedicated training account. The templates do not configure a budget or automatic expiry for S3 data.

| File                                        | Responsibility                                                                                                                             |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| [terraform/main.tf](terraform/main.tf)       | Private S3 bucket with AES256 encryption, public access blocked and three layer prefixes                                                   |
| [terraform/alerts.tf](terraform/alerts.tf)   | Select two availability zones and manage the `towersense-cli-alerts` CloudFormation stack                                                |
| [aws/alerts.yaml](aws/alerts.yaml)           | Define the Lambda handler, DynamoDB table, IAM permissions, private subnets, DynamoDB gateway endpoint, KMS key, logs, alarm and SNS topic |
| [terraform/cleanup.py](terraform/cleanup.py) | Preview or remove project resources tracked by local Terraform state                                                                       |

The configured region is `eu-north-1`. The bucket name `towersense-bucket-esodevops` is fixed and must be globally available. For a **new deployment** in another account, choose a unique name in `terraform/main.tf` and update the matching safety check in `terraform/cleanup.py`. Changing an existing bucket name can cause replacement. Preserve `terraform/terraform.tfstate` and keep it out of Git.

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
terraform -chdir=terraform init
terraform -chdir=terraform validate
terraform -chdir=terraform plan
terraform -chdir=terraform apply
terraform -chdir=terraform output
```

### Publish and verify one batch

```bash
export S3_BUCKET=$(terraform -chdir=terraform output -raw bucket_name)
export ALERT_FUNCTION=$(terraform -chdir=terraform output -raw alert_function)
export ALERT_TABLE=$(terraform -chdir=terraform output -raw alert_table)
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
docker compose up -d --build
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

Stopping Docker leaves AWS resources in place. Rebuild the image after editing Python pipeline files. The DAG, Terraform directory, AWS templates and local data are mounted into Airflow.

## Clean up AWS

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
python terraform/cleanup.py
```

After reviewing the preview, the permanent removal command is `python terraform/cleanup.py --destroy`. It removes the layer files and applies the destroy plan, including the alert stack and its DynamoDB history. Local files remain. The script refuses unexpected resources, unfamiliar S3 prefixes and versioned buckets.

Verify with `terraform -chdir=terraform state list`. Empty output means no resources remain tracked in this state. If cleanup fails, retain the state file, correct the reported problem and preview again.

## Tests

Run these checks from the project root with `venv` active. The unit tests mock AWS calls and do not deploy infrastructure.

```bash
python -m unittest discover -s tests -v
python pipeline.py --help
docker compose config --quiet
terraform -chdir=terraform fmt -check
```

## CI and Docker Hub

[GitHub Actions](.github/workflows/ci.yml) checks pushes to `ci-pipeline` and pull requests targeting `main`. It validates Terraform and Compose, builds the image, then runs the unit tests, CLI check and Airflow DAG import inside that image without network access. CI does not provision AWS or run the DAGs.

Only successful pushes to `ci-pipeline` publish images. Create a Docker Hub repository named `towersense` under your username and add two repository secrets under **GitHub → Settings → Secrets and variables → Actions**.

- `DOCKERHUB_USERNAME` is your Docker Hub username.
- `DOCKERHUB_TOKEN` is a Docker Hub access token with read and write permissions.

Missing credentials produce a warning and skip publishing. After adding them, rerun the branch workflow or push another commit. The image gets the tags `ci` and `ci-<full-commit-sha>`. Merging into main does not publish `latest`.

To reproduce the image checks from the project root, run `docker build -t towersense:ci .` followed by `bash .github/test-image.sh`.

CI tests both `linux/amd64` and `linux/arm64` before publishing. Docker selects the matching variant from either shared tag. Each run also leaves two architecture-specific `build-*` tags in Docker Hub. Linux hosts and Docker Desktop on macOS and Windows can use these images with Linux containers enabled. Apple Silicon uses ARM64 directly.

To use the published image, complete the local configuration above and run the following from the matching checkout. Sign in with `docker login` first for private images. Compose mounts the local DAG over the bundled copy.

```bash
IMAGE=your-dockerhub-username/towersense:ci
docker pull "$IMAGE"
docker tag "$IMAGE" towersense:local
docker compose up -d --no-build
```
