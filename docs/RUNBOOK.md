# Runbook

**Status: written, never executed.** The stack was not applied to a real account; these steps are what I would do and are untested. Treat the first run as a trial in a throwaway account.

## 0. Before anything

1. A remote encrypted state backend with locking (not included here).
2. A private path from your clients to the VPC (VPN or peering) and an ACM certificate for the name they will use.
3. Fill `account_id`, `allowed_client_cidrs`, `certificate_arn`, `image_tag`, `notification_emails` (a `*.tfvars` file that is **not** committed). Never use `offline.tfvars`.
4. Build the image from `rag-hibrido-pgvector` (its Dockerfile, commit `74cf4aa`) for `linux/arm64` (for example `docker buildx build --platform linux/arm64`). It listens on `0.0.0.0:8000` already, but it does **not** bake in the embedding model: add the model to the image or change the stack first (DECISIONS 15, README "What this does NOT prove").

## 1. Create

```bash
cd terraform
terraform init
terraform plan -var-file=prod.tfvars -out=plan.tfplan     # read it
terraform apply plan.tfplan
```

Apply creates everything except the image and the secret values. The API service will not become healthy yet.

## 2. Push the image

Tags are immutable: a new tag per release. Authenticate Docker to the ECR repository in `ecr_repository_url`, push `…/rag-api:<image_tag>`.

## 3. Create the database roles (once)

The master credentials are in the secret named by the output `db_master_secret_arn` (created by RDS; the password is never in the state). From a host inside the VPC that can reach the database:

1. Connect as `ragh_admin` with that password, over TLS.
2. Run **an edited copy** of `rag-hibrido-pgvector/db/init/001_schema.sql`: replace the development passwords (`ragh_app_dev`, `ragh_ingest_dev`) with strong generated ones, and keep `CREATE EXTENSION vector` (it needs `rds_superuser`; check that your engine version supports it).
3. Never commit the edited copy.

## 4. Fill the secrets

Put the values into the three secrets listed in the output `app_secret_arns`:

| Secret | Value |
|---|---|
| `rag/app-dsn` | DSN of `ragh_app` (host = `db_endpoint`, `sslmode=require`) |
| `rag/ingest-dsn` | DSN of `ragh_ingest` |
| `rag/api-keys` | the `RAGH_API_KEYS` JSON |

Then force a new deployment of the service. The unhealthy-targets alarm clears once `/health` answers 200.

## 5. Load the corpus

Run the ingestion task definition (`ingest_task_definition`) once, with `aws ecs run-task` on the private subnets and the `app_security_group_id`.

## 6. Confirm alerts work

Confirm the SNS e-mail subscription from your inbox; check that the budget e-mails arrived. Until then nobody is told about anything.

## Operations

| Situation | Action |
|---|---|
| 5xx alarm | Look at `/ecs/rag-api` logs; check the database CPU and free-storage alarms |
| Unhealthy targets | Secrets empty? Database reachable (security group `db` allows only `app`)? Image listening on 0.0.0.0:8000? |
| Cost alert | `docs/COST.md` shows where the money goes (endpoints, load balancer, Fargate, RDS); stop the service (`api_desired_count = 0`) to pause compute |
| New corpus | Run the ingest task again |
| New release | New immutable tag, change `image_tag`, plan and apply (the circuit breaker rolls back a service that cannot stabilise) |
| Destroy | `deletion_protection` on the database and the load balancer must be turned off first (deliberate); the database takes a final snapshot |

## Never

* `terraform apply` with `offline.tfvars` or `offline_plan = true`.
* Open `allowed_client_cidrs` to `0.0.0.0/0` (a validation and rule P01 refuse it).
* Put a password in a `.tfvars` file or in the Terraform code.
