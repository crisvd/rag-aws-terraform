"""Plan offline (fake credentials, no AWS account) and refresh tests/fixtures/plan.json.

    python scripts/refresh_fixture.py [--terraform <path to terraform>] [--check]

--check does not write: it fails if the committed fixture is not what the current Terraform code plans.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TF_DIR = ROOT / "terraform"
FIXTURE = ROOT / "tests" / "fixtures" / "plan.json"
KEEP = {"format_version", "terraform_version", "resource_changes", "configuration"}


def plan_json(tf: str) -> dict:
    env = {**os.environ, "AWS_ACCESS_KEY_ID": "AKIAFAKEFAKEFAKEFAKE", "AWS_SECRET_ACCESS_KEY": "fake" * 10,
           "AWS_EC2_METADATA_DISABLED": "true", "TF_IN_AUTOMATION": "1"}
    run = lambda *a: subprocess.run([tf, *a], cwd=TF_DIR, env=env, check=True, capture_output=True, text=True)
    run("init", "-backend=false", "-input=false")
    run("plan", "-var-file=offline.tfvars", "-out=plan.tfplan", "-input=false")
    raw = json.loads(run("show", "-json", "plan.tfplan").stdout)
    p = {k: v for k, v in raw.items() if k in KEEP}
    for r in p["resource_changes"]:
        for k in ("before", "before_sensitive", "after_sensitive"):
            r["change"].pop(k, None)
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--terraform", default="terraform")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    p = plan_json(a.terraform)
    text = json.dumps(p, indent=1, sort_keys=True)
    if a.check:
        old = json.loads(FIXTURE.read_text(encoding="utf-8"))
        same = json.dumps(old, indent=1, sort_keys=True) == text
        print("fixture is up to date" if same else "fixture is STALE: run scripts/refresh_fixture.py")
        return 0 if same else 1
    FIXTURE.write_text(text, encoding="utf-8")
    n = sum(1 for r in p["resource_changes"] if r["change"]["actions"] == ["create"])
    print(f"wrote {FIXTURE.relative_to(ROOT)}: {n} resources to create")
    return 0


if __name__ == "__main__":
    sys.exit(main())
