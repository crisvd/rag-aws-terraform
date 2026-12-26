# Decisions

Each entry: what I chose, why, and what it costs.

**1. No internet path at all: private subnets, no internet gateway, no NAT, VPC endpoints.**
The RAG only needs PostgreSQL, its image, its secrets and its logs. With no route out, a compromised container has nowhere to send data. *Cost:* the four interface endpoints are about 58 USD/month in two AZs, which is **more than one NAT gateway** (about 33). I expected the opposite and measured it ([COST.md](COST.md)); the endpoints are therefore a security choice, and I say so instead of calling them a saving. *Consequence:* the tasks cannot download anything at run time, so the embedding model has to be inside the image.

**2. The load balancer is internal, with an HTTPS listener only.**
There is no HTTP listener, so nothing redirects and nothing is served in clear. TLS ends at the load balancer; the hop to the task (port 8000) is plain HTTP inside private subnets, restricted by security groups (checkov does not flag it; a stricter policy would want TLS to the task too, which needs certificates inside the image). *Consequence:* clients need a private path (VPN, peering) and a certificate you supply (`certificate_arn`); I do not create DNS or a certificate.

**3. No secret value ever passes through Terraform.**
The database master password is created and owned by RDS (`manage_master_user_password`), so it is not in the state. The three application secrets are created **empty** and filled by hand once. *Cost:* a manual step and tasks that cannot start until it is done (the unhealthy-targets alarm is for that); no automatic rotation (checkov CKV2_AWS_57, open).

**4. Two workloads, four roles, and the application roles are empty.**
The API and the ingestion task each get their own execution role (its secrets, its log group, this repository) and their own task role with **no permissions**, because the RAG only talks to PostgreSQL. A bug in the application cannot call an AWS API. *Cost:* more roles; the two execution roles differ by one secret list.

**5. One KMS key for RDS, secrets, ECR, SNS and logs.**
One key to manage, rotate and audit. A key per data class would give finer separation of duties and cost 1 USD more each. *Exception:* the ALB log bucket uses SSE-S3 because ALB cannot deliver to a KMS bucket.

**6. Container definitions are built from variables and secret *names*, not from resource ARNs.**
A reference to `aws_secretsmanager_secret...arn` makes the whole `container_definitions` string unknown at plan time, and then the policy tests cannot read it. Using the names (which ECS accepts for a secret in the same region) and constructing the image address from variables keeps the plan auditable. *Cost:* the image address and the secret names are duplicated knowledge (a test would catch a mismatch only in a real apply).

**7. Offline plan with fake credentials, behind a variable.**
`offline_plan = true` turns on the provider's `skip_*` flags and `offline.tfvars` carries fake values. There are no data sources that call AWS (availability zones and the account id are variables; `aws_elb_service_account` is a static lookup). It is what lets the CI and anyone without an account check the stack. *Cost:* the plan proves the schema, not the behaviour.

**8. Policy as code over the plan JSON, with mutation tests, and rules that fail when they cannot read.**
Rules read `terraform show -json` and for each one a test injects the violation and requires it to be caught (62 mutations for 19 rules). A rule that never fails proves nothing, and one that returns "ok" when it could not read the attribute is worse. IAM rules read the *configuration* section of the plan (the policy documents), because rendered policy JSON is unknown until apply. The allowlist of wildcard statements is explicit, with a reason each (`WILDCARD_ALLOWED`).

**9. The budget has no cost filter.**
A filter by the `Project` tag only works after the tag is activated as a cost-allocation tag in Billing (about a day); until then the budget would see 0 USD and never fire, a silent failure in the one control meant to protect the wallet. It covers the whole account instead. *Cost:* in an account that runs other things the alerts include them. The default limit (150 USD) is above the estimate of the defaults, enforced by a test.

**10. checkov findings are accepted one by one, not skipped.**
Skipping a check hides it. The scan keeps reporting all 14 findings; `policy/checkov_accepted.json` holds a reason for each, and the CI fails on a new finding or a stale entry.

**11. Fargate on ARM64.**
About 20% cheaper per vCPU and GB than x86 at list price. *Cost:* the image must be built for `linux/arm64`; the cost estimate assumes it, and a rule (P15) fails if the platform is changed.

**12. Local Terraform state, no backend.**
A remote state bucket and lock table must exist before the stack that uses them: a bootstrap step I left out. Anyone applying this for real configures an encrypted S3 backend with locking first; the state of this stack holds no secret values (decision 3), which limits but does not remove the need.

**13. One flat root module, no modules.**
69 resources in 13 files read fine. Modules would add indirection with nothing to reuse yet.

**14. Defaults sized for a demo.**
`db.t4g.micro`, single-AZ, one task, 7-day backups, 30-day logs. `docs/COST.md` prices the production-leaning alternatives; checkov flags the Multi-AZ and retention defaults and they stay listed as open.

**15. What would have to change to deploy the real RAG image (a list, not a change).**
Compared on 2026-12-26 by reading `terraform/*.tf` against `rag-hibrido-pgvector` commit `74cf4aa` (Dockerfile, `ragh/config.py`). The stack was **not** re-planned and the image was **not** run on AWS; the Terraform is unchanged.
*Already consistent:* container and target-group port 8000; ALB health check `/health` expecting 200 (interval 30 s, so a database outage makes it unhealthy, which is the intended signal); `RAGH_DSN_APP`, `RAGH_API_KEYS`, `RAGH_EMBEDDER`, `RAGH_MODE`, `RAGH_RERANK` exist in `ragh/config.py`; no `user` in the task definition and the image runs as uid 10001; the default `api_command` binds `0.0.0.0` because the image sets `RAGH_HOST=0.0.0.0`; the image refuses the demo keys off loopback and the stack supplies `RAGH_API_KEYS`.
*Would have to change:* (a) **the embedding model**: the image downloads it into `/models` on the first `/ask`, but the tasks have no internet (`HF_HUB_OFFLINE=1`, no NAT) and `readonlyRootFilesystem = true` with only `/tmp` writable. Either bake the model into the image (as the RUNBOOK assumed) or set `FASTEMBED_CACHE_PATH` to a writable mount and provide the files some other way; until then the first semantic query fails. (b) **the build platform**: the task definition is ARM64 (decision 11) and the image tested was built on x86; build with `--platform linux/arm64`. (c) **the `api_command` description** in `terraform/variables.tf` (and the copy inside `tests/fixtures/plan.json`) still says the default binds 127.0.0.1; correcting it is a Terraform edit and the fixture must then be regenerated, so it was left as is. (d) **ECS ignores the image's `HEALTHCHECK`**; only the ALB check counts, and `/health` waits up to ~30 s when the database is down (the pool default), so the target is marked unhealthy by timeout rather than by a fast 503 (a behaviour of the RAG repository, documented there).
