# Configuration

Variables of the root module (`terraform/variables.tf`). Required ones have no default.

| Variable | Default | What it does / what is safe to change |
|---|---|---|
| `account_id` | **required** | 12 digits, validated. Used in ARNs, the key policy and the budget |
| `allowed_client_cidrs` | **required** | Private networks allowed to reach the load balancer on 443. `0.0.0.0/0` and an empty list are refused by a validation, and rule P01 fails if one appears in a plan |
| `certificate_arn` | **required** | ACM certificate for the HTTPS listener |
| `image_tag` | **required** | Tag in the ECR repository this stack creates; tags are immutable, so every release is a new tag. Image must be `linux/arm64` |
| `notification_emails` | **required** | Receive budget alerts and alarm notifications; alarm subscriptions must be confirmed from the e-mail |
| `region` | `us-east-1` | Cheapest region. `sa-east-1` is closer to Chile and costs more (not priced here). The endpoint service names follow it |
| `availability_zones` | `["us-east-1a","us-east-1b"]` | Exactly two. Change together with `region` |
| `environment` | `dev` | `dev`, `staging` or `prod`; becomes a tag |
| `cost_center` | `portfolio` | Required tag |
| `name_prefix` | `rag` | Prefix of every name; it is also the first part of the secret names (`rag/app-dsn`...) that the container definitions reference |
| `vpc_cidr` | `10.20.0.0/16` | Subnets are carved with `cidrsubnet(..., 8, n)` |
| `api_command` | `["python","-m","ragh","serve"]` | Command of the API container. With the image of `rag-hibrido-pgvector` (commit `74cf4aa`) the default binds `0.0.0.0` because the image sets `RAGH_HOST=0.0.0.0` (ECS `command` does not clear the image's `ENV`); with any other image set a command that listens on 0.0.0.0. Not re-validated against the image |
| `api_cpu`, `api_memory` | `512`, `1024` | Fargate sizes (must be a valid Fargate pair). Cost scales linearly; the embedding model needs memory |
| `api_desired_count` | `1` | 2 or more for availability (the load balancer already spans two AZs) |
| `db_instance_class` | `db.t4g.micro` | The cost estimator has prices for `micro` and `small`; any other class raises an error until a price is added |
| `db_allocated_storage_gb` | `20` | gp3 |
| `db_multi_az` | `false` | `true` for production: doubles instance and storage cost, removes CKV_AWS_157 |
| `log_retention_days` | `30` | Log groups and ALB log bucket; rule P09 requires 1 to 400. Not applied to the groups RDS and Container Insights create themselves |
| `monthly_budget_usd` | `150` | Must stay above the estimate of the defaults (a test checks it) |
| `offline_plan` | `false` | `true` only for plan/validate with fake credentials. Never with `apply` |

**Values hard-coded on purpose (changing them changes the security posture; the policy rules will say so):** `publicly_accessible = false`, `storage_encrypted`, `deletion_protection`, TLS-only listener with `ELBSecurityPolicy-TLS13-1-2-2021-06`, immutable image tags, `readonlyRootFilesystem`, the budget notifications (50/80/100 actual, 100 forecast), the five alarms.

## What the application reads (names from `rag-hibrido-pgvector/ragh/config.py`)

| Variable | Where it comes from |
|---|---|
| `RAGH_DSN_APP`, `RAGH_API_KEYS` | Secrets Manager (`rag/app-dsn`, `rag/api-keys`), API task |
| `RAGH_DSN_INGEST` | Secrets Manager (`rag/ingest-dsn`), ingestion task |
| `RAGH_EMBEDDER=fastembed`, `RAGH_MODE=hybrid`, `RAGH_RERANK=none` | plain environment (`local.common_env` in `ecs.tf`) |
| `HF_HUB_OFFLINE=1` | plain environment; tasks have no internet |

## Offline checks

`terraform/offline.tfvars` holds fake values (`account_id = 123456789012`, ...). `scripts/refresh_fixture.py` runs `init`, `plan` and `show -json` with fake access keys and writes `tests/fixtures/plan.json`; `--check` fails if the committed fixture no longer matches the code. **Never apply with these values.**
