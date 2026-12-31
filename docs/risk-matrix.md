# Risk matrix

Likelihood (L) and impact (I) are my judgement, 1 to 5, for someone who *deploys this stack as it is*. Status says what the repository does about it.

| ID | Risk | L | I | Control in this repo | Status |
|---|---|---|---|---|---|
| R1 | **The RAG container does not start or cannot answer as deployed**: the image now exists and binds `0.0.0.0`, but it does not contain the embedding model, the tasks have no internet (`HF_HUB_OFFLINE=1`), the root file system is read-only and the task definition is ARM64 while the tested image was built on x86 | 4 | 4 | `api_command` variable; unhealthy-targets alarm; the exact changes needed are listed in DECISIONS 15; stated first in the README | **Open** (never run on AWS; stack not re-validated against the image) |
| R2 | **Config valid in the plan, rejected or wrong in AWS** (never applied: pgvector version, key policy, endpoints) | 4 | 3 | Offline plan, policy rules, mutation tests | **Open**: only a real `apply` in a sandbox account answers it |
| R3 | **Bill larger than expected** (a budget with the wrong scope, endpoints, ALB, logs) | 3 | 3 | Budget with actual and forecast alerts that reach an e-mail; estimate with alternatives; test that the default budget exceeds the estimate | Mitigated; the estimate uses assumed usage |
| R4 | **Budget alerts never arrive** (unconfirmed subscription, wrong e-mail, a tag filter that sees 0) | 3 | 4 | No tag filter (decision 9); P17 requires a recipient on every notification | Partly: nothing checks the e-mail address works |
| R5 | **Secrets left empty or set wrongly** after apply: tasks cannot start | 4 | 2 | RUNBOOK step; unhealthy-targets alarm | Documented |
| R6 | **Application secrets never rotate** (DB role passwords, API keys) | 4 | 3 | Held in Secrets Manager under a customer key; no value in state | **Open** (CKV2_AWS_57) |
| R7 | **Data exposed through a wide network rule or IAM wildcard** introduced in a later change | 3 | 5 | P01-P04, P11, P13 over every plan; 62 mutations prove the rules can fail; checkov gate | Mitigated for what the rules cover |
| R8 | **Schema script with development passwords** run on the real database | 3 | 5 | RUNBOOK says to run an edited copy | Documented; outside Terraform |
| R9 | **Database loss** (single-AZ, 7-day backups, one region) | 2 | 5 | Backups, deletion protection, final snapshot | Single-AZ by default; no cross-region copy (CKV_AWS_157 open) |
| R10 | **Terraform state lost or leaked** (local state) | 3 | 3 | No secret values in state | **Open**: configure a remote encrypted backend before real use |
| R11 | **No path from clients to the internal load balancer** (VPN, peering, DNS) | 4 | 2 | `allowed_client_cidrs` documents the contract | Not built |
| R12 | **Image supply chain**: an unscanned or mutable image runs | 2 | 4 | Immutable tags, scan on push | Scanning reports, it does not block |
| R13 | **Logs hold personal data** (queries, flow logs) kept 30 days | 3 | 3 | Encrypted, bounded retention on the log groups Terraform creates; the RAG masks PII on its side | The groups that RDS (exported PostgreSQL logs, enhanced monitoring) and Container Insights create themselves are outside Terraform: neither the 30 days nor rule P09 reaches them, so set their retention after the first apply. Retention and access policy for a real deployment are not defined |
| R14 | **Rules give false confidence** | 3 | 3 | Mutation tests; rules fail on "cannot read"; README lists what is not covered | Documented |
| R15 | **The fixture goes stale** (plan JSON committed, code changes) | 3 | 2 | CI runs `refresh_fixture.py --check` | Mitigated |
