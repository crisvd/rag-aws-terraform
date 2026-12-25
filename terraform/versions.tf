terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region

  # Every resource carries these tags (tags_all). The policy tests fail if one is missing.
  default_tags {
    tags = {
      Project     = "rag-aws-terraform"
      Environment = var.environment
      ManagedBy   = "terraform"
      CostCenter  = var.cost_center
    }
  }

  # Offline plan: only for the CI and the policy tests (see docs/CONFIGURATION.md). A real run leaves these false.
  skip_credentials_validation = var.offline_plan
  skip_requesting_account_id  = var.offline_plan
  skip_metadata_api_check     = var.offline_plan
  skip_region_validation      = var.offline_plan
}
