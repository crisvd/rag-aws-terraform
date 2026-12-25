"""Policy tests. Two kinds:

  baseline  the real plan (tests/fixtures/plan.json, or PLAN_JSON=<file> from a fresh `terraform show -json`) passes every rule
  mutation  for each rule, inject the violation into a copy of the plan and require THAT rule to report it. A rule that never
            fails proves nothing; these tests are the evidence that each one can.
"""
from __future__ import annotations

import copy
import json
import os
import unittest
from pathlib import Path

from policy.rules import RULES, run_all

ROOT = Path(__file__).resolve().parent
PLAN_PATH = Path(os.environ.get("PLAN_JSON", ROOT / "fixtures" / "plan.json"))
PLAN = json.loads(PLAN_PATH.read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------------------------ plan editing helpers
def rc(plan, rtype, address=None):
    for r in plan["resource_changes"]:
        if r["type"] == rtype and (address is None or r["address"] == address):
            return r
    raise KeyError(f"{rtype} {address}")


def after(plan, rtype, address=None):
    return rc(plan, rtype, address)["change"]["after"]


def remove(plan, rtype, address=None):
    r = rc(plan, rtype, address)
    plan["resource_changes"].remove(r)


def add(plan, rtype, name, attrs):
    plan["resource_changes"].append({"address": f"{rtype}.{name}", "type": rtype, "name": name,
                                     "change": {"actions": ["create"], "after": attrs, "after_unknown": {}}})


def cfg(plan, rtype, name, mode="managed"):
    for r in plan["configuration"]["root_module"]["resources"]:
        if r["type"] == rtype and r["name"] == name and r["mode"] == mode:
            return r
    raise KeyError(f"{rtype}.{name}")


def set_containers(plan, family, fn):
    x = after(plan, "aws_ecs_task_definition", f"aws_ecs_task_definition.{family}")
    cs = json.loads(x["container_definitions"])
    fn(cs)
    x["container_definitions"] = json.dumps(cs)


def statements(plan, doc):
    return cfg(plan, "aws_iam_policy_document", doc, "data")["expressions"]["statement"]


# --------------------------------------------------------------------------------------------------------------- mutations
def m_alb_open(p):
    after(p, "aws_vpc_security_group_ingress_rule", "aws_vpc_security_group_ingress_rule.alb_from_clients[\"10.0.0.0/8\"]")["cidr_ipv4"] = "0.0.0.0/0"


def m_db_open(p):
    add(p, "aws_vpc_security_group_ingress_rule", "evil", {"cidr_ipv4": None, "cidr_ipv6": "::/0", "from_port": 5432, "to_port": 5432, "ip_protocol": "tcp"})


def m_inline_ingress(p):
    add(p, "aws_security_group", "inline", {"ingress": [{"cidr_blocks": ["0.0.0.0/0"], "ipv6_cidr_blocks": []}], "egress": []})


def m_egress_any(p):
    add(p, "aws_vpc_security_group_egress_rule", "evil", {"cidr_ipv4": "0.0.0.0/0", "ip_protocol": "tcp"})


def m_egress_allproto(p):
    after(p, "aws_vpc_security_group_egress_rule", "aws_vpc_security_group_egress_rule.app_to_db")["ip_protocol"] = "-1"


def m_inline_egress(p):
    add(p, "aws_security_group", "inline2", {"ingress": [], "egress": [{"cidr_blocks": ["10.0.0.0/8"]}]})


def m_db_from_cidr(p):
    e = cfg(p, "aws_vpc_security_group_ingress_rule", "db_from_app")["expressions"]
    e.pop("referenced_security_group_id"); e["cidr_ipv4"] = {"constant_value": "10.0.0.0/8"}


def m_db_from_alb(p):
    e = cfg(p, "aws_vpc_security_group_ingress_rule", "db_from_app")["expressions"]
    e["referenced_security_group_id"] = {"references": ["aws_security_group.alb.id", "aws_security_group.alb"]}


def m_igw(p):
    add(p, "aws_internet_gateway", "igw", {})


def m_nat(p):
    add(p, "aws_nat_gateway", "nat", {})


def m_public_lb(p):
    after(p, "aws_lb")["internal"] = False


def m_public_ip(p):
    after(p, "aws_ecs_service")["network_configuration"][0]["assign_public_ip"] = True


def m_public_subnet(p):
    after(p, "aws_subnet", "aws_subnet.private[0]")["map_public_ip_on_launch"] = True


def m_no_dkr(p):
    remove(p, "aws_vpc_endpoint", 'aws_vpc_endpoint.interface["ecr.dkr"]')


def m_no_s3(p):
    remove(p, "aws_vpc_endpoint", "aws_vpc_endpoint.s3")


def m_no_private_dns(p):
    after(p, "aws_vpc_endpoint", 'aws_vpc_endpoint.interface["logs"]')["private_dns_enabled"] = False


def m_no_flow(p):
    remove(p, "aws_flow_log")


def m_default_sg(p):
    remove(p, "aws_default_security_group")


def m_db_public(p):
    after(p, "aws_db_instance")["publicly_accessible"] = True


def m_db_plain(p):
    after(p, "aws_db_instance")["storage_encrypted"] = False


def m_db_nossl(p):
    after(p, "aws_db_parameter_group")["parameter"] = [q for q in after(p, "aws_db_parameter_group")["parameter"] if q["name"] != "rds.force_ssl"]


def m_db_password(p):
    after(p, "aws_db_instance")["password"] = "hunter2"


def m_db_backup(p):
    after(p, "aws_db_instance")["backup_retention_period"] = 1


def m_db_noprotect(p):
    after(p, "aws_db_instance")["deletion_protection"] = False


def m_log_nokms(p):
    after(p, "aws_cloudwatch_log_group", 'aws_cloudwatch_log_group.app["api"]')["kms_key_id"] = None
    rc(p, "aws_cloudwatch_log_group", 'aws_cloudwatch_log_group.app["api"]')["change"]["after_unknown"] = {}


def m_secret_nokms(p):
    r = rc(p, "aws_secretsmanager_secret")
    r["change"]["after"]["kms_key_id"] = None; r["change"]["after_unknown"] = {}


def m_no_rotation(p):
    after(p, "aws_kms_key")["enable_key_rotation"] = False


def m_ecr_aes(p):
    after(p, "aws_ecr_repository")["encryption_configuration"] = [{"encryption_type": "AES256"}]


def m_bucket_noenc(p):
    remove(p, "aws_s3_bucket_server_side_encryption_configuration")


def m_sns_nokms(p):
    r = rc(p, "aws_sns_topic"); r["change"]["after"]["kms_master_key_id"] = None; r["change"]["after_unknown"] = {}


def m_log_forever(p):
    after(p, "aws_cloudwatch_log_group", "aws_cloudwatch_log_group.flow")["retention_in_days"] = 0


def m_bucket_public(p):
    after(p, "aws_s3_bucket_public_access_block")["block_public_policy"] = False


def m_bucket_noversion(p):
    remove(p, "aws_s3_bucket_versioning")


def m_bucket_notls(p):
    d = cfg(p, "aws_iam_policy_document", "alb_logs", "data")["expressions"]
    d["statement"] = [s for s in d["statement"] if (s.get("effect") or {}).get("constant_value") != "Deny"]


def m_iam_star_action(p):
    statements(p, "execution")[1]["actions"] = {"constant_value": ["ecr:*"]}


def m_iam_star_resource(p):
    statements(p, "execution")[2]["resources"] = {"constant_value": ["*"]}


def m_iam_star_all(p):
    statements(p, "execution")[3]["actions"] = {"constant_value": ["*"]}


def m_iam_user(p):
    add(p, "aws_iam_user", "bob", {})


def m_iam_admin(p):
    add(p, "aws_iam_role_policy_attachment", "admin", {"policy_arn": "arn:aws:iam::aws:policy/AdministratorAccess"})


def m_iam_new_exception(p):  # an unreviewed "*" with a sid that is not on the allowlist
    statements(p, "flow")[0]["actions"] = {"constant_value": ["logs:*"]}


def m_trust_noguard(p):
    for s in statements(p, "ecs_tasks_trust"):
        s.pop("condition", None)


def m_task_policy(p):
    add(p, "aws_iam_role_policy", 'task["api"]', {"policy": "{}"})
    p["resource_changes"][-1]["address"] = 'aws_iam_role_policy.task["api"]'


def m_http_listener(p):
    x = after(p, "aws_lb_listener"); x["protocol"] = "HTTP"; x["port"] = 80


def m_old_tls(p):
    after(p, "aws_lb_listener")["ssl_policy"] = "ELBSecurityPolicy-2016-08"


def m_alb_nologs(p):
    after(p, "aws_lb")["access_logs"][0]["enabled"] = False


def m_alb_headers(p):
    after(p, "aws_lb")["drop_invalid_header_fields"] = False


def m_c_writable(p):
    set_containers(p, "api", lambda cs: cs[0].__setitem__("readonlyRootFilesystem", False))


def m_c_privileged(p):
    set_containers(p, "api", lambda cs: cs[0].__setitem__("privileged", True))


def m_c_plain_secret(p):
    set_containers(p, "ingest", lambda cs: cs[0]["environment"].append({"name": "RAGH_DB_PASSWORD", "value": "x"}))


def m_c_root(p):
    set_containers(p, "api", lambda cs: cs[0].__setitem__("user", "root"))


def m_c_x86(p):
    after(p, "aws_ecs_task_definition", "aws_ecs_task_definition.api")["runtime_platform"][0]["cpu_architecture"] = "X86_64"


def m_c_unknown(p):
    after(p, "aws_ecs_task_definition", "aws_ecs_task_definition.api")["container_definitions"] = None


def m_ecr_mutable(p):
    after(p, "aws_ecr_repository")["image_tag_mutability"] = "MUTABLE"


def m_ecr_noscan(p):
    after(p, "aws_ecr_repository")["image_scanning_configuration"] = [{"scan_on_push": False}]


def m_no_budget(p):
    remove(p, "aws_budgets_budget")


def m_no_forecast(p):
    x = after(p, "aws_budgets_budget"); x["notification"] = [n for n in x["notification"] if n["notification_type"] != "FORECASTED"]


def m_budget_nobody(p):
    for n in after(p, "aws_budgets_budget")["notification"]:
        n["subscriber_email_addresses"] = []


def m_budget_zero(p):
    after(p, "aws_budgets_budget")["limit_amount"] = "0"


def m_no_storage_alarm(p):
    remove(p, "aws_cloudwatch_metric_alarm", "aws_cloudwatch_metric_alarm.rds_storage")


def m_alarm_silent(p):
    r = rc(p, "aws_cloudwatch_metric_alarm", "aws_cloudwatch_metric_alarm.alb_5xx")
    r["change"]["after"]["alarm_actions"] = []; r["change"]["after_unknown"] = {}


def m_no_subscriber(p):
    remove(p, "aws_sns_topic_subscription")


def m_missing_tag(p):
    after(p, "aws_vpc", "aws_vpc.main")["tags_all"].pop("CostCenter")


MUTATIONS = {
    "P01": [m_alb_open, m_db_open, m_inline_ingress],
    "P02": [m_egress_any, m_egress_allproto, m_inline_egress],
    "P03": [m_db_from_cidr, m_db_from_alb],
    "P04": [m_igw, m_nat, m_public_lb, m_public_ip, m_public_subnet],
    "P05": [m_no_dkr, m_no_s3, m_no_private_dns],
    "P06": [m_no_flow, m_default_sg],
    "P07": [m_db_public, m_db_plain, m_db_nossl, m_db_password, m_db_backup, m_db_noprotect],
    "P08": [m_log_nokms, m_secret_nokms, m_no_rotation, m_ecr_aes, m_bucket_noenc, m_sns_nokms],
    "P09": [m_log_forever],
    "P10": [m_bucket_public, m_bucket_noversion, m_bucket_notls],
    "P11": [m_iam_star_action, m_iam_star_resource, m_iam_star_all, m_iam_user, m_iam_admin, m_iam_new_exception],
    "P12": [m_trust_noguard],
    "P13": [m_task_policy],
    "P14": [m_http_listener, m_old_tls, m_alb_nologs, m_alb_headers],
    "P15": [m_c_writable, m_c_privileged, m_c_plain_secret, m_c_root, m_c_x86, m_c_unknown],
    "P16": [m_ecr_mutable, m_ecr_noscan],
    "P17": [m_no_budget, m_no_forecast, m_budget_nobody, m_budget_zero],
    "P18": [m_no_storage_alarm, m_alarm_silent, m_no_subscriber],
    "P19": [m_missing_tag],
}


class Baseline(unittest.TestCase):
    def test_the_real_plan_passes_every_rule(self):
        failed = {k: v for k, v in run_all(PLAN).items() if v}
        self.assertEqual(failed, {}, json.dumps(failed, indent=2))

    def test_every_rule_has_a_mutation(self):
        self.assertEqual(sorted(MUTATIONS), sorted(r.id for r in RULES))
        self.assertTrue(all(MUTATIONS.values()))

    def test_plan_is_big_enough_to_mean_something(self):
        creates = [r for r in PLAN["resource_changes"] if r["change"]["actions"] == ["create"]]
        self.assertGreaterEqual(len(creates), 60)


class Mutations(unittest.TestCase):
    def test_each_rule_notices_each_violation(self):
        rules = {r.id: r for r in RULES}
        for rid, fns in MUTATIONS.items():
            for fn in fns:
                with self.subTest(rule=rid, mutation=fn.__name__):
                    p = copy.deepcopy(PLAN)
                    fn(p)
                    self.assertTrue(rules[rid].check(p), f"{rid} did not notice {fn.__name__}")

    def test_a_mutation_does_not_break_unrelated_rules_only_by_accident(self):
        # sanity: the rules are independent enough that an unrelated mutation leaves most of them alone
        p = copy.deepcopy(PLAN)
        m_missing_tag(p)
        res = run_all(p)
        self.assertEqual([k for k, v in res.items() if v], ["P19"])


if __name__ == "__main__":
    unittest.main()
