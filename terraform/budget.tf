# Budget alerts are the one control that exists to protect the owner's wallet, so they are not optional.
resource "aws_budgets_budget" "monthly" {
  name         = "${var.name_prefix}-monthly"
  account_id   = var.account_id
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # No cost filter on purpose: a filter by tag only works once the tag is activated as a cost-allocation tag in Billing (it takes
  # about a day), and until then the budget would see 0 USD and never fire. The budget covers the whole account (docs/DECISIONS.md #9).

  dynamic "notification" {
    for_each = [
      { threshold = 50, type = "ACTUAL" },
      { threshold = 80, type = "ACTUAL" },
      { threshold = 100, type = "ACTUAL" },
      { threshold = 100, type = "FORECASTED" },
    ]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value.threshold
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value.type
      subscriber_email_addresses = var.notification_emails
    }
  }
}
