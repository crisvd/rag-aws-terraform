# Two workloads, each with its own execution role (pulls the image, reads ITS secrets, writes ITS logs) and its own
# task role (what the application code may call in AWS: nothing, the RAG only talks to PostgreSQL).
locals {
  workloads = {
    api = {
      secret_arns = [aws_secretsmanager_secret.app["app-dsn"].arn, aws_secretsmanager_secret.app["api-keys"].arn]
    }
    ingest = {
      secret_arns = [aws_secretsmanager_secret.app["ingest-dsn"].arn]
    }
  }
}

data "aws_iam_policy_document" "ecs_tasks_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    # Confused-deputy guard: only ECS tasks of this account.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

data "aws_iam_policy_document" "execution" {
  for_each = local.workloads

  statement {
    sid       = "EcrToken"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this action does not support resource-level permissions
  }
  statement {
    sid       = "PullThisRepositoryOnly"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [aws_ecr_repository.api.arn]
  }
  statement {
    sid       = "WriteItsLogsOnly"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app[each.key].arn}:*"]
  }
  statement {
    sid       = "ReadItsSecretsOnly"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = each.value.secret_arns
  }
  statement {
    sid       = "DecryptWithTheProjectKeyOnly"
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.main.arn]
  }
}

resource "aws_iam_role" "execution" {
  for_each           = local.workloads
  name               = "${var.name_prefix}-${each.key}-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

resource "aws_iam_role_policy" "execution" {
  for_each = local.workloads
  name     = "execution"
  role     = aws_iam_role.execution[each.key].id
  policy   = data.aws_iam_policy_document.execution[each.key].json
}

resource "aws_iam_role" "task" {
  for_each           = local.workloads
  name               = "${var.name_prefix}-${each.key}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}
