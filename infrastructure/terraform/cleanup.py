"""Preview by default. Run from the project root with python infrastructure/terraform/cleanup.py."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

import boto3

LAYERS = ("towersense/bronze/", "towersense/silver/", "towersense/gold/")
RESOURCES = {
    "aws_s3_bucket.lake",
    "aws_s3_bucket_public_access_block.private",
    "aws_s3_bucket_server_side_encryption_configuration.encryption",
    "aws_cloudformation_stack.alerts",
}
for layer in ("bronze", "silver", "gold"):
    RESOURCES.add(f'aws_s3_object.layer["{layer}"]')


def terraform(*args):
    return subprocess.check_output(["terraform", *args], text=True)


def check_state(state, account, region):
    allowed = {address.split("[")[0] for address in RESOURCES}
    bucket = None
    for resource in state["resources"]:
        if (resource.get("mode") == "data" and not resource.get("module")
                and resource["type"] == "aws_availability_zones" and resource["name"] == "alerts"):
            continue
        if resource.get("module") or resource["type"] + "." + resource["name"] not in allowed:
            raise ValueError("Unexpected Terraform resource. Review the state first.")
        for instance in resource["instances"]:
            values = instance["attributes"]
            arn = values.get("arn")
            if resource["type"] == "aws_cloudformation_stack":
                arn = values["id"]
                if not arn.startswith("arn:aws:cloudformation:") or not arn.split(":")[-1].startswith("stack/towersense-cli-alerts/"):
                    raise ValueError("Unexpected alert stack")
            if arn:
                parts = arn.split(":")
                if parts[4] and parts[4] != account:
                    raise ValueError("AWS account does not match the Terraform state")
                if parts[3] and parts[3] != region:
                    raise ValueError("AWS region does not match the Terraform state")
            if resource["type"] == "aws_s3_bucket":
                bucket = values["id"]
                if bucket != "towersense-bucket-esodevops":
                    raise ValueError("Unexpected bucket")
    return bucket


def list_files(s3, bucket, account):
    options = {"Bucket": bucket, "ExpectedBucketOwner": account}
    if s3.get_bucket_versioning(**options).get("Status"):
        raise ValueError("Versioned bucket detected. Review object versions manually.")
    files = []
    pages = s3.get_paginator("list_objects_v2").paginate(**options)
    for page in pages:
        for item in page.get("Contents", []):
            key = item["Key"]
            if not key.startswith(LAYERS):
                raise ValueError("Unexpected S3 object outside the three layers: " + key)
            if key not in LAYERS:  # Terraform removes the three folder markers.
                files.append({"Key": key})
    return files


def remove_files(s3, bucket, account, files):
    for start in range(0, len(files), 1000):
        result = s3.delete_objects(
            Bucket=bucket, ExpectedBucketOwner=account,
            Delete={"Objects": files[start:start + 1000], "Quiet": True},
        )
        if result.get("Errors"):
            raise RuntimeError(result["Errors"])


def cleanup(destroy):
    os.chdir(Path(__file__).resolve().parent)
    if not Path("terraform.tfstate").is_file():
        raise FileNotFoundError("Missing terraform.tfstate. Restore the project state first.")
    print(terraform("init", "-input=false", "-no-color"))
    state = json.loads(terraform("state", "pull"))
    if not state["resources"]:
        print("No managed resources remain in this state.")
        return

    account = boto3.client("sts").get_caller_identity()["Account"]
    region = os.getenv("TF_VAR_region", "eu-north-1")
    bucket = check_state(state, account, region)
    print("AWS account", account, "region", region, "bucket", bucket, flush=True)

    with tempfile.TemporaryDirectory() as folder:
        plan = str(Path(folder) / "cleanup.tfplan")
        print(terraform("plan", "-destroy", "-input=false", "-no-color", "-out=" + plan))
        details = json.loads(terraform("show", "-json", plan))
        if details["variables"]["region"]["value"] != region:
            raise ValueError("Terraform plan region differs from the checked region")
        changes = details.get("resource_changes", [])
        for change in changes:
            if change["address"] not in RESOURCES or change["change"]["actions"] != ["delete"]:
                raise ValueError("Unexpected plan entry: " + change["address"])

        if any(change["address"] == "aws_s3_bucket.lake" for change in changes):
            s3 = boto3.client("s3", region_name=region)
            files = list_files(s3, bucket, account)
            print(len(files), "S3 data files to remove", flush=True)
            if destroy:
                remove_files(s3, bucket, account, files)

        if not destroy:
            print("Preview only. Nothing was deleted.")
            return

        subprocess.run(["terraform", "apply", "-input=false", "-no-color", plan], check=True)
        if terraform("state", "list").strip():
            raise RuntimeError("Cleanup incomplete. Resources remain in Terraform state.")
        print("Terraform completed cleanup. No managed resources remain in state.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destroy", action="store_true", help="Permanently delete TowerSense data and infrastructure")
    cleanup(parser.parse_args().destroy)
