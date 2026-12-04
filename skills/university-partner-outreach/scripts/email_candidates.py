#!/usr/bin/env python3
"""Generate corporate email permutations for a person or people CSV.

Candidates only — does not claim mailboxes exist or ship outreach rows.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from email_lib import generate_candidates, normalize_domain, normalize_name_part  # noqa: E402


def _row_out(first: str, last: str, domain: str, extra: dict | None = None) -> list[dict]:
    rows = []
    for c in generate_candidates(first, last, domain):
        item = {
            "first_name": first.strip(),
            "last_name": last.strip(),
            "first_norm": normalize_name_part(first),
            "last_norm": normalize_name_part(last),
            **c,
        }
        if extra:
            item.update(extra)
        rows.append(item)
    return rows


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--first", default="", help="First name")
    p.add_argument("--last", default="", help="Last name")
    p.add_argument("--domain", default="", help="Corporate mail domain")
    p.add_argument(
        "--csv",
        type=Path,
        help="Input CSV with First Name, Last Name (and optional Domain / Email domain)",
    )
    p.add_argument(
        "--domain-column",
        default="Domain",
        help="CSV column for domain when --csv is used (fallback: domain from --domain)",
    )
    p.add_argument("--format", choices=("json", "csv"), default="json")
    p.add_argument("-o", "--output", type=Path, help="Write output to file")
    args = p.parse_args()

    rows: list[dict] = []
    if args.csv:
        domain_default = normalize_domain(args.domain) if args.domain else ""
        with args.csv.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for raw in reader:
                first = (raw.get("First Name") or raw.get("first_name") or "").strip()
                last = (raw.get("Last Name") or raw.get("last_name") or "").strip()
                domain = (
                    raw.get(args.domain_column)
                    or raw.get("domain")
                    or raw.get("Domain")
                    or domain_default
                    or ""
                )
                domain = normalize_domain(str(domain))
                if not first or not last or not domain:
                    continue
                rows.extend(_row_out(first, last, domain))
    else:
        if not args.first or not args.last or not args.domain:
            p.error("Provide --first --last --domain, or --csv")
        rows = _row_out(args.first, args.last, args.domain)

    if args.format == "json":
        text = json.dumps(rows, indent=2, sort_keys=True) + "\n"
    else:
        import io

        buf = io.StringIO()
        if rows:
            w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        text = buf.getvalue()

    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
