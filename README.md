# rag-aws-terraform

![CI](https://github.com/crisvd/rag-aws-terraform/actions/workflows/ci.yml/badge.svg)

**Terraform that deploys the RAG of [`rag-hibrido-pgvector`](https://github.com/crisvd/rag-hibrido-pgvector) on AWS with least-privilege IAM, a fully private network and budget alerts, and checks itself with 19 policy rules that are each proven able to fail.** Nothing here was applied to a real AWS account: see [What this does NOT prove](#what-this-does-not-prove).

> Spanish summary: [README.es.md](README.es.md). Diagrams: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Cost: [docs/COST.md](docs/COST.md). Decisions: [docs/DECISIONS.md](docs/DECISIONS.md). Operations: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## What it builds (69 resources in the plan, 38 types)

```text
private clients ─443─► internal ALB (HTTPS only) ─8000─► Fargate task (ARM64) ─5432 TLS─► RDS PostgreSQL 16 + pgvector
                                                              │ 443
                                                    VPC endpoints: ecr.api, ecr.dkr, logs, secretsmanager (+ S3 gateway)
```

* **Network:** a VPC with **no internet gateway, no NAT and no public subnet**. Two private subnets, one security group per tier, every rule a separate named resource, the default security group closed, flow logs on. AWS services are reached through VPC endpoints.
* **IAM:** two workloads (the API, and a one-off ingestion task), each with its own execution role (reads *only its* secrets, writes *only its* log group, pulls *only this* repository) and its own task role with **no permissions at all**, because the RAG only talks to PostgreSQL. The ECS trust policies carry a confused-deputy guard; the two for VPC flow logs and RDS monitoring do not.
* **Data:** RDS PostgreSQL 16, encrypted with a customer-managed KMS key, not public, TLS enforced, 7-day backups, deletion protection, IAM authentication on, and the master password created and owned by RDS so **no password ever enters the Terraform state**. The application's secrets are created **empty** and filled by hand once ([RUNBOOK](docs/RUNBOOK.md)).
* **Budget and alarms:** a monthly budget with actual alerts at 50/80/100% and a **forecast** alert at 100%, and CloudWatch alarms (5xx, unhealthy targets, API CPU, DB CPU, DB free storage) that notify an encrypted SNS topic.
* **Cost estimate:** a script that reads the resources from the plan and prices them with public AWS unit prices, including the alternatives.

## What was verified, and how

No account, no `apply`. Terraform runs a **plan with fake credentials**; the plan is exported as JSON and checked by code.

| Check | Result |
|---|---|
| `terraform fmt -check`, `terraform validate` | pass |
| `terraform plan` offline (fake credentials, provider `skip_*` flags, no API-calling data sources) | **69 to add**, 0 to change, 0 to destroy |
| **19 policy rules** over the plan JSON ([`policy/rules.py`](policy/rules.py)) | 19/19 pass on the real plan |
| **62 mutation tests**: for every rule, inject the violation into a copy of the plan and require that rule to report it ([`tests/test_policy.py`](tests/test_policy.py)) | 62/62 detected, none a no-op, each rule has at least one |
| **checkov** 3.4.17 as a second opinion | code: 247 passed, **14 failed** (11 distinct); plan: 197 passed, 11 failed. All listed, none skipped |
| Cost estimator vs a hand calculation | agrees within rounding |

A rule that cannot read what it needs (an attribute unknown at plan time) **fails** instead of passing. Writing the rules also found two defects in the rules themselves (a trust policy has no `resources`; an alarm action is an ARN that exists only after apply), which is what the baseline test is for.

### What checkov found, in full

The 14 findings are listed in [`policy/checkov_accepted.json`](policy/checkov_accepted.json) with a reason each, and the CI fails when a **new** one appears or an accepted one disappears. They are **not** suppressed in the scan.

| Check | Resource | Status | Why |
|---|---|---|---|
| CKV2_AWS_57 (x3) | the 3 application secrets | **open** | No automatic rotation: it needs a rotation function and a procedure to change a PostgreSQL role password. Not built |
| CKV_AWS_157 | the database | **open** | Single-AZ by default (dev, half the DB cost); `db_multi_az = true` for production |
| CKV_AWS_338 (x4) | log groups | **open** | 30-day retention by default to bound cost; regulated use needs 365+ |
| CKV_AWS_145 | ALB log bucket | accepted | ALB access logs can only be delivered to SSE-S3 buckets, not SSE-KMS |
| CKV_AWS_109, 111, 356 | key policy | accepted | The standard account-root statement of a KMS key policy; allowlisted by name in rule P11 |
| CKV_AWS_144, CKV_AWS_18, CKV2_AWS_62 | ALB log bucket | not applicable | Replication, access logging and event notifications of a log bucket for a dev stack |

## Cost (estimate, not a bill)

About **116 USD/month** for the defaults (us-east-1, list prices), and the interesting part is **where it goes**: four interface endpoints in two AZs cost 58.50, *more than one NAT gateway* (33.30). The endpoints are therefore a **security** choice (the tasks have no route to the internet), not a saving. Full table with six alternatives, every unit price with its source and date, and what is *not* included: [docs/COST.md](docs/COST.md). Prices were read from the AWS public price list on **2026-12-25**; the estimate uses usage assumptions I made up (3 GB of logs, 1 LCU, ...) that the plan cannot know.

## What this does NOT prove

* **It was never applied.** `plan` checks the configuration against the provider's schema; it does not prove that AWS accepts every attribute and combination, that quotas allow it, or that the resources behave as intended at run time. Things I believe but did **not** verify against AWS: that `pgvector` is installable on the RDS PostgreSQL 16 this selects (`engine_version = "16"`); that the interface endpoints and policies are enough for a Fargate task to start with no internet; that the key policy lets every service use the key; that `aws_elb_service_account` is the right log-delivery principal for the region.
* **The RAG image has never run on this stack, and that is the largest gap.** Since `rag-hibrido-pgvector` commit `74cf4aa` that repository has a Dockerfile (520 MB, non-root uid 10001) and a configurable bind address (`RAGH_HOST`; the image sets `0.0.0.0`; the default outside a container stays `127.0.0.1`). Read against this configuration: port 8000 and the `/health` path match the target group; the `RAGH_*` names match; and because an ECS `command` overrides the image's `CMD` but not its `ENV`, the default `api_command` now binds `0.0.0.0`. **I compared the texts; I did not re-plan or re-validate this stack against the image, and I did not run the image on AWS.** What would still fail or needs a change (see DECISIONS 15): the image does **not** contain the embedding model (it downloads it on the first `/ask` into `/models`), while these tasks have no internet, `HF_HUB_OFFLINE=1`, a read-only root file system and only `/tmp` writable; and the image must be built `linux/arm64` (the one tested was built on x86). I also did not verify that `HF_HUB_OFFLINE=1` is enough for the embedding library to find a baked-in model.
* **The schema script is not run by Terraform.** `rag-hibrido-pgvector/db/init/001_schema.sql` creates roles with **hard-coded development passwords**; a real deployment has to run an edited copy with strong passwords ([RUNBOOK](docs/RUNBOOK.md)).
* **The cost is arithmetic on list prices and assumed usage**, for one region, with the exclusions in COST.md. Budgets and SNS e-mail are priced at 0 from AWS documentation, not from the price API.
* **The policy rules check what I thought of.** 19 rules are not a security review; a rule passing means "this property holds in the plan", and the 62 mutations show the rules *can* fail, not that nothing else is wrong. No WAF, no GuardDuty/Config/CloudTrail, no private CA, no VPN or DNS for the clients (the load balancer is internal and unreachable from the internet by design), and no authenticated review by a cloud engineer.
* **State is local.** There is no remote backend (a state bucket and lock are a chicken-and-egg step that I left out); anyone using this for real needs an encrypted S3 backend with locking before the first `apply`.
* **One account, one region (us-east-1), one environment.** No modules, no workspaces, no multi-account landing zone, no disaster-recovery region.

## Run the checks (no AWS account, no cost)

```bash
# Terraform >= 1.9 on the PATH; Python 3.10+
pip install checkov                                   # only for the second opinion
python scripts/refresh_fixture.py                     # offline plan -> tests/fixtures/plan.json
python -m unittest discover -s tests -t .             # 11 tests: baseline, the 62 mutations (as sub-tests), cost
python policy/rules.py tests/fixtures/plan.json       # human-readable rule report
python scripts/checkov_gate.py                        # checkov vs the accepted list
python cost/estimate.py tests/fixtures/plan.json      # cost table
```

To deploy it for real you would supply `account_id`, `allowed_client_cidrs`, `certificate_arn`, `image_tag` and `notification_emails`, configure a remote state backend, and follow the [RUNBOOK](docs/RUNBOOK.md). **I never ran `terraform apply`, and `offline.tfvars` (fake values) must never be used with it.**

## Layout

```
terraform/   versions, variables, kms, network, database, secrets, ecr, iam, alb, ecs, observability, budget, outputs, offline.tfvars
policy/      rules.py (19 rules), checkov_accepted.json
tests/       test_policy.py (baseline + 62 mutations), test_cost.py, fixtures/plan.json (the offline plan, committed)
cost/        estimate.py, prices.us-east-1.json (each price with service, date, usagetype)
scripts/     refresh_fixture.py (offline plan), checkov_gate.py
docs/        ARCHITECTURE (Mermaid), COST, DECISIONS, CONFIGURATION, RUNBOOK, enterprise-qa, risk-matrix
```

Part of a portfolio: the application is [rag-hibrido-pgvector](https://github.com/crisvd/rag-hibrido-pgvector); the governance side is in [governance-as-code](https://github.com/crisvd/governance-as-code).
