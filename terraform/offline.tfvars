# Fake values: only for `terraform plan` without an AWS account (CI and policy tests). Never apply with this file.
offline_plan         = true
account_id           = "123456789012"
allowed_client_cidrs = ["10.0.0.0/8"]
certificate_arn      = "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"
image_tag            = "v1"
notification_emails  = ["alerts@example.com"]
