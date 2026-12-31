# GitHub can manage the two project stacks, state, lake and deployment commands.
resource "aws_iam_policy" "deployment" {
  name = "TowerSenseDeployment"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:CreateBucket", "s3:PutBucketPublicAccessBlock", "s3:PutBucketVersioning"]
        Resource = local.state
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["${local.state}/towersense/production.tfstate", "${local.state}/towersense/production.tfstate.tflock"]
      },
      {
        Effect   = "Allow"
        Action   = "s3:DeleteObject"
        Resource = "${local.state}/towersense/production.tfstate.tflock"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:CreateBucket", "s3:ListBucket*", "s3:GetBucket*", "s3:GetEncryptionConfiguration", "s3:GetLifecycleConfiguration", "s3:GetReplicationConfiguration", "s3:GetAccelerateConfiguration", "s3:GetObject*", "s3:PutBucketTagging", "s3:PutBucketPublicAccessBlock", "s3:PutEncryptionConfiguration", "s3:PutObject", "s3:PutObjectTagging"]
        Resource = [local.lake, "${local.lake}/towersense/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["cloudformation:CreateStack", "cloudformation:UpdateStack", "cloudformation:DescribeStacks", "cloudformation:DescribeStackEvents", "cloudformation:DescribeStackResources", "cloudformation:ListStackResources", "cloudformation:GetTemplate", "cloudformation:SetStackPolicy", "cloudformation:TagResource", "cloudformation:UntagResource"]
        Resource = [for name in ["towersense-host", "towersense-cli-alerts"] : "${local.arn}:cloudformation:${local.region}:${local.account}:stack/${name}/*"]
      },
      {
        Effect    = "Allow"
        Action    = ["ec2:Describe*", "ssm:DescribeInstanceInformation", "ssm:GetCommandInvocation", "cloudformation:ValidateTemplate"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:RequestedRegion" = local.region } }
      },
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameters", "ssm:GetParameter"]
        Resource = "${local.arn}:ssm:${local.region}::parameter/aws/service/canonical/ubuntu/*"
      },
      {
        Effect   = "Allow"
        Action   = "ssm:SendCommand"
        Resource = "${local.arn}:ssm:${local.region}::document/AWS-RunShellScript"
      },
      {
        Effect    = "Allow"
        Action    = "ssm:SendCommand"
        Resource  = "${local.arn}:ec2:${local.region}:${local.account}:instance/*"
        Condition = { StringEquals = { "ssm:resourceTag/Project" = "TowerSense" } }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "deployment" {
  role       = aws_iam_role.github.name
  policy_arn = aws_iam_policy.deployment.arn
}
