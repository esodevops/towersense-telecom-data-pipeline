# Bootstrap GitHub access to AWS

Run these steps once per account from the repository root, using an existing AWS identity with permission to manage IAM roles, policies and OIDC providers. Use a dedicated account. The production job can provision infrastructure, create IAM policies through CloudFormation and run shell commands on TowerSense hosts. Review changes to the workflow and both stack templates before merging or pushing.

## 1. Restrict GitHub access

Under **Settings → Environments**, create `production`. Allow deployments only from the protected `cicd-pipeline` branch. The role trusts workflows in the `production` environment of `esodevops/towersense-telecom-data-pipeline`. A fork or renamed repository requires updating the exact subject in `oidc.tf` and its test.

## 2. Verify the AWS account

```bash
export AWS_PROFILE=sulaimon
export AWS_DEFAULT_REGION=eu-north-1
aws sts get-caller-identity
aws iam list-open-id-connect-providers --query 'OpenIDConnectProviderList[].Arn'
```

Stop if the account is incorrect or either command fails. Refresh expired credentials before proceeding.

## 3. Initialize the separate Terraform configuration

```bash
cd infrastructure/bootstrap
terraform init
terraform validate
terraform test
```

If the account **already has** a provider ending in `oidc-provider/token.actions.githubusercontent.com` managed outside this Terraform state, put this line in `terraform.tfvars` in the bootstrap directory.

```hcl
reuse_github_provider = true
```

For a new provider leave the default unchanged. Keep this choice consistent on subsequent runs. Never switch an owned provider to reuse mode without first arranging a state migration. Shared providers must include the audience `sts.amazonaws.com`.

## 4. Review and apply

```bash
terraform plan -out=bootstrap.tfplan
terraform show bootstrap.tfplan
terraform apply bootstrap.tfplan
terraform output -raw aws_deploy_role_arn
```

Expect a role, two managed policies, two attachments and optionally one OIDC provider. This step does not launch EC2. Save the local bootstrap state securely outside Git. Keep it separate from production state. GitHub runs mock tests here and never applies this directory.

## 5. Connect GitHub

Copy the ARN into the `production` environment variable `AWS_DEPLOY_ROLE_ARN`. Set `PRIVATE_SUBNET_ID` to an existing private subnet with outbound access. Alternatively, with the GitHub CLI signed in and the environment already restricted, run these commands from this directory after replacing the subnet placeholder.

```bash
gh variable set AWS_DEPLOY_ROLE_ARN --env production --body "$(terraform output -raw aws_deploy_role_arn)"
gh variable set PRIVATE_SUBNET_ID --env production --body subnet-REPLACE
gh variable list --env production
cd ../..
```

Keep the Docker Hub credentials in repository secrets. No AWS access keys belong in GitHub. Follow the [production deployment guide](../../README.md#cicd-on-ec2) for the next push.

## Maintenance

The permissions in `iam.tf` and `stacks.tf` assume the current bucket name, stack names, region and EC2 tag. Update the policies if those change. The stack permissions rely on CloudFormation forwarding the caller credentials. A separate CloudFormation service role requires a different permission model.

Keep bootstrap access until production cleanup is complete. Before removing a Terraform-owned OIDC provider, check for other repositories using it. A provider selected with `reuse_github_provider = true` stays outside this state.
