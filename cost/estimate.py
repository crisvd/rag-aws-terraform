"""Monthly cost ESTIMATE of the planned stack, from the resources in `terraform show -json` and public unit prices.

This is arithmetic on list prices and on usage ASSUMPTIONS written below; it is not a bill. It ignores taxes, free tiers
other than the ones named, data transfer out, support plans and anything not in the plan. Prices: cost/prices.us-east-1.json.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

HOURS = 730  # hours in an average month
PRICES = json.loads((Path(__file__).with_name("prices.us-east-1.json")).read_text(encoding="utf-8"))
P = {k: v["usd"] for k, v in PRICES.items() if isinstance(v, dict)}


@dataclass(frozen=True)
class Usage:
    """What the plan cannot tell: how much the stack is used. Every number is an assumption, listed in docs/COST.md."""
    app_log_gb: float = 3.0          # API + ingest logs ingested per month
    flow_log_gb: float = 2.0         # VPC flow logs ingested per month
    alb_lcu: float = 1.0             # average load balancer capacity units (1 = a quiet internal API)
    endpoint_gb: float = 10.0        # data through the interface endpoints (image pulls, logs, secrets)
    kms_requests: int = 200_000
    secret_requests: int = 100_000
    ecr_gb: float = 3.0              # image with the embedding model baked in, a few retained versions
    alb_log_gb: float = 1.0
    nat_gb: float = 10.0             # only for the NAT alternative


@dataclass
class Estimate:
    lines: dict[str, float] = field(default_factory=dict)

    def add(self, name: str, usd: float) -> None:
        self.lines[name] = round(self.lines.get(name, 0.0) + usd, 2)

    @property
    def total(self) -> float:
        return round(sum(self.lines.values()), 2)


def _after(plan, rtype):
    return [r["change"]["after"] for r in plan["resource_changes"] if r["type"] == rtype and r["change"].get("after") is not None]


def facts(plan: dict) -> dict:
    """The numbers the cost depends on, read from the plan."""
    td = {x["family"]: x for x in _after(plan, "aws_ecs_task_definition")}
    svc = _after(plan, "aws_ecs_service")[0]
    db = _after(plan, "aws_db_instance")[0]
    return {
        "tasks": svc["desired_count"], "cpu": int(td["rag-api"]["cpu"]), "memory": int(td["rag-api"]["memory"]),
        "db_class": db["instance_class"], "multi_az": bool(db["multi_az"]), "storage_gb": db["allocated_storage"],
        "interface_endpoints": len([x for x in _after(plan, "aws_vpc_endpoint") if x["vpc_endpoint_type"] == "Interface"]),
        "azs": len(_after(plan, "aws_subnet")), "kms_keys": len(_after(plan, "aws_kms_key")),
        "secrets": len(_after(plan, "aws_secretsmanager_secret")) + (1 if db.get("manage_master_user_password") else 0),
        "alarms": len(_after(plan, "aws_cloudwatch_metric_alarm")), "albs": len(_after(plan, "aws_lb")),
        "log_retention_days": [x["retention_in_days"] for x in _after(plan, "aws_cloudwatch_log_group")][0],
    }


def rds_hour(cls: str, multi: bool) -> float:
    key = f"rds_pg_{cls.replace('db.', '').replace('.', '_')}_{'multi' if multi else 'single'}_hour"
    if key not in P:
        raise KeyError(f"no price for {cls} (add it to cost/prices.us-east-1.json)")
    return P[key]


def estimate(f: dict, u: Usage = Usage(), *, nat: int = 0, endpoint_azs: int | None = None, drop_endpoints: bool = False) -> Estimate:
    e = Estimate()
    e.add("Fargate tasks (ARM64)", f["tasks"] * (f["cpu"] / 1024 * P["fargate_arm_vcpu_hour"] + f["memory"] / 1024 * P["fargate_arm_gb_hour"]) * HOURS)
    e.add("RDS instance", rds_hour(f["db_class"], f["multi_az"]) * HOURS)
    e.add("RDS storage", f["storage_gb"] * P["rds_gp3_gb_month_multi" if f["multi_az"] else "rds_gp3_gb_month_single"])
    e.add("Application load balancer", f["albs"] * (P["alb_hour"] + u.alb_lcu * P["alb_lcu_hour"]) * HOURS)
    if not drop_endpoints:
        e.add("Interface VPC endpoints", f["interface_endpoints"] * (endpoint_azs or f["azs"]) * P["vpc_endpoint_hour"] * HOURS + u.endpoint_gb * P["vpc_endpoint_gb"])
    if nat:
        e.add("NAT gateways", nat * P["nat_gateway_hour"] * HOURS + u.nat_gb * P["nat_gateway_gb"])
    e.add("KMS", f["kms_keys"] * P["kms_key_month"] + max(u.kms_requests - PRICES["kms_10k_requests"]["free_requests_month"], 0) / 10_000 * P["kms_10k_requests"])
    e.add("Secrets Manager", f["secrets"] * P["secret_month"] + u.secret_requests / 10_000 * P["secret_10k_requests"])
    logs = u.app_log_gb + u.flow_log_gb
    e.add("CloudWatch (alarms + logs)", f["alarms"] * P["cw_alarm_month"] + logs * P["cw_logs_ingest_gb"] + logs * P["cw_logs_storage_gb_month"] * min(f["log_retention_days"], 30) / 30)
    e.add("ECR + S3 (images, ALB logs)", u.ecr_gb * P["ecr_gb_month"] + u.alb_log_gb * P["s3_standard_gb_month"])
    return e


def scenarios(plan: dict) -> list[tuple[str, str, Estimate]]:
    f = facts(plan)
    ha = {**f, "multi_az": True, "tasks": max(f["tasks"], 2)}
    small = {**f, "db_class": "db.t4g.small"}
    return [
        ("A", "As planned (the defaults)", estimate(f)),
        ("B", "Planned, but ONE NAT gateway instead of the endpoints (egress to the internet opens)", estimate(f, nat=1, drop_endpoints=True)),
        ("C", "Planned, but TWO NAT gateways (one per AZ) instead of the endpoints", estimate(f, nat=2, drop_endpoints=True)),
        ("D", "Planned, endpoints in ONE AZ only (tasks in the other AZ cross AZs; not what the plan builds)", estimate(f, endpoint_azs=1)),
        ("E", "Planned, RDS Multi-AZ", estimate({**f, "multi_az": True})),
        ("F", "Planned, RDS db.t4g.small", estimate(small)),
        ("G", "High availability: Multi-AZ RDS + 2 tasks", estimate(ha)),
    ]


def markdown(plan: dict) -> str:
    f, sc = facts(plan), scenarios(plan)
    names = list(sc[0][2].lines)
    out = ["| Line | " + " | ".join(s[0] for s in sc) + " |", "|---|" + "---:|" * len(sc)]
    for n in sorted({n for _, _, e in sc for n in e.lines}, key=lambda n: -sc[0][2].lines.get(n, 0)):
        out.append(f"| {n} | " + " | ".join(f"{e.lines.get(n, 0):.2f}" for _, _, e in sc) + " |")
    out.append("| **Total USD / month** | " + " | ".join(f"**{e.total:.2f}**" for _, _, e in sc) + " |")
    legend = "\n".join(f"* **{k}** {d}" for k, d, _ in sc)
    return f"Read from the plan: {json.dumps(f)}\n\n" + "\n".join(out) + "\n\n" + legend


if __name__ == "__main__":
    plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(markdown(plan))
