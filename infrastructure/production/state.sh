#!/usr/bin/env bash
# Terraform needs durable storage before it can manage the application.
set -euo pipefail
account=$(aws sts get-caller-identity --query Account --output text)
bucket="towersense-state-$account-eu-north-1"

if ! aws s3api head-bucket --bucket "$bucket" --expected-bucket-owner "$account"; then
  aws s3api create-bucket --bucket "$bucket" \
    --create-bucket-configuration LocationConstraint=eu-north-1
fi

aws s3api put-public-access-block --bucket "$bucket" --expected-bucket-owner "$account" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$bucket" --expected-bucket-owner "$account" \
  --versioning-configuration Status=Enabled

terraform init -input=false -backend-config="bucket=$bucket" -backend-config="expected_bucket_owner=$account"
