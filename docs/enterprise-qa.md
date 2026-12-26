# Questions a cloud or security team would ask

**Is it deployed? Does it work?** No. It was never applied to an AWS account. What exists is a configuration that validates, plans (69 resources), passes 19 policy rules on its plan and a second scanner with its remaining findings listed. The application has not run on it: the RAG repository now has a Dockerfile and a configurable bind address, but its image lacks the embedding model these no-internet tasks need, and neither the stack nor the image has been run on AWS.

**Why believe the policy checks?** Because each rule is tested by injecting the violation into the plan (62 mutations for 19 rules, none a no-op) and a rule that cannot read the attribute fails instead of passing. That shows the rules *can* fail; it does not show they cover everything.

**Can the database be reached from the internet?** Not through this configuration: private subnets, no internet gateway, `publicly_accessible = false`, and the database security group accepts 5432 only from the application's security group. Rules P01, P03, P04 and P07 check this on every plan.

**Where are the passwords?** The master password is created and owned by RDS and never enters the Terraform state. The application secrets are created empty and filled by hand. The RAG's own schema script contains development passwords that must be replaced before it runs on a real database (RUNBOOK step 3).

**What can the application do in AWS?** Nothing: its task role has no permissions. Its *execution* role (used by ECS, not by the code) can pull this one repository, write its own log group, read its own secrets and decrypt with the project key.

**Why endpoints instead of a NAT gateway? Is it cheaper?** It is **not** cheaper: four interface endpoints in two AZs cost about 58 USD/month, one NAT gateway about 33. The endpoints remove the route to the internet entirely, so a compromised container cannot send data out; that is the reason, and it is priced in [COST.md](COST.md).

**What does it cost?** About 116 USD/month for the defaults in us-east-1 at list price and assumed usage; 145 for a Multi-AZ, two-task variant. An estimate, not a bill. Budgets and SNS e-mail are assumed free from AWS documentation (not verified in the price API).

**What stops a surprise bill?** A monthly budget (150 USD default) with actual alerts at 50, 80 and 100% and a forecast alert at 100%, sent to the e-mails you give. A budget alert reports, it does not stop anything. Nothing here caps spending automatically.

**Is it highly available?** By default no: one task, single-AZ database. The load balancer spans two AZs; `api_desired_count = 2` and `db_multi_az = true` change that (scenario G in COST.md). There is no second region and no tested failover.

**Compliance (SOC 2, ISO 27001, Chilean data law)?** No claim. Encryption at rest and in transit, least-privilege IAM, logging and budgets are building blocks that help; none of this has been assessed against a framework. Personal data in logs and the retention of backups would need decisions for a real deployment.

**Which parts need a human before production?** Everything in the README's "does NOT prove" list: the image (embedding model, ARM64 build), a real apply in a sandbox, secret rotation, a remote state backend, access for the clients (VPN/DNS), Multi-AZ and log retention, and a review by someone who operates AWS.

**How do changes stay safe?** The CI runs format, validate, an offline plan, the policy rules with their mutations, the checkov gate and the cost tests. A change that opens a port, adds a wildcard to IAM or removes encryption fails a rule; one that adds a checkov finding fails the gate.
