import json
import re
import unittest
from pathlib import Path

from cost import estimate as E

ROOT = Path(__file__).resolve().parents[1]
PLAN = json.loads((ROOT / "tests" / "fixtures" / "plan.json").read_text(encoding="utf-8"))


class CostEstimate(unittest.TestCase):
    def setUp(self):
        self.f = E.facts(PLAN)
        self.sc = {k: e for k, _, e in E.scenarios(PLAN)}

    def test_facts_come_from_the_plan(self):
        self.assertEqual((self.f["tasks"], self.f["db_class"], self.f["multi_az"], self.f["interface_endpoints"], self.f["azs"]),
                         (1, "db.t4g.micro", False, 4, 2))

    def test_baseline_matches_a_hand_calculation(self):
        h = E.HOURS
        hand = (0.5 * 0.03238 + 1 * 0.00356) * h                      # one 0.5 vCPU / 1 GB ARM task
        hand += 0.016 * h + 20 * 0.115                                # db.t4g.micro single-AZ + 20 GB gp3
        hand += (0.0225 + 0.008) * h                                  # one ALB at 1 LCU
        hand += 4 * 2 * 0.01 * h + 10 * 0.01                          # 4 endpoints x 2 AZs + 10 GB
        hand += 1.0 + (200_000 - 20_000) / 10_000 * 0.03              # one KMS key + requests over the free tier
        hand += 4 * 0.40 + 10 * 0.05                                  # 3 secrets + the RDS-managed one, 100k requests
        hand += 5 * 0.10 + 5 * 0.50 + 5 * 0.03                        # 5 alarms, 5 GB logs ingested and stored
        hand += 3 * 0.10 + 1 * 0.023                                  # ECR + ALB log bucket
        self.assertAlmostEqual(self.sc["A"].total, hand, delta=0.15)  # lines are rounded to cents

    def test_the_nat_comparison_is_not_the_folk_wisdom(self):
        # With two AZs, four interface endpoints cost more than one NAT gateway; two NATs cost more than the endpoints.
        self.assertLess(self.sc["B"].total, self.sc["A"].total)
        self.assertGreater(self.sc["C"].total, self.sc["A"].total)

    def test_multi_az_and_ha_cost_more(self):
        self.assertGreater(self.sc["E"].total, self.sc["A"].total)
        self.assertGreater(self.sc["G"].total, self.sc["E"].total)

    def test_default_budget_is_above_the_estimate_of_the_defaults(self):
        default = float(re.search(r'variable "monthly_budget_usd".*?default\s*=\s*([0-9.]+)', (ROOT / "terraform" / "variables.tf").read_text(encoding="utf-8"), re.S).group(1))
        self.assertGreater(default, self.sc["A"].total)

    def test_every_price_has_a_source_and_a_date(self):
        for k, v in E.PRICES.items():
            if isinstance(v, dict):
                self.assertTrue(v.get("service") and v.get("published") and v.get("usagetype"), k)
                self.assertGreater(v["usd"], 0, k)


if __name__ == "__main__":
    unittest.main()
