#!/usr/bin/env python3
"""Apply a locked email pattern to keepers; merge them into the outreach CSV.

Rows already in the output are kept, so each research pass adds to the last. A
person present in both takes the new row. Use --replace to start the file over.

Drops people without a generatable or override email. Does not invent patterns.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from email_lib import local_part_for_pattern, normalize_domain  # noqa: E402

OUT_FIELDS = ["First Name", "Last Name", "Title", "Company Name", "Email"]


def load_input(path: Path) -> list[dict]:
    if path.suffix.lower() == ".jsonl":
        rows = []
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_overrides(path: Path | None) -> dict[tuple[str, str], str]:
    if not path:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[tuple[str, str], str] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(k, str) and "|" in k:
                a, b = k.split("|", 1)
                out[(a.lower(), b.lower())] = str(v).strip().lower()
            elif isinstance(v, str):
                # {"jane|doe": "jane.doe@x.com"} already handled; also {"first":..,"last":..,"email":..}
                pass
    elif isinstance(data, list):
        for item in data:
            first = str(item.get("first") or item.get("first_name") or "").lower()
            last = str(item.get("last") or item.get("last_name") or "").lower()
            email = str(item.get("email") or "").strip().lower()
            if first and last and email:
                out[(first, last)] = email
    return out


def person_fields(row: dict) -> tuple[str, str, str, str, str]:
    first = (row.get("First Name") or row.get("first_name") or "").strip()
    last = (row.get("Last Name") or row.get("last_name") or "").strip()
    if not first or not last:
        name = (row.get("name") or "").strip()
        parts = name.split()
        if len(parts) >= 2:
            first, last = parts[0], parts[-1]
    title = (row.get("Title") or row.get("title") or "").strip()
    company = (row.get("Company Name") or row.get("company") or "").strip()
    email = (row.get("Email") or row.get("email") or "").strip().lower()
    return first, last, title, company, email


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--in", dest="inp", type=Path, required=True)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--domain", required=True)
    p.add_argument("--pattern", required=True, help="Locked pattern (e.g. first.last)")
    p.add_argument("--company", default="", help="Default Company Name if missing on rows")
    p.add_argument(
        "--overrides",
        type=Path,
        help='JSON map of "first|last" -> email or list of {first,last,email}',
    )
    p.add_argument(
        "--verified-only",
        action="store_true",
        help="Do not generate; keep only rows that already have Email",
    )
    p.add_argument(
        "--replace",
        action="store_true",
        help="Discard rows already in the output instead of merging with them",
    )
    args = p.parse_args()

    domain = normalize_domain(args.domain)
    overrides = load_overrides(args.overrides)
    rows_in = load_input(args.inp)

    out_rows: list[dict] = []
    dropped = 0
    for row in rows_in:
        first, last, title, company, email = person_fields(row)
        company = company or args.company
        if not first or not last or not title or not company:
            dropped += 1
            continue
        key = (first.lower(), last.lower())
        if key in overrides:
            email = overrides[key]
        elif not email:
            if args.verified_only:
                dropped += 1
                continue
            local = local_part_for_pattern(first, last, args.pattern)
            if not local:
                dropped += 1
                continue
            email = f"{local}@{domain}"
        # Must be corporate domain
        if "@" not in email or email.split("@", 1)[1].lower() != domain:
            # allow if override uses evidence-backed domain different from marketing domain
            if key not in overrides and not (row.get("Email") or row.get("email")):
                dropped += 1
                continue
        out_rows.append(
            {
                "First Name": first,
                "Last Name": last,
                "Title": title,
                "Company Name": company,
                "Email": email,
            }
        )

    # Dedupe by name then email
    seen_names: set[tuple[str, str]] = set()
    seen_emails: set[str] = set()
    new_names = {(r["First Name"].lower(), r["Last Name"].lower()) for r in out_rows}
    kept_existing = updated = 0
    existing: list[dict] = []
    if args.output.is_file() and not args.replace:
        for r in load_input(args.output):
            r = {k: (r.get(k) or "").strip() for k in OUT_FIELDS}
            if (r["First Name"].lower(), r["Last Name"].lower()) in new_names:
                updated += 1
            else:
                existing.append(r)
                kept_existing += 1
    final: list[dict] = []
    for r in existing + out_rows:
        nk = (r["First Name"].lower(), r["Last Name"].lower())
        ek = r["Email"].lower()
        if nk in seen_names or ek in seen_emails:
            dropped += 1
            continue
        seen_names.add(nk)
        seen_emails.add(ek)
        final.append(r)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS)
        w.writeheader()
        w.writerows(final)

    sys.stdout.write(
        json.dumps(
            {
                "input": len(rows_in),
                "written": len(final),
                "kept_existing": kept_existing,
                "updated": updated,
                "dropped": dropped,
                "pattern": args.pattern,
                "domain": domain,
                "output": str(args.output),
            },
            indent=2,
        )
        + "\n"
    )
    try:
        from progress_lib import best_effort_script_patch

        best_effort_script_patch(
            company=args.company or None,
            phase="keepers",
            pattern=args.pattern,
            mail_domain=domain,
            pattern_derived=len(final),
            rows=len(final),
            partial_csv=str(args.output),
            status="running",
        )
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
