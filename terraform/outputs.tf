output "api_internal_dns" {
  description = "Internal load balancer DNS name (reachable only from allowed_client_cidrs)"
  value       = aws_lb.api.dns_name
}

output "ecr_repository_url" {
  value = aws_ecr_repository.api.repository_url
}

output "db_endpoint" {
  value = aws_db_instance.main.address
}

output "db_master_secret_arn" {
  description = "RDS-managed master credentials (used once, to create the application roles)"
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "app_secret_arns" {
  description = "Secrets to fill in by hand (docs/RUNBOOK.md)"
  value       = { for k, s in aws_secretsmanager_secret.app : k => s.arn }
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "app_security_group_id" {
  value = aws_security_group.app.id
}

output "ingest_task_definition" {
  value = aws_ecs_task_definition.ingest.family
}
