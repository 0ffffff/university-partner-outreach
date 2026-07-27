#!/usr/bin/env python3
"""Track previously researched companies per university org profile."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_REGISTRY = "outreach-registry/researched-companies.json"

VALID_STATUSES = frozenset(
    {
        "successful",
        "under_target",
        "email_fail_fast",
        "agent_failed",
        "missing_csv",
    }
)

def registry_path() -> Path:
    raw = os.environ.get("OUTREACH_REGISTRY_PATH", "").strip()
    return Path(raw) if raw else Path(DEFAULT_REGISTRY)


def normalize_company(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip()).lower()


def org_key(org_text: str) -> str:
    normalized = re.sub(r"\s+", " ", org_text.strip().lower())
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "_", normalized[:48]).strip("_")
    if not slug:
        slug = "org"
    return f"{slug}_{digest}"


def org_preview(org_text: str, limit: int = 80) -> str:
    one_line = re.sub(r"\s+", " ", org_text.strip())
    if len(one_line) <= limit:
        return one_line
    return one_line[: limit - 3] + "..."


def load_registry(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "entries": []}
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"invalid registry format: {path}")
    data.setdefault("version", 1)
    data.setdefault("entries", [])
    return data


def save_registry(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    tmp.replace(path)


def find_entry(entries: list[dict[str, Any]], company: str, key: str) -> dict[str, Any] | None:
    company_norm = normalize_company(company)
    for entry in entries:
        if entry.get("org_key") == key and entry.get("company_norm") == company_norm:
            return entry
    return None


def cmd_filter(args: argparse.Namespace) -> int:
    path = registry_path()
    data = load_registry(path)
    key = org_key(args.org)
    out: list[str] = []
    for company in args.companies:
        entry = find_entry(data["entries"], company, key)
        if entry is None:
            out.append(company)
            continue
        if args.retry_unsuccessful:
            if entry.get("last_status") == "successful":
                continue
            out.append(company)
            continue
        # Default: skip any company already researched for this org.
    for line in out:
        print(line)
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    if args.status not in VALID_STATUSES:
        raise SystemExit(f"invalid status: {args.status} (expected one of {sorted(VALID_STATUSES)})")

    path = registry_path()
    data = load_registry(path)
    key = org_key(args.org)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    run = {
        "run_id": args.run_id,
        "status": args.status,
        "rows": args.rows,
        "csv": args.csv or "",
        "at": now,
        "notes": args.notes or "",
    }

    entry = find_entry(data["entries"], args.company, key)
    if entry is None:
        entry = {
            "company": args.company.strip(),
            "company_norm": normalize_company(args.company),
            "org_key": key,
            "org_preview": org_preview(args.org),
            "runs": [],
        }
        data["entries"].append(entry)

    entry["org_preview"] = org_preview(args.org)
    entry["last_status"] = args.status
    entry["last_run_id"] = args.run_id
    entry["last_rows"] = args.rows
    entry["last_csv"] = args.csv or ""
    entry.setdefault("runs", []).append(run)

    save_registry(path, data)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    path = registry_path()
    data = load_registry(path)
    key = org_key(args.org) if args.org else None
    rows = data["entries"]
    if key is not None:
        rows = [e for e in rows if e.get("org_key") == key]
    if args.status:
        rows = [e for e in rows if e.get("last_status") == args.status]
    if args.company:
        company_norm = normalize_company(args.company)
        rows = [e for e in rows if e.get("company_norm") == company_norm]

    print(json.dumps(rows, indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    pf = sub.add_parser("filter", help="Print companies not yet researched for this org")
    pf.add_argument("--org", required=True, help="University org profile text")
    pf.add_argument(
        "--retry-unsuccessful",
        action="store_true",
        help="Include companies with prior unsuccessful runs (default: skip all prior runs)",
    )
    pf.add_argument("companies", nargs="+", help="Candidate company names")
    pf.set_defaults(func=cmd_filter)

    pr = sub.add_parser("record", help="Record a completed company run")
    pr.add_argument("--org", required=True, help="University org profile text")
    pr.add_argument("--company", required=True, help="Company name")
    pr.add_argument("--run-id", required=True, help="Campaign run identifier")
    pr.add_argument("--status", required=True, choices=sorted(VALID_STATUSES))
    pr.add_argument("--rows", type=int, default=0, help="Data rows in final CSV")
    pr.add_argument("--csv", default="", help="Relative path to final CSV")
    pr.add_argument("--notes", default="", help="Optional notes")
    pr.set_defaults(func=cmd_record)

    pl = sub.add_parser("list", help="List registry entries as JSON")
    pl.add_argument("--org", default="", help="Filter by org profile text")
    pl.add_argument("--status", default="", help="Filter by last_status")
    pl.add_argument("--company", default="", help="Filter by company name")
    pl.set_defaults(func=cmd_list)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
