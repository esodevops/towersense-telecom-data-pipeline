# Both Terraform stacks use CloudFormation's caller credentials.
# Restrict delegated operations to requests forwarded by CloudFormation.
locals {
  via_stack = {
    "ForAnyValue:StringEquals" = { "aws:CalledVia" = "cloudformation.amazonaws.com" }
  }
  regional_stack = merge(local.via_stack, {
    StringEquals = { "aws:RequestedRegion" = local.region }
  })
}

resource "aws_iam_policy" "stacks" {
  name = "TowerSenseStackResources"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Condition = local.via_stack
        Action = [
          "iam:CreateRole", "iam:GetRole", "iam:DeleteRole", "iam:UpdateAssumeRolePolicy", "iam:TagRole", "iam:UntagRole",
          "iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole",
          "iam:CreateInstanceProfile", "iam:GetInstanceProfile", "iam:DeleteInstanceProfile", "iam:TagInstanceProfile", "iam:UntagInstanceProfile",
          "iam:AddRoleToInstanceProfile", "iam:RemoveRoleFromInstanceProfile",
          "iam:CreatePolicy", "iam:GetPolicy*", "iam:DeletePolicy*", "iam:CreatePolicyVersion", "iam:ListPolicyVersions",
          "iam:ListEntitiesForPolicy", "iam:SetDefaultPolicyVersion", "iam:TagPolicy", "iam:UntagPolicy"
        ]
        Resource = [for kind in ["role", "policy", "instance-profile"] : "${local.iam}:${kind}/towersense-*"]
      },
      {
        Effect   = "Allow"
        Action   = ["iam:AttachRolePolicy", "iam:DetachRolePolicy"]
        Resource = "${local.iam}:role/towersense-*"
        Condition = merge(local.via_stack, {
          ArnLike = { "iam:PolicyARN" = ["${local.iam}:policy/towersense-*", "${local.arn}:iam::aws:policy/AmazonSSMManagedInstanceCore"] }
        })
      },
      {
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = "${local.iam}:role/towersense-*"
        Condition = { StringEquals = { "iam:PassedToService" = ["ec2.amazonaws.com", "lambda.amazonaws.com"] } }
      },
      {
        Effect    = "Allow"
        Condition = local.regional_stack
        Action = [
          "ec2:RunInstances", "ec2:TerminateInstances", "ec2:ModifyInstanceAttribute", "ec2:ModifyInstanceMetadataOptions",
          "ec2:CreateTags", "ec2:DeleteTags", "ec2:CreateVpc", "ec2:DeleteVpc", "ec2:ModifyVpcAttribute",
          "ec2:CreateSubnet", "ec2:DeleteSubnet", "ec2:ModifySubnetAttribute", "ec2:CreateSecurityGroup", "ec2:DeleteSecurityGroup",
          "ec2:AuthorizeSecurityGroupEgress", "ec2:RevokeSecurityGroupEgress", "ec2:CreateRouteTable", "ec2:DeleteRouteTable",
          "ec2:AssociateRouteTable", "ec2:DisassociateRouteTable", "ec2:ReplaceRouteTableAssociation",
          "ec2:CreateVpcEndpoint", "ec2:DeleteVpcEndpoints", "ec2:ModifyVpcEndpoint",
          "kms:CreateKey", "kms:DescribeKey", "kms:GetKey*", "kms:PutKeyPolicy", "kms:EnableKeyRotation", "kms:ListResourceTags",
          "kms:TagResource", "kms:UntagResource", "kms:ScheduleKeyDeletion",
          "cloudwatch:DescribeAlarms", "sns:ListTopics"
        ]
        Resource = "*"
      },
      {
        Effect    = "Allow"
        Condition = local.regional_stack
        Action = [
          "lambda:CreateFunction", "lambda:GetFunction*", "lambda:UpdateFunction*", "lambda:DeleteFunction", "lambda:ListTags", "lambda:TagResource", "lambda:UntagResource",
          "logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:AssociateKmsKey", "logs:ListTags*", "logs:Tag*", "logs:Untag*",
          "sns:CreateTopic", "sns:DeleteTopic", "sns:GetTopicAttributes", "sns:SetTopicAttributes", "sns:ListTagsForResource", "sns:TagResource", "sns:UntagResource",
          "cloudwatch:PutMetricAlarm", "cloudwatch:DeleteAlarms", "cloudwatch:ListTagsForResource", "cloudwatch:TagResource", "cloudwatch:UntagResource",
          "dynamodb:CreateTable", "dynamodb:Describe*", "dynamodb:UpdateTable", "dynamodb:DeleteTable", "dynamodb:UpdateContinuousBackups", "dynamodb:ListTagsOfResource", "dynamodb:TagResource", "dynamodb:UntagResource"
        ]
        Resource = [
          "${local.arn}:lambda:${local.region}:${local.account}:function:towersense-cli-alerts",
          "${local.arn}:logs:${local.region}:${local.account}:log-group:/aws/lambda/towersense-cli-alerts*",
          "${local.arn}:sns:${local.region}:${local.account}:towersense-cli-alerts*",
          "${local.arn}:cloudwatch:${local.region}:${local.account}:alarm:towersense-cli-alerts*",
          "${local.arn}:dynamodb:${local.region}:${local.account}:table/towersense-cli-alerts*"
        ]
      },
      {
        Effect    = "Allow"
        Condition = local.regional_stack
        Action    = "logs:DescribeLogGroups"
        Resource  = "*"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "stacks" {
  role       = aws_iam_role.github.name
  policy_arn = aws_iam_policy.stacks.arn
}
