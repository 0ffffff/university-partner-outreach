#!/usr/bin/env python3
"""MX lookup and catch-all probe for a corporate mail domain."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure sibling imports work when invoked as a file path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from email_lib import dump_json, normalize_domain, resolve_catch_all  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--domain", required=True, help="Corporate mail domain")
    p.add_argument(
        "--skip-catch-all",
        action="store_true",
        help="Only resolve MX; do not SMTP-probe a dummy address",
    )
    args = p.parse_args()
    domain = normalize_domain(args.domain)

    if args.skip_catch_all:
        from email_lib import lookup_mx, smtp_enabled

        hosts = lookup_mx(domain)
        result = {
            "domain": domain,
            "mx": hosts,
            "primary_mx": hosts[0] if hosts else None,
            "catch_all": "unknown",
            "error": "" if hosts else "no_mx",
            "smtp_enabled": smtp_enabled(),
        }
    else:
        result = resolve_catch_all(domain).to_dict()

    sys.stdout.write(dump_json(result))
    try:
        from progress_lib import best_effort_script_patch

        best_effort_script_patch(
            phase="verify",
            mail_domain=domain,
            catch_all=str(result.get("catch_all") or ""),
            status="running",
        )
    except Exception:
        pass
    if not result.get("mx"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
