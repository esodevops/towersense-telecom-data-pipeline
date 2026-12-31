terraform {
  required_version = ">= 1.10"
  backend "s3" {
    key          = "towersense/production.tfstate"
    region       = "eu-north-1"
    encrypt      = true
    use_lockfile = true
  }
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

# Pin the existing subnet so new subnets cannot silently move the host.
data "aws_subnet" "host" {
  id = trimspace(file("${path.module}/host-subnet.txt"))
}

module "pipeline" {
  source = "../terraform"
}

resource "aws_cloudformation_stack" "host" {
  name          = "towersense-host"
  template_body = file("${path.module}/../deploy/host.yaml")
  capabilities  = ["CAPABILITY_IAM"]
  parameters = {
    VpcId         = data.aws_subnet.host.vpc_id
    HostSubnet    = data.aws_subnet.host.id
    BucketName    = module.pipeline.bucket_name
    AlertFunction = module.pipeline.alert_function
  }
  lifecycle {
    precondition {
      condition     = data.aws_subnet.host.map_public_ip_on_launch
      error_message = "The host subnet must have automatic public IPv4 assignment enabled."
    }
  }
}

output "instance_id" {
  value = aws_cloudformation_stack.host.outputs["EC2InstanceId"]
}
output "bucket_name" {
  value = module.pipeline.bucket_name
}
output "alert_function" {
  value = module.pipeline.alert_function
}
