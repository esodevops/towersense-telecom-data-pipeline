output "aws_deploy_role_arn" {
  description = "GitHub production environment variable AWS_DEPLOY_ROLE_ARN"
  value       = aws_iam_role.github.arn
}

output "account_id" {
  value = local.account
}
