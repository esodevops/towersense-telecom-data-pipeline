# EC2 lists available zones even when the default VPC has only one subnet.
data "aws_availability_zones" "alerts" {
  state = "available"

  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

resource "aws_cloudformation_stack" "alerts" {
  name          = "towersense-cli-alerts"
  template_body = file("${path.module}/../aws/alerts.yaml")
  capabilities  = ["CAPABILITY_IAM"]
  parameters = {
    ZoneA = data.aws_availability_zones.alerts.names[0]
    ZoneB = data.aws_availability_zones.alerts.names[1]
  }
}

# The template uses the stack name as the Lambda function name.
output "alert_function" {
  value = aws_cloudformation_stack.alerts.name
}

output "alert_table" {
  value = aws_cloudformation_stack.alerts.outputs["AlertTable"]
}
