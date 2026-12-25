variable "region" {
  description = "AWS region. us-east-1 is the cheapest; sa-east-1 is closest to Chile and costs more."
  type        = string
  default     = "us-east-1"
}

variable "availability_zones" {
  description = "Exactly two AZs (RDS subnet groups and load balancers need two). A variable, not a data source, so a plan needs no API call."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
  validation {
    condition     = length(var.availability_zones) == 2
    error_message = "Give exactly two availability zones."
  }
}

variable "account_id" {
  description = "12-digit AWS account id (the budget needs it)."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "account_id must be 12 digits."
  }
}

variable "environment" {
  type    = string
  default = "dev"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging or prod."
  }
}

variable "cost_center" {
  type    = string
  default = "portfolio"
}

variable "name_prefix" {
  type    = string
  default = "rag"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "allowed_client_cidrs" {
  description = "Private CIDRs (VPN, peering, office network) allowed to reach the internal load balancer on 443. 0.0.0.0/0 is refused."
  type        = list(string)
  validation {
    condition     = length(var.allowed_client_cidrs) > 0 && !contains(var.allowed_client_cidrs, "0.0.0.0/0")
    error_message = "Give at least one CIDR and never 0.0.0.0/0."
  }
}

variable "certificate_arn" {
  description = "ACM certificate for the HTTPS listener (there is no HTTP listener)."
  type        = string
}

variable "image_tag" {
  description = "Tag of the API image in the ECR repository this stack creates (tags are immutable). The image must be linux/arm64 and carry the embedding model: the tasks have no internet."
  type        = string
}

variable "api_command" {
  description = "Command of the API container. The default is the RAG's own `serve`, which binds 127.0.0.1 and therefore cannot receive traffic from the load balancer: until rag-hibrido-pgvector can bind 0.0.0.0 (or the image runs uvicorn itself) set this to a command that does. See README, 'What this does NOT prove'."
  type        = list(string)
  default     = ["python", "-m", "ragh", "serve"]
}

variable "api_cpu" {
  type    = number
  default = 512
}

variable "api_memory" {
  type    = number
  default = 1024
}

variable "api_desired_count" {
  type    = number
  default = 1
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_allocated_storage_gb" {
  type    = number
  default = 20
}

variable "db_multi_az" {
  type    = bool
  default = false
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "monthly_budget_usd" {
  description = "Monthly limit of the budget. Must be above the expected spend (cost/estimate.py: about 116 USD for the defaults) or the alerts fire at once; a test keeps the default above that estimate."
  type        = number
  default     = 150
}

variable "notification_emails" {
  description = "Receive the budget and alarm notifications (alarm subscriptions must be confirmed from the email)."
  type        = list(string)
}

variable "offline_plan" {
  description = "true only to run plan/validate with fake credentials (CI, policy tests). Never with apply."
  type        = bool
  default     = false
}
