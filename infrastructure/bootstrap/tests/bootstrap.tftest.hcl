mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_iam_openid_connect_provider" {
    defaults = {
      arn            = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
      client_id_list = ["sts.amazonaws.com"]
    }
  }
}

run "new_provider" {
  command = plan
  assert {
    condition     = length(aws_iam_openid_connect_provider.github) == 1
    error_message = "Expected one new provider."
  }
  assert {
    condition     = length(aws_iam_policy.stacks.policy) <= 6144 && length(aws_iam_policy.deployment.policy) <= 6144
    error_message = "Managed policy exceeds the IAM size limit."
  }
}

run "existing_provider" {
  command = plan
  variables {
    reuse_github_provider = true
  }
  assert {
    condition     = length(aws_iam_openid_connect_provider.github) == 0
    error_message = "Do not recreate the shared provider."
  }
  assert {
    condition = jsondecode(aws_iam_role.github.assume_role_policy).Statement[0].Condition.StringEquals == ({
      "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
      "token.actions.githubusercontent.com:sub" = "repo:esodevops@258183895/towersense-telecom-data-pipeline@1515691391:environment:production"
    })
    error_message = "Trust must match the production environment."
  }
}
