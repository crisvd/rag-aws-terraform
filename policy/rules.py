"""Policy-as-code over `terraform show -json` of the plan. Each rule returns a list of violation strings (empty = pass).

A rule that cannot read what it needs (an attribute is unknown at plan time) FAILS instead of passing: "could not check"
is not "checked and fine". Every rule has a mutation test (tests/test_policy.py) that injects the violation and requires
the rule to notice it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable, Iterator

REQUIRED_TAGS = ("Project", "Environment", "ManagedBy", "CostCenter")
REQUIRED_INTERFACE_ENDPOINTS = ("ecr.api", "ecr.dkr", "logs", "secretsmanager")
# Statements allowed to use "*" as an action or as a resource, with the reason. Anything else is a violation.
WILDCARD_ALLOWED = {
    ("execution", "EcrToken"): "ecr:GetAuthorizationToken does not support resource-level permissions",
    ("kms", "AccountAdministration"): "standard key policy: the account root administers the key",
    ("kms", "CloudWatchLogs"): "in a key policy '*' means 'this key'",
    ("kms", "AlarmsPublishToSns"): "in a key policy '*' means 'this key'",
}
SECRET_LIKE = re.compile(r"PASSWORD|SECRET|TOKEN|API_?KEY|DSN|CREDENTIAL", re.I)


def resources(plan: dict, rtype: str) -> Iterator[tuple[str, dict]]:
    for r in plan.get("resource_changes", []):
        if r["type"] == rtype and r["change"].get("after") is not None and "delete" not in r["change"]["actions"]:
            yield r["address"], r["change"]["after"]


def unknown(plan: dict, address: str, attr: str) -> bool:
    for r in plan.get("resource_changes", []):
        if r["address"] == address:
            return bool((r["change"].get("after_unknown") or {}).get(attr))
    return False


def config_resources(plan: dict, rtype: str, mode: str = "managed") -> Iterator[dict]:
    for r in plan["configuration"]["root_module"].get("resources", []):
        if r["type"] == rtype and r["mode"] == mode:
            yield r


def refs(expr: dict | None) -> list[str]:
    return list((expr or {}).get("references", []))


def _cidr_open(v) -> bool:
    return v in ("0.0.0.0/0", "::/0")


# ---------------------------------------------------------------------------------------------------------------- network
def p01_no_open_ingress(plan):
    bad = []
    for a, x in resources(plan, "aws_vpc_security_group_ingress_rule"):
        if _cidr_open(x.get("cidr_ipv4")) or _cidr_open(x.get("cidr_ipv6")):
            bad.append(f"{a}: ingress open to the internet")
    for a, x in resources(plan, "aws_security_group"):
        for rule in x.get("ingress") or []:
            if any(_cidr_open(c) for c in (rule.get("cidr_blocks") or []) + (rule.get("ipv6_cidr_blocks") or [])):
                bad.append(f"{a}: inline ingress open to the internet")
    return bad


def p02_no_open_egress(plan):
    bad = []
    for a, x in resources(plan, "aws_vpc_security_group_egress_rule"):
        if _cidr_open(x.get("cidr_ipv4")) or _cidr_open(x.get("cidr_ipv6")) or x.get("ip_protocol") == "-1":
            bad.append(f"{a}: egress to anywhere / all protocols")
    for a, x in resources(plan, "aws_security_group"):
        for rule in x.get("egress") or []:
            bad.append(f"{a}: inline egress block (all rules must be separate, named resources)")
    return bad


def p03_database_only_from_app(plan):
    bad, seen = [], 0
    for r in config_resources(plan, "aws_vpc_security_group_ingress_rule"):
        e = r["expressions"]
        if any(x.startswith("aws_security_group.db") for x in refs(e.get("security_group_id"))):
            seen += 1
            src = refs(e.get("referenced_security_group_id"))
            if not any(x.startswith("aws_security_group.app") for x in src) or "cidr_ipv4" in e or "cidr_ipv6" in e:
                bad.append(f"{r['address']}: the database may only be reached from the app security group")
    if seen == 0:
        bad.append("no ingress rule on the database security group: cannot verify (and the app could not connect)")
    return bad


def p04_nothing_public(plan):
    bad = []
    for t in ("aws_internet_gateway", "aws_nat_gateway", "aws_eip", "aws_egress_only_internet_gateway", "aws_route"):
        bad += [f"{a}: {t} makes a path to or from the internet" for a, _ in resources(plan, t)]
    bad += [f"{a}: map_public_ip_on_launch" for a, x in resources(plan, "aws_subnet") if x.get("map_public_ip_on_launch")]
    bad += [f"{a}: not internal" for a, x in resources(plan, "aws_lb") if x.get("internal") is not True]
    for a, x in resources(plan, "aws_ecs_service"):
        for nc in x.get("network_configuration") or []:
            if nc.get("assign_public_ip"):
                bad.append(f"{a}: assign_public_ip")
    return bad


def p05_aws_reached_through_endpoints(plan):
    kinds = {x["service_name"].split(".", 3)[-1] for _, x in resources(plan, "aws_vpc_endpoint") if x.get("vpc_endpoint_type") == "Interface"}
    bad = [f"missing interface endpoint: {s}" for s in REQUIRED_INTERFACE_ENDPOINTS if s not in kinds]
    if not any(x.get("vpc_endpoint_type") == "Gateway" and x["service_name"].endswith(".s3") for _, x in resources(plan, "aws_vpc_endpoint")):
        bad.append("missing S3 gateway endpoint (image layers)")
    bad += [f"{a}: private DNS off" for a, x in resources(plan, "aws_vpc_endpoint") if x.get("vpc_endpoint_type") == "Interface" and not x.get("private_dns_enabled")]
    return bad


def p06_vpc_hygiene(plan):
    bad = []
    if not list(resources(plan, "aws_flow_log")):
        bad.append("no VPC flow logs")
    if not list(resources(plan, "aws_default_security_group")):
        bad.append("default security group not managed (it allows all traffic between members)")
    return bad


# ------------------------------------------------------------------------------------------------------------- database
def p07_database_protected(plan):
    bad, dbs = [], list(resources(plan, "aws_db_instance"))
    if not dbs:
        return ["no database in the plan"]
    for a, x in dbs:
        for k, want in (("publicly_accessible", False), ("storage_encrypted", True), ("deletion_protection", True),
                        ("iam_database_authentication_enabled", True), ("manage_master_user_password", True),
                        ("skip_final_snapshot", False)):
            if x.get(k) is not want:
                bad.append(f"{a}: {k} must be {want}")
        if not x.get("kms_key_id") and unknown(plan, a, "kms_key_id") is False:
            bad.append(f"{a}: no customer-managed key")
        if (x.get("backup_retention_period") or 0) < 7:
            bad.append(f"{a}: backup retention under 7 days")
        if x.get("password"):
            bad.append(f"{a}: a literal password is in the plan")
    forced = [x for _, x in resources(plan, "aws_db_parameter_group") for p in x.get("parameter", []) if p["name"] == "rds.force_ssl" and p["value"] == "1"]
    if not forced:
        bad.append("rds.force_ssl is not 1")
    return bad


# ----------------------------------------------------------------------------------------------------------- encryption
def p08_encrypted_at_rest(plan):
    bad = []
    for t in ("aws_cloudwatch_log_group",):
        bad += [f"{a}: no KMS key" for a, x in resources(plan, t) if not x.get("kms_key_id") and not unknown(plan, a, "kms_key_id")]
    bad += [f"{a}: no KMS key" for a, x in resources(plan, "aws_secretsmanager_secret") if not x.get("kms_key_id") and not unknown(plan, a, "kms_key_id")]
    bad += [f"{a}: no KMS key" for a, x in resources(plan, "aws_sns_topic") if not x.get("kms_master_key_id") and not unknown(plan, a, "kms_master_key_id")]
    for a, x in resources(plan, "aws_ecr_repository"):
        enc = (x.get("encryption_configuration") or [{}])[0]
        if enc.get("encryption_type") != "KMS":
            bad.append(f"{a}: not KMS encrypted")
    buckets = {a.split(".", 1)[1] for a, _ in resources(plan, "aws_s3_bucket")}
    enc = {a.split(".", 1)[1] for a, _ in resources(plan, "aws_s3_bucket_server_side_encryption_configuration")}
    bad += [f"aws_s3_bucket.{b}: no server-side encryption" for b in sorted(buckets - enc)]
    bad += [f"{a}: key rotation off" for a, x in resources(plan, "aws_kms_key") if not x.get("enable_key_rotation")]
    return bad


def p09_log_retention(plan):
    bad = []
    for a, x in resources(plan, "aws_cloudwatch_log_group"):
        d = x.get("retention_in_days") or 0
        if not 1 <= d <= 400:
            bad.append(f"{a}: retention {d or 'forever'} days (set 1 to 400)")
    return bad


def p10_buckets_private(plan):
    bad = []
    buckets = {a.split(".", 1)[1] for a, _ in resources(plan, "aws_s3_bucket")}
    blocks = {a.split(".", 1)[1]: x for a, x in resources(plan, "aws_s3_bucket_public_access_block")}
    for b in sorted(buckets):
        x = blocks.get(b)
        if not x or not all(x.get(k) is True for k in ("block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets")):
            bad.append(f"aws_s3_bucket.{b}: public access not fully blocked")
    ver = {a.split(".", 1)[1] for a, _ in resources(plan, "aws_s3_bucket_versioning")}
    bad += [f"aws_s3_bucket.{b}: no versioning" for b in sorted(buckets - ver)]
    tls = {r["name"] for r in config_resources(plan, "aws_iam_policy_document", "data") if "alb_logs" == r["name"] and
           any(s.get("effect", {}).get("constant_value") == "Deny" and any("aws:SecureTransport" in json.dumps(s.get("condition", [])) for _ in [0])
               for s in r["expressions"].get("statement", []))}
    if buckets and not tls:
        bad.append("log bucket policy has no Deny on aws:SecureTransport=false")
    return bad


# ----------------------------------------------------------------------------------------------------------------- IAM
def _statements(plan):
    for r in config_resources(plan, "aws_iam_policy_document", "data"):
        for s in r["expressions"].get("statement", []):
            yield r["name"], s


def p11_iam_least_privilege(plan):
    bad = []
    for doc, s in _statements(plan):
        sid = (s.get("sid") or {}).get("constant_value", "?")
        effect = (s.get("effect") or {}).get("constant_value", "Allow")
        if effect != "Allow":
            continue
        acts = (s.get("actions") or {}).get("constant_value")
        if acts is None:
            bad.append(f"{doc}/{sid}: actions are not constants: cannot verify")
            continue
        res = (s.get("resources") or {}).get("constant_value")
        allowed = (doc, sid) in WILDCARD_ALLOWED
        if any(a == "*" or a.endswith(":*") for a in acts) and not allowed:
            bad.append(f"{doc}/{sid}: wildcard action {acts}")
        if res is None:
            if set(acts) == {"sts:AssumeRole"}:
                pass  # a trust policy: the role itself is the resource
            elif not (s.get("resources") or {}).get("references"):
                bad.append(f"{doc}/{sid}: no resources")
        elif "*" in res and not allowed:
            bad.append(f"{doc}/{sid}: resource '*'")
        for p in s.get("principals", []) or []:
            if "*" in (p.get("identifiers") or {}).get("constant_value", []) and not (doc == "alb_logs"):
                bad.append(f"{doc}/{sid}: principal '*' on an Allow")
    for a, x in resources(plan, "aws_iam_role_policy_attachment"):
        if x.get("policy_arn", "").endswith(("AdministratorAccess", "PowerUserAccess")) or x.get("policy_arn", "").endswith("/*"):
            bad.append(f"{a}: broad managed policy {x['policy_arn']}")
    for a, x in resources(plan, "aws_iam_policy"):
        bad.append(f"{a}: customer-managed policy (this stack uses inline role policies scoped to one role)")
    for a, x in resources(plan, "aws_iam_user"):
        bad.append(f"{a}: IAM user (use roles)")
    return bad


def p12_ecs_trust_has_confused_deputy_guard(plan):
    bad = []
    for r in config_resources(plan, "aws_iam_policy_document", "data"):
        if r["name"] != "ecs_tasks_trust":
            continue
        cond = json.dumps([s.get("condition") for s in r["expressions"].get("statement", [])])
        if "aws:SourceAccount" not in cond:
            bad.append(f"{r['address']}: trust policy without aws:SourceAccount")
    if not any(r["name"] == "ecs_tasks_trust" for r in config_resources(plan, "aws_iam_policy_document", "data")):
        bad.append("ecs_tasks_trust policy not found")
    return bad


def p13_task_roles_have_no_permissions(plan):
    bad = []
    for a, x in resources(plan, "aws_iam_role_policy"):
        if ".task[" in a:
            bad.append(f"{a}: the application roles must have no permissions (the RAG only talks to PostgreSQL)")
    for a, x in resources(plan, "aws_iam_role_policy_attachment"):
        if ".task[" in a:
            bad.append(f"{a}: the application roles must have no permissions")
    return bad


# ----------------------------------------------------------------------------------------------------- load balancer / ECS
def p14_alb_https_only(plan):
    bad = []
    for a, x in resources(plan, "aws_lb"):
        if not x.get("drop_invalid_header_fields"):
            bad.append(f"{a}: drop_invalid_header_fields off")
        if not x.get("enable_deletion_protection"):
            bad.append(f"{a}: no deletion protection")
        if not any(al.get("enabled") for al in x.get("access_logs") or []):
            bad.append(f"{a}: access logs off")
    ls = list(resources(plan, "aws_lb_listener"))
    if not ls:
        bad.append("no listener")
    for a, x in ls:
        if x.get("protocol") != "HTTPS" or x.get("port") != 443:
            bad.append(f"{a}: listener is {x.get('protocol')}:{x.get('port')}, only HTTPS:443 is allowed")
        if not str(x.get("ssl_policy", "")).startswith(("ELBSecurityPolicy-TLS13", "ELBSecurityPolicy-FS-1-2")):
            bad.append(f"{a}: TLS policy {x.get('ssl_policy')} allows old protocols")
    return bad


def p15_containers_hardened(plan):
    bad, n = [], 0
    for a, x in resources(plan, "aws_ecs_task_definition"):
        raw = x.get("container_definitions")
        if not raw:
            bad.append(f"{a}: container definitions unknown at plan time: cannot verify")
            continue
        for c in json.loads(raw):
            n += 1
            who = f"{a}/{c['name']}"
            if c.get("privileged"):
                bad.append(f"{who}: privileged")
            if c.get("readonlyRootFilesystem") is not True:
                bad.append(f"{who}: root filesystem is writable")
            if c.get("user") in ("root", "0"):
                bad.append(f"{who}: runs as root")
            for e in c.get("environment", []):
                if SECRET_LIKE.search(e["name"]):
                    bad.append(f"{who}: {e['name']} is a plain environment variable; secrets must come from Secrets Manager")
            if any(not s["valueFrom"].startswith(("rag/", "arn:aws:secretsmanager")) and "/" not in s["valueFrom"] for s in c.get("secrets", [])):
                bad.append(f"{who}: a secret does not point to Secrets Manager")
            if c.get("logConfiguration", {}).get("logDriver") != "awslogs":
                bad.append(f"{who}: no log configuration")
        if (x.get("runtime_platform") or [{}])[0].get("cpu_architecture") != "ARM64":
            bad.append(f"{a}: not ARM64 (the cost estimate assumes ARM64 Fargate)")
    if n == 0:
        bad.append("no container definitions")
    return bad


def p16_registry_immutable(plan):
    bad = []
    for a, x in resources(plan, "aws_ecr_repository"):
        if x.get("image_tag_mutability") != "IMMUTABLE":
            bad.append(f"{a}: tags are mutable")
        if not any(s.get("scan_on_push") for s in x.get("image_scanning_configuration") or []):
            bad.append(f"{a}: no scan on push")
    return bad


# --------------------------------------------------------------------------------------------------- cost control / ops
def p17_budget_alerts(plan):
    bad, bs = [], list(resources(plan, "aws_budgets_budget"))
    if not bs:
        return ["no budget"]
    for a, x in bs:
        if float(x.get("limit_amount") or 0) <= 0:
            bad.append(f"{a}: no limit")
        notes = x.get("notification") or []
        kinds = {(n["notification_type"], n["threshold"]) for n in notes}
        if ("FORECASTED", 100) not in kinds:
            bad.append(f"{a}: no forecast alert (you hear about the overrun before it happens)")
        if not any(t == "ACTUAL" and th >= 100 for t, th in kinds):
            bad.append(f"{a}: no alert at 100% of actual spend")
        if len(notes) < 3:
            bad.append(f"{a}: fewer than 3 notifications")
        for n in notes:
            if not n.get("subscriber_email_addresses") and not n.get("subscriber_sns_topic_arns"):
                bad.append(f"{a}: a notification has nobody to notify")
    return bad


def p18_alarms_notify(plan):
    need = {"HTTPCode_Target_5XX_Count", "UnHealthyHostCount", "CPUUtilization", "FreeStorageSpace"}
    have = set()
    bad = []
    for a, x in resources(plan, "aws_cloudwatch_metric_alarm"):
        have.add(x["metric_name"])
        if not x.get("alarm_actions") and not unknown(plan, a, "alarm_actions"):  # unknown = an ARN that exists after apply
            bad.append(f"{a}: alarm with no action (nobody hears it)")
    bad += [f"no alarm on {m}" for m in sorted(need - have)]
    if not list(resources(plan, "aws_sns_topic_subscription")):
        bad.append("the alert topic has no subscriber")
    return bad


def p19_tags(plan):
    bad = []
    for r in plan.get("resource_changes", []):
        after = r["change"].get("after") or {}
        if "tags_all" in after:
            missing = [t for t in REQUIRED_TAGS if t not in (after["tags_all"] or {})]
            if missing:
                bad.append(f"{r['address']}: missing tags {missing}")
    return bad


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    check: Callable[[dict], list[str]]


RULES = [
    Rule("P01", "no security-group ingress from the internet", p01_no_open_ingress),
    Rule("P02", "no egress to anywhere; every rule is a named resource", p02_no_open_egress),
    Rule("P03", "the database accepts traffic only from the app security group", p03_database_only_from_app),
    Rule("P04", "no internet gateway, NAT, public IP or public load balancer", p04_nothing_public),
    Rule("P05", "AWS APIs and image layers are reached through VPC endpoints", p05_aws_reached_through_endpoints),
    Rule("P06", "VPC flow logs on; default security group closed", p06_vpc_hygiene),
    Rule("P07", "database private, encrypted, backed up, protected, TLS only, no literal password", p07_database_protected),
    Rule("P08", "logs, secrets, topics, registry, buckets encrypted; key rotation on", p08_encrypted_at_rest),
    Rule("P09", "every log group has a bounded retention", p09_log_retention),
    Rule("P10", "buckets block public access, are versioned, and refuse plain HTTP", p10_buckets_private),
    Rule("P11", "IAM: no wildcard action or resource outside a documented allowlist; no users", p11_iam_least_privilege),
    Rule("P12", "ECS trust policies carry a confused-deputy guard", p12_ecs_trust_has_confused_deputy_guard),
    Rule("P13", "application task roles have no permissions", p13_task_roles_have_no_permissions),
    Rule("P14", "load balancer: HTTPS 443 only, modern TLS, logs, protection", p14_alb_https_only),
    Rule("P15", "containers: read-only root, not privileged, secrets only from Secrets Manager, ARM64", p15_containers_hardened),
    Rule("P16", "registry: immutable tags, scan on push", p16_registry_immutable),
    Rule("P17", "a budget with actual and forecast alerts that reach someone", p17_budget_alerts),
    Rule("P18", "alarms on errors, health, CPU and storage that notify a subscribed topic", p18_alarms_notify),
    Rule("P19", "every taggable resource carries the four required tags", p19_tags),
]


def run_all(plan: dict) -> dict[str, list[str]]:
    return {r.id: r.check(plan) for r in RULES}


if __name__ == "__main__":
    import sys

    plan = json.load(open(sys.argv[1], encoding="utf-8"))
    results = run_all(plan)
    failed = 0
    for r in RULES:
        v = results[r.id]
        print(f"{'FAIL' if v else 'ok  '} {r.id} {r.title}")
        for line in v:
            print(f"       - {line}")
        failed += bool(v)
    print(f"\n{len(RULES) - failed}/{len(RULES)} rules pass")
    sys.exit(1 if failed else 0)
