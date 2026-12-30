# Run locally with an existing AWS identity. GitHub never manages its own trust.
terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
}

provider "aws" {
  region = "eu-north-1"
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account = data.aws_caller_identity.current.account_id
  arn     = "arn:${data.aws_partition.current.partition}"
  region  = "eu-north-1"
  state   = "${local.arn}:s3:::towersense-state-${local.account}-${local.region}"
  lake    = "${local.arn}:s3:::towersense-bucket-esodevops"
  iam     = "${local.arn}:iam::${local.account}"
}
