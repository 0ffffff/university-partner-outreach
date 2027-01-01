#!/usr/bin/env python3
"""Track previously researched companies per university org (entity-aware).

Matching preference:
  1. (company_entity_id, org_entity_id) when present
  2. Fallback: (company_norm, org_key) for legacy entries
  3. When --org-id / OUTREACH_ORG_ID is set, also match text-hash org_key
     and entry.org_keys so reworded profiles do not orphan past runs
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from entity_store import (
    entities_path,
    file_lock,
    load_entities,
    normalize_org_entity_id,
    org_entity_id_from_text,
    resolve_company,
    resolve_org,
    save_entities,
)

DEFAULT_REGISTRY = "outreach-registry/researched-companies.json"

VALID_STATUSES = frozenset(
    {
        "successful",
        "under_target",
        "email_fail_fast",
        "agent_failed",
        "missing_csv",
        "invalid_csv",
    }
)

# The run broke rather than finishing, so the company still needs researching.
RETRY_BY_DEFAULT = frozenset({"agent_failed", "missing_csv", "invalid_csv"})


def registry_path() -> Path:
    raw = os.environ.get("OUTREACH_REGISTRY_PATH", "").strip()
    return Path(raw) if raw else Path(DEFAULT_REGISTRY)


def normalize_company(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip()).lower()


def org_key(org_text: str) -> str:
    """Legacy text-hash key (fallback when no stable --org-id is given)."""
    normalized = re.sub(r"\s+", " ", org_text.strip().lower())
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "_", normalized[:48]).strip("_")
    if not slug:
        slug = "org"
    return f"{slug}_{digest}"


def normalize_org_id(raw: str) -> str:
    """Bare slug for registry org_key (strips optional org: prefix)."""
    return normalize_org_entity_id(raw)[4:]


def resolve_registry_org_key(org_text: str, org_id: str = "") -> tuple[str, str]:
    """Return (org_key, forced entity_id). Prefer --org-id / OUTREACH_ORG_ID."""
    explicit = (org_id or os.environ.get("OUTREACH_ORG_ID", "")).strip()
    if explicit:
        key = normalize_org_id(explicit)
        return key, f"org:{key}"
    return org_key(org_text), ""


def org_preview(org_text: str, limit: int = 80) -> str:
    one_line = re.sub(r"\s+", " ", org_text.strip())
    if len(one_line) <= limit:
        return one_line
    return one_line[: limit - 3] + "..."


def load_registry(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 2, "entries": []}
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"invalid registry format: {path}")
    data.setdefault("version", 2)
    data.setdefault("entries", [])
    return data


def save_registry(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    tmp.replace(path)


def _entry_org_keys(entry: dict[str, Any]) -> set[str]:
    keys = {k for k in (entry.get("org_keys") or []) if k}
    if entry.get("org_key"):
        keys.add(entry["org_key"])
    return keys


def remember_org_key(entry: dict[str, Any], new_key: str) -> None:
    """Set org_key to new_key; keep any previous key in org_keys."""
    old = entry.get("org_key") or ""
    if old and old != new_key:
        keys = list(entry.get("org_keys") or [])
        if old not in keys:
            keys.append(old)
        entry["org_keys"] = keys
    entry["org_key"] = new_key


def find_entry(
    entries: list[dict[str, Any]],
    company: str,
    key: str,
    *,
    company_entity_id: str = "",
    org_entity_id: str = "",
    legacy_keys: list[str] | None = None,
) -> dict[str, Any] | None:
    company_norm = normalize_company(company)
    keys_to_try = {k for k in [key, *(legacy_keys or [])] if k}

    if org_entity_id:
        for entry in entries:
            if entry.get("org_entity_id") != org_entity_id:
                continue
            if company_entity_id and entry.get("company_entity_id") == company_entity_id:
                return entry
            if entry.get("company_norm") == company_norm:
                return entry

    for entry in entries:
        if entry.get("company_norm") != company_norm:
            continue
        if _entry_org_keys(entry) & keys_to_try:
            return entry
    return None


def _resolve_ids(
    company: str,
    org: str,
    domain: str = "",
    *,
    org_id: str = "",
) -> tuple[str, str, str]:
    key, forced = resolve_registry_org_key(org, org_id)
    org_ent = resolve_org(org, entity_id=forced, create=True)
    company_ent = resolve_company(company, domain, create=True)
    return (
        company_ent.get("entity_id") or "",
        org_ent.get("entity_id") or "",
        key,
    )


def _legacy_keys_for_org(org_text: str, key: str) -> list[str]:
    """When using a stable id, also try the text-hash of the provided --org."""
    if not org_text.strip():
        return []
    hashed = org_key(org_text)
    return [hashed] if hashed != key else []


def cmd_filter(args: argparse.Namespace) -> int:
    path = registry_path()
    data = load_registry(path)
    key, forced = resolve_registry_org_key(args.org, args.org_id)
    entities = load_entities()
    org_eid = (
        resolve_org(
            args.org, entity_id=forced, create=True, data=entities, persist=False
        ).get("entity_id")
        or ""
    )
    legacy = _legacy_keys_for_org(args.org, key)

    domains = list(args.domain or [])
    out: list[str] = []
    for i, company in enumerate(args.companies):
        if len(domains) == 1 and len(args.companies) == 1:
            domain = domains[0]
        elif i < len(domains):
            domain = domains[i]
        else:
            domain = ""
        company_eid = (
            resolve_company(
                company, domain, create=True, data=entities, persist=False
            ).get("entity_id")
            or ""
        )
        entry = find_entry(
            data["entries"],
            company,
            key,
            company_entity_id=company_eid,
            org_entity_id=org_eid,
            legacy_keys=legacy,
        )
        if entry is None:
            out.append(company)
            continue
        if entry.get("last_status") in RETRY_BY_DEFAULT:
            out.append(company)
            continue
        if args.retry_unsuccessful:
            if entry.get("last_status") == "successful":
                continue
            out.append(company)
            continue
    save_entities(entities)
    for line in out:
        print(line)
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    if args.status not in VALID_STATUSES:
        raise SystemExit(f"invalid status: {args.status} (expected one of {sorted(VALID_STATUSES)})")

    path = registry_path()
    data = load_registry(path)
    company_eid, org_eid, key = _resolve_ids(
        args.company, args.org, args.domain or "", org_id=args.org_id
    )
    legacy = _legacy_keys_for_org(args.org, key)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    run = {
        "run_id": args.run_id,
        "status": args.status,
        "rows": args.rows,
        "csv": args.csv or "",
        "at": now,
        "notes": args.notes or "",
    }

    entry = find_entry(
        data["entries"],
        args.company,
        key,
        company_entity_id=company_eid,
        org_entity_id=org_eid,
        legacy_keys=legacy,
    )
    if entry is None:
        entry = {
            "company": args.company.strip(),
            "company_norm": normalize_company(args.company),
            "company_entity_id": company_eid,
            "org_key": key,
            "org_entity_id": org_eid,
            "org_preview": org_preview(args.org),
            "runs": [],
        }
        data["entries"].append(entry)
    else:
        remember_org_key(entry, key)

    entry["org_preview"] = org_preview(args.org)
    entry["company_entity_id"] = company_eid or entry.get("company_entity_id", "")
    entry["org_entity_id"] = org_eid or entry.get("org_entity_id", "")
    entry["last_status"] = args.status
    entry["last_run_id"] = args.run_id
    entry["last_rows"] = args.rows
    entry["last_csv"] = args.csv or ""
    entry.setdefault("runs", []).append(run)

    data["version"] = max(int(data.get("version") or 1), 2)
    save_registry(path, data)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    path = registry_path()
    data = load_registry(path)
    key = None
    forced = ""
    legacy: list[str] = []
    if args.org or args.org_id or os.environ.get("OUTREACH_ORG_ID", "").strip():
        key, forced = resolve_registry_org_key(args.org or "", args.org_id)
        if args.org:
            legacy = _legacy_keys_for_org(args.org, key)
    org_eid = ""
    if args.org or forced:
        org_eid = resolve_org(
            args.org or "", entity_id=forced, create=False
        ).get("entity_id") or ""
    rows = data["entries"]
    keys_to_try = {k for k in [key, *legacy] if k}
    if org_eid or keys_to_try:
        rows = [
            e
            for e in rows
            if (org_eid and e.get("org_entity_id") == org_eid)
            or (keys_to_try and _entry_org_keys(e) & keys_to_try)
        ]
    if args.status:
        rows = [e for e in rows if e.get("last_status") == args.status]
    if args.company:
        company_norm = normalize_company(args.company)
        company_eid = resolve_company(args.company, args.domain or "", create=False).get(
            "entity_id"
        ) or ""
        rows = [
            e
            for e in rows
            if e.get("company_norm") == company_norm
            or (company_eid and e.get("company_entity_id") == company_eid)
        ]

    print(json.dumps(rows, indent=2, sort_keys=True))
    return 0


def cmd_migrate_org(args: argparse.Namespace) -> int:
    to_id = normalize_org_id(args.to_id)
    from_keys: list[str] = []
    if args.from_key:
        from_keys.append(args.from_key.strip())
    if args.from_org:
        from_keys.append(org_key(args.from_org))
    if not from_keys:
        raise SystemExit("migrate-org requires --from-key and/or --from-org")

    entity_id = normalize_org_entity_id(to_id)
    from_eids: set[str] = set()
    if args.from_org:
        from_eids.add(org_entity_id_from_text(args.from_org))
    resolve_org(args.from_org or "", entity_id=entity_id, create=True)

    path = registry_path()
    data = load_registry(path)
    from_set = set(from_keys)

    n = 0
    for entry in data["entries"]:
        if not (
            _entry_org_keys(entry) & from_set
            or entry.get("org_entity_id") in from_eids
        ):
            continue
        remember_org_key(entry, to_id)
        entry["org_entity_id"] = entity_id
        n += 1

    data["version"] = max(int(data.get("version") or 1), 2)
    save_registry(path, data)
    print(json.dumps({"migrated": n, "to_id": to_id, "org_entity_id": entity_id, "from_keys": from_keys}))
    return 0


def _add_org_id_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--org-id",
        default="",
        help="Stable org slug (or org:slug). Also read from OUTREACH_ORG_ID",
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    pf = sub.add_parser("filter", help="Print companies not yet researched for this org")
    pf.add_argument("--org", required=True, help="University org profile text")
    _add_org_id_arg(pf)
    pf.add_argument(
        "--domain",
        action="append",
        default=[],
        help="Optional company domain(s); one value applies to all, or one per company",
    )
    pf.add_argument(
        "--retry-unsuccessful",
        action="store_true",
        help="Also include under_target and email_fail_fast runs (crashed or invalid runs are always included)",
    )
    pf.add_argument("companies", nargs="+", help="Candidate company names")
    pf.set_defaults(func=cmd_filter)

    pr = sub.add_parser("record", help="Record a completed company run")
    pr.add_argument("--org", required=True, help="University org profile text")
    _add_org_id_arg(pr)
    pr.add_argument("--company", required=True, help="Company name")
    pr.add_argument("--domain", default="", help="Company primary domain for entity id")
    pr.add_argument("--run-id", required=True, help="Campaign run identifier")
    pr.add_argument("--status", required=True, choices=sorted(VALID_STATUSES))
    pr.add_argument("--rows", type=int, default=0, help="Data rows in final CSV")
    pr.add_argument("--csv", default="", help="Relative path to final CSV")
    pr.add_argument("--notes", default="", help="Optional notes")
    pr.set_defaults(func=cmd_record)

    pl = sub.add_parser("list", help="List registry entries as JSON")
    pl.add_argument("--org", default="", help="Filter by org profile text")
    _add_org_id_arg(pl)
    pl.add_argument("--status", default="", help="Filter by last_status")
    pl.add_argument("--company", default="", help="Filter by company name")
    pl.add_argument("--domain", default="", help="Optional company domain for entity lookup")
    pl.set_defaults(func=cmd_list)

    pm = sub.add_parser(
        "migrate-org",
        help="Rewrite registry entries from a legacy org_key onto a stable --to-id",
    )
    pm.add_argument("--to-id", required=True, help="Stable org slug (or org:slug)")
    pm.add_argument("--from-key", default="", help="Legacy org_key value to rewrite")
    pm.add_argument(
        "--from-org",
        default="",
        help="Org profile text whose text-hash key should be rewritten",
    )
    pm.set_defaults(func=cmd_migrate_org)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    # One lock for the whole read-modify-write: parallel company runs record here.
    with file_lock(registry_path()), file_lock(entities_path()):
        return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
