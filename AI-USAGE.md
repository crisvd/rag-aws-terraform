# How AI was used in this repository

This project was built in a pair-programming session with an AI assistant (Claude, Anthropic), working from the repository owner's goals; the commit history declares it with `Co-Authored-By` trailers.

**What the AI did:** designed the architecture, wrote the Terraform, the policy rules and their 62 mutation tests, the cost estimator and the documentation; downloaded the AWS public price list and extracted the unit prices; ran `terraform validate` and an offline `plan` with fake credentials, checkov, and the tests; interpreted the results, including the two defects it found in its own rules and the cost finding about NAT gateways.

**What the owner did:** chose the project and its constraints (zero cost, no AWS account, public repository) and reviewed the results.

**What was not done:** nothing was applied to an AWS account, nobody who operates AWS reviewed it, and the RAG application was not built into an image or run on this stack. Nothing in this repository is a claim that it works in AWS; the README lists what is unverified.
