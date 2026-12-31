"""Preview or tear down TowerSense from a local operator session."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import boto3
from botocore.exceptions import ClientError, WaiterError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
from infrastructure.terraform.cleanup import LAYERS, RESOURCES, list_files, remove_files

REGION = "eu-north-1"
KEY = "towersense/production.tfstate"
LAKE = "towersense-bucket-esodevops"
ROLE = "TowerSenseGitHubProduction"
POLICIES = {"deployment": "TowerSenseDeployment", "stacks": "TowerSenseStackResources"}
HOST = "aws_cloudformation_stack.host"
ALERTS = "module.pipeline.aws_cloudformation_stack.alerts"
PRODUCTION = {HOST} | {"module.pipeline." + address for address in RESOURCES}
PROVIDER = "aws_iam_openid_connect_provider.github[0]"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def validate_changes(changes, folder, account):
    """Accept only the expected addresses and physical identifiers."""
    iam = f"arn:aws:iam::{account}"
    expected = {
        PROVIDER: f"{iam}:oidc-provider/token.actions.githubusercontent.com",
        "aws_iam_role.github": f"{iam}:role/{ROLE}",
    }
    for key, name in POLICIES.items():
        expected[f"aws_iam_policy.{key}"] = f"{iam}:policy/{name}"
        expected[f"aws_iam_role_policy_attachment.{key}"] = f"{iam}:policy/{name}"
    result = {}
    for item in changes:
        if item.get("mode") == "data":
            continue
        address = item["address"]
        change = item["change"]
        before = change["before"]
        require(change["actions"] == ["delete"], f"Unexpected action on {address}")
        if folder == "bootstrap":
            require(address in expected, f"Unknown IAM resource {address}")
            if address.startswith("aws_iam_role_policy_attachment"):
                require(before["role"] == ROLE and before["policy_arn"] == expected[address],
                        "Unexpected role attachment")
            else:
                require(before["arn"] == expected[address], f"Wrong IAM identity: {address}")
        else:
            require(address in PRODUCTION, f"Unknown production resource {address}")
            if address in (HOST, ALERTS):
                name = "towersense-host" if address == HOST else "towersense-cli-alerts"
                prefix = f"arn:aws:cloudformation:{REGION}:{account}:stack/{name}/"
                require(before["id"].startswith(prefix), f"Unexpected stack: {before['id']}")
            else:
                require(before.get("bucket") == LAKE, f"Unexpected bucket on {address}")
                if item.get("type") == "aws_s3_object":
                    require(before["key"] in LAYERS, "Unexpected folder marker")
        result[address] = before
    return result


def provider_flags(folder, platform):
    """Reuse the pinned AWS provider while isolating each cleanup backend."""
    lock = (folder / ".terraform.lock.hcl").read_text()
    match = re.search(r'provider "registry[.]terraform[.]io/hashicorp/aws"\s*[{]\s*version\s*=\s*"([0-9.]+)"', lock)
    if not match:
        return []
    version = match.group(1)
    for project in (folder, ROOT / "terraform", ROOT / "production", ROOT / "bootstrap"):
        mirror = project / ".terraform/providers"
        package = mirror / "registry.terraform.io/hashicorp/aws" / version / platform
        if any(p.is_file() for p in package.glob(f"terraform-provider-aws_v{version}*")):
            print(f"Using local AWS provider {version} for {platform}", flush=True)
            return [f"-plugin-dir={mirror}"]
    return []


class Plan:
    def __init__(self, folder, temp, account, bucket=None):
        self.folder = ROOT / folder
        self.env = dict(os.environ, TF_DATA_DIR=str(temp / folder), TF_INPUT="false")
        self.path = str(temp / (folder + ".tfplan"))
        platform = json.loads(self.run("version", "-json"))["platform"]
        flags = provider_flags(self.folder, platform)
        if bucket:
            flags.append(f"-backend-config=bucket={bucket}")
        self.run("init", "-lockfile=readonly", *flags)
        self.run("plan", "-destroy", "-lock=false", "-out=" + self.path)
        details = json.loads(self.run("show", "-json", self.path))
        self.resources = validate_changes(details.get("resource_changes", []), folder, account)
        print(folder, "resources to delete:", *self.resources, sep="\n  ")

    def run(self, *args):
        return subprocess.check_output(["terraform", *args], cwd=self.folder, env=self.env, text=True)

    def apply(self):
        subprocess.run(["terraform", "apply", "-input=false", self.path],
                       cwd=self.folder, env=self.env, check=True)
        state = json.loads(self.run("state", "pull") or "{}")
        require(not any(r["mode"] == "managed" and r["instances"] for r in state.get("resources", [])),
                "Terraform still tracks resources. Retain the state and investigate.")


def versions(s3, owner):
    """Reject mixed-use storage and active locks before deleting any history."""
    keys = []
    for page in s3.get_paginator("list_object_versions").paginate(**owner):
        for obj in page.get("Versions", []) + page.get("DeleteMarkers", []):
            require(obj["Key"] in (KEY, KEY + ".tflock"), "Unrelated object in state bucket")
            keys.append({"Key": obj["Key"], "VersionId": obj["VersionId"]})
        for obj in page.get("Versions", []):
            require(not (obj["Key"].endswith(".tflock") and obj["IsLatest"]), "Terraform lock exists")
    return keys


def check_provider(iam, resources):
    if PROVIDER not in resources:
        return
    arn = resources[PROVIDER]["arn"]
    for page in iam.get_paginator("list_roles").paginate():
        for role in page["Roles"]:
            if role["RoleName"] != ROLE and arn in json.dumps(role["AssumeRolePolicyDocument"]):
                raise RuntimeError("Shared OIDC provider used by " + role["RoleName"])


def check_idle(ssm, instance):
    # A host without a deployed Airflow container has no scheduler to pause.
    command = """set -eu
