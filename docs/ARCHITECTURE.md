# Architecture

Everything below is what `terraform plan` shows (69 resources). None of it has been applied to a real account.

## Topology

```mermaid
flowchart LR
  subgraph clients["Private client networks (allowed_client_cidrs: VPN, peering, office)"]
    U[Client]
  end
  subgraph vpc["VPC 10.20.0.0/16 - no internet gateway, no NAT, no public subnet"]
    subgraph a["private subnet AZ a"]
      ALBa[ALB node]
      T1[Fargate task: API]
      EPa[interface endpoints]
    end
    subgraph b["private subnet AZ b"]
      ALBb[ALB node]
      EPb[interface endpoints]
      DB[(RDS PostgreSQL 16<br/>pgvector, encrypted)]
    end
  end
  U -- "HTTPS 443" --> ALBa
  ALBa -- "HTTP 8000" --> T1
  T1 -- "5432, TLS" --> DB
  T1 -- "443" --> EPa
  EPa -.-> ECR[(ECR)]
  EPa -.-> SM[(Secrets Manager)]
  EPa -.-> CWL[(CloudWatch Logs)]
  T1 -- "443 via gateway endpoint" --> S3[(S3: image layers)]
  KMS{{KMS key}} -. encrypts .-> DB
  KMS -. encrypts .-> SM
  KMS -. encrypts .-> CWL
```

The interface endpoints are `ecr.api`, `ecr.dkr`, `logs` and `secretsmanager`, one network interface per AZ; S3 is a free gateway endpoint.

## Who may talk to whom (security groups)

```mermaid
flowchart LR
  C[allowed_client_cidrs] -- 443 --> ALB[sg alb]
  ALB -- 8000 --> APP[sg app]
  APP -- 5432 --> DB[sg db]
  APP -- 443 --> EP[sg endpoints]
  APP -- "443 (S3 prefix list)" --> S3[(S3 gateway)]
```

Every rule is a separate, named resource with a description; the database security group has one ingress rule (from `sg app`) and no egress rule at all.

## Identities

```mermaid
flowchart TB
  subgraph api["workload: api"]
    XA["execution role: pull the image, write ITS log group, read app-dsn + api-keys, decrypt with the project key"]
    TA["task role: NO permissions"]
  end
  subgraph ing["workload: ingest (one-off task)"]
    XI["execution role: same, but reads ONLY ingest-dsn"]
    TI["task role: NO permissions"]
  end
```

The RAG talks only to PostgreSQL, so the application roles need nothing from AWS. In PostgreSQL the two logins are the ones `rag-hibrido-pgvector` defines: `ragh_app` (reads through row-level security) and `ragh_ingest` (can insert, cannot read back).

## Secrets: what Terraform does and does not hold

```mermaid
sequenceDiagram
  participant TF as terraform apply
  participant RDS as RDS
  participant SM as Secrets Manager
  participant Op as operator (once)
  participant Task as ECS task
  TF->>RDS: create instance (manage_master_user_password)
  RDS->>SM: creates and owns the master secret (never in the state)
  TF->>SM: creates EMPTY secrets: app-dsn, ingest-dsn, api-keys
  Op->>RDS: connect with the master secret, run the schema, create roles with strong passwords
  Op->>SM: put the DSNs and the API keys JSON as secret values
  Task->>SM: at start, execution role reads only its own secrets
```
