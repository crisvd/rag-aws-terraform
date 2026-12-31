# Cost estimate

**An estimate, not a bill.** It is arithmetic on AWS list prices (region **us-east-1**, on-demand, USD) and on usage assumptions I chose; the stack was never applied, so no real invoice exists to compare against. Prices come from the AWS public price list API, fetched **2026-12-25**; every price, its service, its publication date and its `usagetype` is in [`cost/prices.us-east-1.json`](../cost/prices.us-east-1.json). Regenerate: `python cost/estimate.py tests/fixtures/plan.json`.

The resource counts (tasks, database class, endpoints, alarms, secrets...) are read from the Terraform plan, so changing the code changes the estimate; the tests check the baseline against a hand calculation.

## Result (USD per month, 730 hours)

Read from the plan: {"tasks": 1, "cpu": 512, "memory": 1024, "db_class": "db.t4g.micro", "multi_az": false, "storage_gb": 20, "interface_endpoints": 4, "azs": 2, "kms_keys": 1, "secrets": 4, "alarms": 5, "albs": 1, "log_retention_days": 30}

| Line | A | B | C | D | E | F | G |
|---|---:|---:|---:|---:|---:|---:|---:|
| Interface VPC endpoints | 58.50 | 0.00 | 0.00 | 29.30 | 58.50 | 58.50 | 58.50 |
| Application load balancer | 22.27 | 22.27 | 22.27 | 22.27 | 22.27 | 22.27 | 22.27 |
| Fargate tasks (ARM64) | 14.42 | 14.42 | 14.42 | 14.42 | 14.42 | 14.42 | 28.84 |
| RDS instance | 11.68 | 11.68 | 11.68 | 11.68 | 23.36 | 23.36 | 23.36 |
| CloudWatch (alarms + logs) | 3.15 | 3.15 | 3.15 | 3.15 | 3.15 | 3.15 | 3.15 |
| RDS storage | 2.30 | 2.30 | 2.30 | 2.30 | 4.60 | 2.30 | 4.60 |
| Secrets Manager | 2.10 | 2.10 | 2.10 | 2.10 | 2.10 | 2.10 | 2.10 |
| KMS | 1.54 | 1.54 | 1.54 | 1.54 | 1.54 | 1.54 | 1.54 |
| ECR + S3 (images, ALB logs) | 0.32 | 0.32 | 0.32 | 0.32 | 0.32 | 0.32 | 0.32 |
| NAT gateways | 0.00 | 33.30 | 66.15 | 0.00 | 0.00 | 0.00 | 0.00 |
| **Total USD / month** | **116.28** | **91.08** | **123.93** | **87.08** | **130.26** | **127.96** | **144.68** |

* **A** As planned (the defaults)
* **B** Planned, but ONE NAT gateway instead of the endpoints (egress to the internet opens)
* **C** Planned, but TWO NAT gateways (one per AZ) instead of the endpoints
* **D** Planned, endpoints in ONE AZ only (tasks in the other AZ cross AZs; not what the plan builds)
* **E** Planned, RDS Multi-AZ
* **F** Planned, RDS db.t4g.small
* **G** High availability: Multi-AZ RDS + 2 tasks

## What the numbers say

* **The default stack is about 116 USD/month, and about half of it is the interface endpoints** (58.50): four endpoints, one network interface in each of two AZs, 0.01 USD per interface-hour. The load balancer is next (22.27).
* **The usual advice "NAT gateways are expensive" is not true here.** One NAT gateway (scenario B, 91.08) is cheaper than the four endpoints in two AZs (A, 116.28); two NAT gateways (C, 123.93) are slightly more expensive. NAT is cheap per hour (0.045) and charged per GB (0.045); endpoints are cheap per GB and charged per interface-hour. With few endpoints and little traffic the NAT wins on price.
* **So the endpoints are a security decision, not a saving.** With a NAT the tasks can reach the whole internet (a compromised container could exfiltrate); with endpoints there is no route out at all. This design pays about 25 USD/month for that. If the price is not worth it, scenario B needs a public subnet, an internet gateway and a route, which this stack deliberately does not contain.
* **Multi-AZ database** (E) adds 13.98; the instance and the storage both double. **High availability** (G: Multi-AZ + 2 tasks) is 144.68.
* **The default budget is 150 USD** so that a normal month does not breach it; the 50% alert (75 USD) will fire during every month of normal use. A test fails if the default budget is not above the estimate of the defaults.

## Usage assumptions (the plan cannot know these)

| Assumption | Value |
|---|---|
| Hours per month | 730 |
| Application logs ingested | 3.0 GB/month |
| VPC flow logs ingested | 2.0 GB/month |
| Load balancer capacity | 1.0 LCU average (a quiet internal API) |
| Data through the interface endpoints | 10.0 GB/month |
| KMS requests | 200,000/month (20,000 are free) |
| Secrets Manager API requests | 100,000/month |
| Container images in ECR | 3.0 GB |
| ALB access logs in S3 | 1.0 GB |
| Data through a NAT (scenarios B, C) | 10.0 GB/month |

## Not included

* **AWS Budgets and SNS e-mail** are priced at 0 here. AWS documents the first two budgets per account as free and the first 1,000 e-mail notifications as free, but those prices are not in the price-list API, so I did not verify them in this session.
* **RDS backup storage** beyond the free allowance equal to the database size, **RDS Performance Insights** beyond the free 7-day retention, **enhanced monitoring** log volume, **ECS Container Insights** (enabled in `terraform/ecs.tf`; its metrics and logs are charged, and I did not price them), **data transfer out** and **cross-AZ transfer**, **taxes**, **support plans**, the **ACM certificate** (public certificates are free; a private CA is not), the cost of building and storing a larger image, and the **domain/DNS** and **VPN or peering** that give the clients a path to the internal load balancer.
* **Other regions.** `sa-east-1` (closest to Chile) has different prices and I did not fetch them; assume it costs more.
* **Free tier** (new-account credits) is ignored.