containers=$(docker ps --format '{{.Names}}')
if echo "$containers" | grep -qx towersense-airflow-1; then
  docker exec -i towersense-airflow-1 python - <<'CHECK'
from airflow.models import DagModel, DagRun
from airflow.utils.session import create_session
with create_session() as session:
    dag = session.query(DagModel).filter_by(dag_id="towersense").one()
    active = session.query(DagRun).filter_by(dag_id="towersense").filter(
        DagRun.state.in_(["queued", "running"])).count()
    if not dag.is_paused or active:
        raise SystemExit("Pause towersense and wait for active batches.")
CHECK
fi"""
    result = ssm.send_command(InstanceIds=[instance], DocumentName="AWS-RunShellScript",
                              Parameters={"commands": [command]})
    command_id = result["Command"]["CommandId"]
    try:
        ssm.get_waiter("command_executed").wait(CommandId=command_id, InstanceId=instance)
    except WaiterError as error:
        detail = error.last_response.get("StandardErrorContent", "").strip()
        if "Pause towersense and wait for active batches." in detail:
            raise RuntimeError(
                "Cleanup stopped before deletion. Pause the production towersense DAG, "
                "wait for running and queued batches to finish, then retry."
            ) from None
        raise RuntimeError(f"Airflow safety check failed. Review SSM command {command_id}.") from error


def root_disk(ec2, host):
    instance = host["outputs"]["EC2InstanceId"]
    info = ec2.describe_instances(InstanceIds=[instance])["Reservations"][0]["Instances"][0]
    tags = {t["Key"]: t["Value"] for t in info.get("Tags", [])}
    require(tags.get("aws:cloudformation:stack-id") == host["id"], "Host stack mismatch")
    disk = next(m["Ebs"]["VolumeId"] for m in info["BlockDeviceMappings"]
                if m["DeviceName"] == info["RootDeviceName"])
    return instance, info["State"]["Name"], disk


def remove_disk(ec2, disk, token):
    ec2.get_waiter("volume_available").wait(VolumeIds=[disk], WaiterConfig={"Delay": 10, "MaxAttempts": 60})
    volume = ec2.describe_volumes(VolumeIds=[disk])["Volumes"][0]
    tags = {t["Key"]: t["Value"] for t in volume.get("Tags", [])}
    require(not volume["Attachments"] and tags.get("TowerSenseCleanup") == token,
            "Volume is attached or its ownership marker changed")
    ec2.delete_volume(VolumeId=disk)
    ec2.get_waiter("volume_deleted").wait(VolumeIds=[disk])


def check_stacks_gone():
    cf = boto3.client("cloudformation", region_name=REGION)
    for name in ("towersense-host", "towersense-cli-alerts"):
        try:
            cf.describe_stacks(StackName=name)
        except ClientError as error:
            detail = error.response["Error"]
            if detail["Code"] == "ValidationError" and "does not exist" in detail["Message"]:
                continue
            raise
        raise RuntimeError(f"{name} still exists. Recover its production state before proceeding.")


def cleanup(mode, account, confirmation, temp):
    require(account and boto3.client("sts").get_caller_identity()["Account"] == account,
            "AWS account mismatch. Check EXPECTED_ACCOUNT.")
    if mode != "preview":
        require(confirmation == f"DELETE {mode} {account}", "Incorrect confirmation")
    s3 = boto3.client("s3", region_name=REGION)
    ec2 = boto3.client("ec2", region_name=REGION)
    bucket = f"towersense-state-{account}-{REGION}"
    owner = {"Bucket": bucket, "ExpectedBucketOwner": account}
    print("TowerSense", mode, account, REGION, flush=True)
    try:
        s3.head_bucket(**owner)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
        owner = None

    production = None
    files = []
    disk = None
    if owner:
        history = versions(s3, owner)
        print(bucket, len(history), "state versions and delete markers")
        objects = s3.list_objects_v2(**owner, Prefix=KEY).get("Contents", [])
        if any(o["Key"] == KEY for o in objects):
            production = Plan("production", temp, account, bucket)
            if "module.pipeline.aws_s3_bucket.lake" in production.resources:
                files = list_files(s3, LAKE, account)
                print(LAKE, len(files), "data files")
            if HOST in production.resources:
                instance, status, disk = root_disk(ec2, production.resources[HOST])
                print("EC2", instance, status, "root disk", disk)
        else:
            require(not history, "Current production state missing. Recover the previous version first.")

    bootstrap = None
    if mode != "production":
        state = ROOT / "bootstrap/terraform.tfstate"
        if state.is_file():
            attrs = json.loads(state.read_text()).get("outputs", {})
            if "account_id" in attrs:
                require(attrs["account_id"]["value"] == account, "Wrong bootstrap state account")
            bootstrap = Plan("bootstrap", temp, account)
            if mode == "full":
                check_provider(boto3.client("iam"), bootstrap.resources)
        else:
            require(mode == "preview", "Restore the local bootstrap state before full cleanup.")
            print("Bootstrap state unavailable. Cannot preview IAM resources.")

    token = f"{account}-{REGION}-towersense-host"
    pending = ec2.describe_volumes(Filters=[{"Name": "tag:TowerSenseCleanup", "Values": [token]}])
    disks = {v["VolumeId"] for v in pending["Volumes"]}
    print("Previously marked disks:", sorted(disks))
    if mode == "preview":
        print("Preview only. No deletion requested.")
        return

    if disk:
        if status == "running":
            check_idle(boto3.client("ssm", region_name=REGION), instance)
        else:
            require(status == "stopped", "Wait for EC2 to stabilize")
        ec2.create_tags(Resources=[disk], Tags=[{"Key": "TowerSenseCleanup", "Value": token}])
        disks.add(disk)
    if production:
        remove_files(s3, LAKE, account, files)
        production.apply()
    for volume in disks:
        remove_disk(ec2, volume, token)
    check_stacks_gone()
    if bootstrap:
        if production:
            # Never erase a new deployment's state after a concurrent apply.
            current = json.loads(s3.get_object(**owner, Key=KEY)["Body"].read())
            require(not any(r["mode"] == "managed" and r["instances"] for r in current["resources"]),
                    "Production resources still tracked. Keeping state.")
        bootstrap.apply()
        if owner:
            remove_files(s3, bucket, account, versions(s3, owner))
            s3.delete_bucket(**owner)
    print("Cleanup completed:", mode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["preview", "production", "full"], default="preview")
    parser.add_argument("--confirm", default="")
    args = parser.parse_args()
    os.environ["AWS_DEFAULT_REGION"] = REGION
    os.environ["AWS_REGION"] = REGION
    with tempfile.TemporaryDirectory() as directory:
        cleanup(args.mode, os.environ.get("EXPECTED_ACCOUNT"), args.confirm, Path(directory))
