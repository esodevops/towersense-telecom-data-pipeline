variable "reuse_github_provider" {
  description = "Use an existing account-wide GitHub OIDC provider instead of creating one."
  type        = bool
  default     = false
}

locals {
  issuer  = "token.actions.githubusercontent.com"
  subject = "repo:esodevops@258183895/towersense-telecom-data-pipeline@1515691391:environment:production"
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.reuse_github_provider ? 0 : 1
  url            = "https://${local.issuer}"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "existing" {
  count = var.reuse_github_provider ? 1 : 0
  url   = "https://${local.issuer}"
}

resource "aws_iam_role" "github" {
  name = "TowerSenseGitHubProduction"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "sts:AssumeRoleWithWebIdentity"
      Principal = {
        Federated = var.reuse_github_provider ? data.aws_iam_openid_connect_provider.existing[0].arn : aws_iam_openid_connect_provider.github[0].arn
      }
      Condition = {
        StringEquals = {
          "${local.issuer}:aud" = "sts.amazonaws.com"
          "${local.issuer}:sub" = local.subject
        }
      }
    }]
  })
  lifecycle {
    precondition {
      condition     = var.reuse_github_provider ? contains(data.aws_iam_openid_connect_provider.existing[0].client_id_list, "sts.amazonaws.com") : true
      error_message = "The existing provider must include sts.amazonaws.com as an audience."
    }
  }
}
