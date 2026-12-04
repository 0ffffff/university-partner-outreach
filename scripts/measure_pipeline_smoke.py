#!/usr/bin/env python3
"""Smoke-measure the deterministic pipeline (no full agent run).

Reports proxy metrics: script exit codes, harvest counts, email candidate
counts, SMTP spotcheck verdict (or skipped), wall time. Use this before/after
skill changes; full agent bakeoffs still need runner token logs when available.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PER_COMPANY = ROOT / "skills" / "university-partner-outreach" / "scripts"
CAMPAIGN = ROOT / "skills" / "university-partner-outreach-campaign" / "scripts"


def run(cmd: list[str], env: dict | None = None) -> dict:
    t0 = time.time()
    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return {
        "cmd": cmd,
        "exit": proc.returncode,
        "seconds": round(time.time() - t0, 3),
        "stdout": proc.stdout[-2000:],
        "stderr": proc.stderr[-1000:],
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--company", default="ExampleCo")
    p.add_argument("--domain", default="example.com")
    p.add_argument("--org", default="https://org.example student organization")
    p.add_argument(
        "--smtp",
        action="store_true",
        help="Enable live SMTP probes (default: OUTREACH_SMTP_ENABLED=0)",
    )
    p.add_argument("-o", "--output", type=Path, default=Path(".bakeoff-tokens/pipeline-smoke.json"))
    args = p.parse_args()

    import os

    env = os.environ.copy()
    env["OUTREACH_SMTP_ENABLED"] = "1" if args.smtp else "0"

    results: dict = {
        "company": args.company,
        "domain": args.domain,
        "smtp_enabled": args.smtp,
        "steps": [],
        "proxy_targets": {
            "note": "Full agent token bakeoff still requires runner metering; this smoke validates scripts + counts.",
            "success_criteria_phase12": "≥5× fewer agent web searches vs baseline when skill loop is followed",
            "stretch": "<200k billed tokens per company when measurable",
        },
    }

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        env["OUTREACH_ENTITIES_PATH"] = str(td_path / "entities.json")
        env["OUTREACH_REGISTRY_PATH"] = str(td_path / "registry.json")
        candidates = td_path / "candidates.jsonl"
        filtered = td_path / "filtered.jsonl"
        keepers = td_path / "keepers.csv"
        applied = td_path / "applied.csv"
        serp = td_path / "serp.jsonl"

        steps = [
            (
                "harvest_company_site",
                [
                    sys.executable,
                    str(PER_COMPANY / "harvest_company_site.py"),
                    "--domain",
                    args.domain,
                    "--company",
                    args.company,
                    "--max-pages",
                    "12",
                    "-o",
                    str(candidates),
                ],
            ),
            (
                "filter_candidates",
                [
                    sys.executable,
                    str(PER_COMPANY / "filter_candidates.py"),
                    "--in",
                    str(candidates),
                    "--title-pack",
                    "Director,Manager,VP,Partner,Alliance,University,Campus,Head,Chief,President",
                    "-o",
                    str(filtered),
                ],
            ),
            (
                "harvest_serp_dry",
                [
                    sys.executable,
                    str(PER_COMPANY / "harvest_serp_batch.py"),
                    "--company",
                    args.company,
                    "--domain",
                    args.domain,
                    "--dry-run",
                    "--max-queries",
                    "30",
                    "-o",
                    str(serp),
                ],
            ),
            (
                "email_candidates",
                [
                    sys.executable,
                    str(PER_COMPANY / "email_candidates.py"),
                    "--first",
                    "Jane",
                    "--last",
                    "Doe",
                    "--domain",
                    args.domain,
                ],
            ),
            (
                "email_mx",
                [
                    sys.executable,
                    str(PER_COMPANY / "email_mx.py"),
                    "--domain",
                    args.domain,
                ]
                + ([] if args.smtp else ["--skip-catch-all"]),
            ),
            (
                "resolve_entity_company",
                [
                    sys.executable,
                    str(CAMPAIGN / "resolve_entity.py"),
                    "company",
                    "--name",
                    args.company,
                    "--domain",
                    args.domain,
                ],
            ),
            (
                "resolve_entity_org",
                [
                    sys.executable,
                    str(CAMPAIGN / "resolve_entity.py"),
                    "org",
                    "--text",
                    args.org,
                ],
            ),
        ]

        for name, cmd in steps:
            r = run(cmd, env=env)
            r["name"] = name
            results["steps"].append(r)

        # Build tiny keepers CSV from filtered harvest (or synthetic)
        rows = []
        if filtered.is_file():
            for line in filtered.read_text(encoding="utf-8").splitlines()[:5]:
                if not line.strip():
                    continue
                obj = json.loads(line)
                rows.append(
                    {
                        "First Name": obj.get("first_name", "Test"),
                        "Last Name": obj.get("last_name", "User"),
                        "Title": obj.get("title", "Director"),
                        "Company Name": args.company,
                    }
                )
        if not rows:
            rows = [
                {
                    "First Name": "Jane",
                    "Last Name": "Doe",
                    "Title": "Director of Partnerships",
                    "Company Name": args.company,
                }
            ]
        with keepers.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(
                f, fieldnames=["First Name", "Last Name", "Title", "Company Name"]
            )
            w.writeheader()
            w.writerows(rows)

        apply_r = run(
            [
                sys.executable,
                str(PER_COMPANY / "apply_emails.py"),
                "--in",
                str(keepers),
                "--domain",
                args.domain,
                "--pattern",
                "first.last",
                "-o",
                str(applied),
            ],
            env=env,
        )
        apply_r["name"] = "apply_emails"
        results["steps"].append(apply_r)

        if args.smtp:
            smtp_r = run(
                [
                    sys.executable,
                    str(PER_COMPANY / "email_verify.py"),
                    "spotcheck",
                    "--domain",
                    args.domain,
                    "--pattern",
                    "first.last",
                    "--csv",
                    str(applied),
                    "--sample-size",
                    "3",
                    "--seed",
                    "1",
                ],
                env=env,
            )
            smtp_r["name"] = "email_verify_spotcheck"
            results["steps"].append(smtp_r)

        cand_count = sum(1 for _ in candidates.open()) if candidates.is_file() else 0
        filt_count = sum(1 for _ in filtered.open()) if filtered.is_file() else 0
        results["counts"] = {
            "harvest_candidates": cand_count,
            "filtered_candidates": filt_count,
            "keepers_for_email": len(rows),
            "applied_rows": sum(1 for _ in applied.open()) - 1 if applied.is_file() else 0,
        }

        # Stable org-id registry: hash-only record, then migrate/record with id,
        # then reworded filter still skips; without id, reword does not skip.
        org_a = "Example University student org — career workshops and employer outreach"
        org_b = "Student organization at Example University running career workshops"
        org_id = "my-org-smoke"
        reg = str(CAMPAIGN / "company_registry.py")
        record_hash = run(
            [
                sys.executable,
                reg,
                "record",
                "--org",
                org_a,
                "--company",
                args.company,
                "--domain",
                args.domain,
                "--run-id",
                "smoke-hash",
                "--status",
                "successful",
                "--rows",
                "1",
            ],
            env=env,
        )
        record_hash["name"] = "registry_record_hash"
        results["steps"].append(record_hash)

        filter_reword_no_id = run(
            [
                sys.executable,
                reg,
                "filter",
                "--org",
                org_b,
                args.company,
            ],
            env=env,
        )
        filter_reword_no_id["name"] = "registry_filter_reword_no_id"
        results["steps"].append(filter_reword_no_id)

        migrate = run(
            [
                sys.executable,
                reg,
                "migrate-org",
                "--to-id",
                org_id,
                "--from-org",
                org_a,
            ],
            env=env,
        )
        migrate["name"] = "registry_migrate_org"
        results["steps"].append(migrate)

        filter_reword_with_id = run(
            [
                sys.executable,
                reg,
                "filter",
                "--org",
                org_b,
                "--org-id",
                org_id,
                args.company,
            ],
            env=env,
        )
        filter_reword_with_id["name"] = "registry_filter_reword_with_id"
        results["steps"].append(filter_reword_with_id)

        listed_without_id = args.company in (
            (filter_reword_no_id.get("stdout") or "").splitlines()
        )
        skipped_with_id = args.company not in (
            (filter_reword_with_id.get("stdout") or "").splitlines()
        )
        results["org_id_dedupe"] = {
            "reword_without_id_still_lists_company": listed_without_id,
            "reword_with_id_skips_company": skipped_with_id,
            "ok": listed_without_id and skipped_with_id,
        }

        results["ok"] = all(
            s["exit"] == 0
            for s in results["steps"]
            if s["name"] != "email_verify_spotcheck"
        ) and results["org_id_dedupe"]["ok"]
        # spotcheck may exit 1 on diverge/inconclusive — still useful
        results["all_scripts_ran"] = len(results["steps"])

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    # Human summary
    print(json.dumps({"output": str(args.output), "counts": results["counts"], "org_id_dedupe": results.get("org_id_dedupe"), "steps": [
        {"name": s["name"], "exit": s["exit"], "seconds": s["seconds"]} for s in results["steps"]
    ]}, indent=2))
    return 0 if results.get("org_id_dedupe", {}).get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
