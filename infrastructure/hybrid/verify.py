"""Check the account and subnet before provisioning, then wait for the host."""
import os
import subprocess
import sys
import time

import boto3

account = boto3.client("sts").get_caller_identity()["Account"]
if account != os.environ["EXPECTED_ACCOUNT"]:
    raise SystemExit("AWS account does not match EXPECTED_ACCOUNT.")

subnet_id = os.environ["TF_VAR_private_subnet_id"]
ec2 = boto3.client("ec2")
subnet = ec2.describe_subnets(SubnetIds=[subnet_id])["Subnets"][0]
if subnet["MapPublicIpOnLaunch"] or subnet["State"] != "available":
    raise SystemExit("Choose an available subnet with public IP assignment disabled.")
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
    from pathlib import Path
    Path("/opt/airflow/verified-target").write_text(f"{account}/{subnet_id}")
