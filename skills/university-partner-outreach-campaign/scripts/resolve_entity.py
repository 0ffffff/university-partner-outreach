#!/usr/bin/env python3
"""Resolve company/org display names to canonical entity IDs.

Examples:
  python3 resolve_entity.py company --name "Company1" --domain company1.example
  python3 resolve_entity.py org --text "https://org.example student club" --entity-id my-org
  python3 resolve_entity.py lookup --company-alias "Company1 Inc"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from entity_store import (  # noqa: E402
    entities_path,
    file_lock,
    load_entities,
    resolve_company,
    resolve_org,
)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    pc = sub.add_parser("company", help="Resolve or create a company entity")
    pc.add_argument("--name", required=True)
    pc.add_argument("--domain", default="", help="Primary website / mail domain")
    pc.add_argument("--no-create", action="store_true")

    po = sub.add_parser("org", help="Resolve or create an org entity")
    po.add_argument("--text", default="", help="Org profile text or URL")
    po.add_argument("--domain", default="")
    po.add_argument(
        "--entity-id",
        "--id",
        dest="entity_id",
        default="",
        help="Stable org id (slug or org:slug); preferred over text-hash",
    )
    po.add_argument("--no-create", action="store_true")

    pl = sub.add_parser("lookup", help="Lookup without creating")
    pl.add_argument("--company-alias", default="")
    pl.add_argument("--org-alias", default="")
    pl.add_argument("--domain", default="")
    pl.add_argument(
        "--entity-id",
        "--id",
        dest="entity_id",
        default="",
        help="Lookup org by stable entity id",
    )

    plst = sub.add_parser("list", help="Dump entities.json")
    plst.add_argument("--kind", choices=("companies", "orgs", "all"), default="all")

    args = p.parse_args()
    with file_lock(entities_path()):
        return run(args)


def run(args: argparse.Namespace) -> int:
    if args.command == "company":
        ent = resolve_company(args.name, args.domain, create=not args.no_create)
        if not ent:
            print("{}", file=sys.stderr)
            return 1
        print(json.dumps(ent, indent=2, sort_keys=True))
        return 0

    if args.command == "org":
        if not args.text.strip() and not args.entity_id.strip() and not args.domain.strip():
            print("error: org requires --text, --entity-id, and/or --domain", file=sys.stderr)
            return 1
        ent = resolve_org(
            args.text,
            args.domain,
            entity_id=args.entity_id,
            create=not args.no_create,
        )
        if not ent:
            print("{}", file=sys.stderr)
            return 1
        print(json.dumps(ent, indent=2, sort_keys=True))
        return 0

    if args.command == "lookup":
        from entity_store import _find_company, _find_org

        data = load_entities()
        out: dict = {}
        if args.company_alias or args.domain:
            out["company"] = _find_company(
                data, name=args.company_alias, domain=args.domain
            )
        if args.org_alias or args.entity_id:
            out["org"] = _find_org(
                data,
                text=args.org_alias,
                domain=args.domain,
                entity_id=args.entity_id,
            )
        print(json.dumps(out, indent=2, sort_keys=True))
        return 0

    if args.command == "list":
        data = load_entities()
        if args.kind == "all":
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            print(json.dumps(data.get(args.kind, []), indent=2, sort_keys=True))
        print(f"# path: {entities_path()}", file=sys.stderr)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
