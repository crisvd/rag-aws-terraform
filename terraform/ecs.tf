resource "aws_cloudwatch_log_group" "app" {
  for_each          = local.workloads
  name              = "/ecs/${var.name_prefix}-${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_ecs_cluster" "main" {
  name = "${var.name_prefix}-cluster"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

locals {
  # Built from variables (not from the repository resource) so the plan shows the whole container definition and the policy
  # tests can read it. It is the same address aws_ecr_repository.api.repository_url will have.
  image = "${var.account_id}.dkr.ecr.${var.region}.amazonaws.com/${var.name_prefix}-api:${var.image_tag}"

  # Non-secret settings of the RAG service (names are the ones in rag-hibrido-pgvector/ragh/config.py).
  common_env = [
    { name = "RAGH_EMBEDDER", value = "fastembed" },
    { name = "RAGH_MODE", value = "hybrid" },
    { name = "RAGH_RERANK", value = "none" },
    { name = "HF_HUB_OFFLINE", value = "1" }, # the tasks have no internet: the model must be inside the image
  ]
}

resource "aws_ecs_task_definition" "api" {
  family                   = "${var.name_prefix}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.execution["api"].arn
  task_role_arn            = aws_iam_role.task["api"].arn
  depends_on               = [aws_secretsmanager_secret.app]

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([{
    name                   = "api"
    image                  = local.image
    essential              = true
    command                = var.api_command
    readonlyRootFilesystem = true
    portMappings           = [{ containerPort = 8000, protocol = "tcp" }]
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp", readOnly = false }]
    environment            = local.common_env
    secrets = [
      { name = "RAGH_DSN_APP", valueFrom = "${var.name_prefix}/app-dsn" },
      { name = "RAGH_API_KEYS", valueFrom = "${var.name_prefix}/api-keys" },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app["api"].name
        awslogs-region        = var.region
        awslogs-stream-prefix = "api"
      }
    }
  }])
}

# Run by hand when the corpus changes (aws ecs run-task, docs/RUNBOOK.md). Its own role, its own secret.
resource "aws_ecs_task_definition" "ingest" {
  family                   = "${var.name_prefix}-ingest"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.execution["ingest"].arn
  task_role_arn            = aws_iam_role.task["ingest"].arn
  depends_on               = [aws_secretsmanager_secret.app]

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([{
    name                   = "ingest"
    image                  = local.image
    essential              = true
    command                = ["python", "-m", "ragh", "ingest"]
    readonlyRootFilesystem = true
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp", readOnly = false }]
    environment            = local.common_env
    secrets                = [{ name = "RAGH_DSN_INGEST", valueFrom = "${var.name_prefix}/ingest-dsn" }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app["ingest"].name
        awslogs-region        = var.region
        awslogs-stream-prefix = "ingest"
      }
    }
  }])
}

resource "aws_ecs_service" "api" {
  name            = "${var.name_prefix}-api"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = var.api_desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "api"
    container_port   = 8000
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  depends_on = [aws_lb_listener.https]
}
