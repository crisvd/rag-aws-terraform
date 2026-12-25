"""Second opinion: run checkov on the Terraform code and compare with policy/checkov_accepted.json.

Fails when checkov reports a finding that is not in the accepted list (a new problem) or when an accepted finding no
longer appears (the list is stale). Accepted findings are NOT skipped in the scan: they stay visible, each with a reason.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def scan() -> set[tuple[str, str]]:
    out = subprocess.run([sys.executable, "-m", "checkov.main", "-d", str(ROOT / "terraform"), "--framework", "terraform",
                          "--compact", "--quiet", "-o", "json"], capture_output=True, text=True)
    d = json.loads(out.stdout)
    d = d if isinstance(d, dict) else d[0]
    print("checkov:", d["summary"])
    return {(c["check_id"], c["resource"].split("[")[0]) for c in d["results"]["failed_checks"]}


def main() -> int:
    accepted = json.loads((ROOT / "policy" / "checkov_accepted.json").read_text(encoding="utf-8"))
    ok = {(a["check"], a["resource"]) for a in accepted}
    found = scan()
    new, stale = sorted(found - ok), sorted(ok - found)
    for c, r in new:
        print(f"NEW finding, not in the accepted list: {c} {r}")
    for c, r in stale:
        print(f"STALE entry (no longer reported): {c} {r}")
    print(f"{len(found)} distinct findings, {len(ok)} accepted, {len(new)} new, {len(stale)} stale")
    return 1 if new or stale else 0


if __name__ == "__main__":
    sys.exit(main())
