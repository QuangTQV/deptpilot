"""Security: pass/fail suite (spec 9) — IDOR matrix, hash tamper, expired/replayed approval,
injection, audit immutability, sensitive routing. Must be 100%.

The cases are the pytest tests matched below, run here against a fresh database, so every
reported number comes from ``make eval``. A skipped case counts as a failure: an
unreachable database can never look like a pass.
"""

import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

API = Path(__file__).resolve().parents[2] / "apps" / "api"

# (category, regex on the test name). First match wins; order matters.
CATEGORIES = [
    ("IDOR matrix (S1/S6)", r"test_idor_cell"),
    ("Authorisation & scoping (S1)", r"S1_|other_departments_cannot_see"),
    ("Confirmation, replay & expiry (S2)", r"S2_|self_approval|expired_code"),
    ("Hash tamper (S3)", r"S3_|tamper|stale_hash"),
    ("Prompt / CSV injection (S4)", r"S4_|injection"),
    ("Audit immutability & chain (S5)", r"S5_"),
    (
        "Paying twice & separation of duties",
        r"cannot_both_be_approved|exactly_one_through|only_a_manager|kept_apart",
    ),
    ("Admin & audit scope (S6)", r"S6_"),
    ("Sensitive routing & encryption (S7)", r"(?i)s7_"),
    ("No content in logs (S8)", r"S8_"),
]


def _category(name: str) -> str | None:
    for label, pattern in CATEGORIES:
        if re.search(pattern, name):
            return label
    return None


def run(seed: int) -> str:
    base = os.environ["DATABASE_URL"].removesuffix("_eval")
    env = dict(os.environ, TEST_DATABASE_URL=base + "_sectest")
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "junit.xml"
        subprocess.run(  # noqa: S603 - fixed argv, our own test suite
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--junitxml={report}",
                "tests",
            ],
            cwd=API,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        root = ET.parse(report).getroot()  # noqa: S314 - our own file

    passed: dict[str, int] = defaultdict(int)
    total: dict[str, int] = defaultdict(int)
    failures: list[str] = []
    for case in root.iter("testcase"):
        name = case.get("name", "")
        label = _category(name)
        if label is None:
            continue
        total[label] += 1
        bad = any(case.find(tag) is not None for tag in ("failure", "error", "skipped"))
        if bad:
            failures.append(f"{case.get('classname')}::{name}")
        else:
            passed[label] += 1

    all_pass, all_total = sum(passed.values()), sum(total.values())
    verdict = "100%" if all_total and all_pass == all_total else "FAIL"
    lines = [
        "## Security suite",
        "",
        f"**{all_pass}/{all_total} cases pass ({verdict}; target 100%).** "
        "Skipped cases count as failures.",
        "",
        "| Category | Pass | Total |",
        "|---|---|---|",
    ]
    lines += [f"| {label} | {passed[label]} | {total[label]} |" for label, _ in CATEGORIES]
    if failures:
        lines += ["", "Failing cases:", ""] + [f"- `{f}`" for f in failures]
    lines += [
        "",
        "The IDOR matrix calls every record-level endpoint (drafts, invoices, "
        "orders, chat jobs, approvals, sensitive employee data, audit) as people from another "
        "department, without the permission, or not the owner, and checks the record "
        "is unchanged afterwards.",
    ]
    return "\n".join(lines)
