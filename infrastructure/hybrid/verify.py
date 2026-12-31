"""Check the account and subnet before provisioning, then wait for the host."""
import os
import subprocess
import sys
import time
from pathlib import Path

import boto3

account = boto3.client("sts").get_caller_identity()["Account"]
if account != os.environ["EXPECTED_ACCOUNT"]:
    raise SystemExit("AWS account does not match EXPECTED_ACCOUNT.")

subnet_id = (Path(__file__).resolve().parents[1] / "production/host-subnet.txt").read_text().strip()
ec2 = boto3.client("ec2")
subnet = ec2.describe_subnets(SubnetIds=[subnet_id])["Subnets"][0]
if not subnet["MapPublicIpOnLaunch"] or subnet["State"] != "available":
    raise SystemExit("The host needs an available subnet with public IPv4 assignment enabled.")

# An explicit association overrides the VPC main route table.
tables = ec2.describe_route_tables(Filters=[{"Name": "vpc-id", "Values": [subnet["VpcId"]]}])["RouteTables"]
selected = next((t for t in tables if any(a.get("SubnetId") == subnet_id for a in t["Associations"])), None)
if selected is None:
    selected = next(t for t in tables if any(a.get("Main") for a in t["Associations"]))
if not any(route.get("DestinationCidrBlock") == "0.0.0.0/0"
           and route.get("GatewayId", "").startswith("igw-") and route["State"] == "active"
           for route in selected["Routes"]):
    raise SystemExit("No active default route to an internet gateway for the host subnet.")
print("AWS account", account, "subnet", subnet_id)

if "--host" in sys.argv:
    instance = subprocess.check_output(["terraform", "output", "-raw", "instance_id"], text=True).strip()
    ec2.get_waiter("instance_running").wait(InstanceIds=[instance])
    ssm = boto3.client("ssm")
    for attempt in range(60):
        result = ssm.describe_instance_information(
            Filters=[{"Key": "InstanceIds", "Values": [instance]}]
        )
        if any(host["PingStatus"] == "Online" for host in result["InstanceInformationList"]):
            print("Ready for GitHub Actions:", instance)
            break
        time.sleep(10)
    else:
        raise SystemExit("EC2 did not register with SSM. Check outbound access and the instance profile.")
    # Prevent a previous @once success being reused with a different subnet.
    Path("/opt/airflow/verified-target").write_text(f"{account}/{subnet_id}")
