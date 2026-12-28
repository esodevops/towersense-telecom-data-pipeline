terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.100"
    }
  }
}

variable "region" {
  default = "eu-north-1"
}

provider "aws" {
  region = var.region
}

resource "aws_s3_bucket" "lake" {
  bucket        = "towersense-bucket-esodevops"
  force_destroy = false

  tags = {
    Project = "TowerSense"
  }
}

resource "aws_s3_bucket_public_access_block" "private" {
  bucket = aws_s3_bucket.lake.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "encryption" {
  bucket = aws_s3_bucket.lake.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Empty objects make the three folders visible before the first batch.
resource "aws_s3_object" "layer" {
  for_each = toset(["bronze", "silver", "gold"])

  bucket  = aws_s3_bucket.lake.id
  key     = "towersense/${each.key}/"
  content = ""
}

output "bucket_name" {
  value = aws_s3_bucket.lake.id
}
