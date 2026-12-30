"""Initialize the same versioned S3 backend as GitHub Actions, using boto3."""
import os
import subprocess

import boto3
from botocore.exceptions import ClientError

account = os.environ["EXPECTED_ACCOUNT"]
bucket = f"towersense-state-{account}-eu-north-1"
s3 = boto3.client("s3")
owner = {"Bucket": bucket, "ExpectedBucketOwner": account}
try:
    s3.head_bucket(**owner)
except ClientError as error:
    if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
        raise
    s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": "eu-north-1"})

s3.put_public_access_block(**owner, PublicAccessBlockConfiguration={
    "BlockPublicAcls": True, "IgnorePublicAcls": True,
    "BlockPublicPolicy": True, "RestrictPublicBuckets": True,
})
s3.put_bucket_versioning(**owner, VersioningConfiguration={"Status": "Enabled"})
subprocess.run([
    "terraform", "init", "-lockfile=readonly", "-reconfigure",
    f"-backend-config=bucket={bucket}", f"-backend-config=expected_bucket_owner={account}",
], check=True)
