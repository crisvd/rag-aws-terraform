# Containers only. The VALUES (DSNs with the passwords of the ragh_app / ragh_ingest roles, the API keys JSON) are put
# there by hand, once, after the roles exist (docs/RUNBOOK.md). That keeps every credential out of the Terraform state.
locals {
  app_secrets = {
    "app-dsn"    = "RAGH_DSN_APP connection string (role ragh_app)"
    "ingest-dsn" = "RAGH_DSN_INGEST connection string (role ragh_ingest)"
    "api-keys"   = "RAGH_API_KEYS JSON (API key -> user, role, department)"
  }
}

resource "aws_secretsmanager_secret" "app" {
  for_each                = local.app_secrets
  name                    = "${var.name_prefix}/${each.key}"
  description             = each.value
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}
