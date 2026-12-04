#!/usr/bin/env python3
"""SMTP spot-check / escalate to corroborate a locked email pattern.

Modes:
  spotcheck — probe a random sample of patterned addresses (+ optional known emails)
  escalate  — if spotcheck diverges/inconclusive, try alternate permutations for known employees
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from email_lib import (  # noqa: E402
    dump_json,
    generate_candidates,
    local_part_for_pattern,
    normalize_domain,
    pick_sample,
    probe_mailbox,
    probe_sleep,
    resolve_catch_all,
    smtp_enabled,
)


def _load_people(path: Path, domain: str) -> list[dict]:
    people: list[dict] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for raw in reader:
            first = (raw.get("First Name") or raw.get("first_name") or "").strip()
            last = (raw.get("Last Name") or raw.get("last_name") or "").strip()
            email = (raw.get("Email") or raw.get("email") or "").strip()
            if not first or not last:
                continue
            people.append({"first": first, "last": last, "email": email, "domain": domain})
    return people


def _patterned_email(first: str, last: str, domain: str, pattern: str) -> str | None:
    local = local_part_for_pattern(first, last, pattern)
    if not local:
        return None
    return f"{local}@{normalize_domain(domain)}"


def spotcheck(
    people: list[dict],
    domain: str,
    pattern: str,
    sample_size: int,
    known_emails: list[str],
    seed: int | None,
) -> dict:
    domain = normalize_domain(domain)
    mx_info = resolve_catch_all(domain)
    base = {
        "mode": "spotcheck",
        "domain": domain,
        "pattern": pattern,
        "mx": mx_info.to_dict(),
        "smtp_enabled": smtp_enabled(),
    }

    if not mx_info.mx:
        return {
            **base,
            "verdict": "fail_fast",
            "reason": "no_mx",
            "probes": [],
        }

    if mx_info.catch_all == "true":
        return {
            **base,
            "verdict": "smtp_inconclusive",
            "reason": "catch_all",
            "probes": [],
            "recommendation": "Use passive checks (email_passive.py) and research evidence; do not trust SMTP accepts.",
        }

    smtp_off = (not smtp_enabled()) or (
        mx_info.catch_all == "unknown" and "smtp_disabled" in (mx_info.error or "")
    )
    if smtp_off:
        return {
            **base,
            "verdict": "smtp_inconclusive",
            "reason": mx_info.error or "smtp_unavailable",
            "probes": [],
            "recommendation": "Re-enable SMTP or rely on verified/public emails + research pattern lock.",
        }

    probes: list[dict] = []
    # Always include known public emails first
    for email in known_emails:
        email = email.strip().lower()
        if not email or "@" not in email:
            continue
        probe_sleep()
        probes.append({**probe_mailbox(domain, email, mx_info.mx), "role": "known"})

    candidates = []
    for person in people:
        addr = _patterned_email(person["first"], person["last"], domain, pattern)
        if addr:
            candidates.append({**person, "email": addr})

    sample = pick_sample(candidates, sample_size, seed=seed)
    for person in sample:
        probe_sleep()
        result = probe_mailbox(domain, person["email"], mx_info.mx)
        result["role"] = "pattern_sample"
        result["first"] = person["first"]
        result["last"] = person["last"]
        probes.append(result)

    accepts = [p for p in probes if p["status"] == "accept"]
    rejects = [p for p in probes if p["status"] == "reject"]
    unknowns = [p for p in probes if p["status"] == "unknown"]

    if not probes:
        verdict = "smtp_inconclusive"
        reason = "empty_sample"
        recommendation = "Provide --csv people and/or --known-email; or run escalate."
    elif rejects and not accepts:
        verdict = "diverge"
        reason = "pattern_samples_rejected"
        recommendation = "Run escalate mode with known employees; do not bulk-generate this pattern."
    elif accepts and not rejects:
        verdict = "converge"
        reason = "samples_accepted"
        recommendation = "Bulk-generate from locked pattern; skip per-row quoted-email web searches."
    elif accepts and rejects:
        verdict = "diverge"
        reason = "mixed_accept_reject"
        recommendation = "Run escalate; prefer verified-only until pattern is clear."
    else:
        verdict = "smtp_inconclusive"
        reason = "all_unknown"
        recommendation = "Port blocked, greylisting, or provider hiding RCPT; try escalate or passive."

    return {
        **base,
        "verdict": verdict,
        "reason": reason,
        "recommendation": recommendation,
        "counts": {
            "accept": len(accepts),
            "reject": len(rejects),
            "unknown": len(unknowns),
            "probed": len(probes),
        },
        "probes": probes,
    }


def escalate(
    people: list[dict],
    domain: str,
    locked_pattern: str,
    max_people: int,
    seed: int | None,
) -> dict:
    domain = normalize_domain(domain)
    mx_info = resolve_catch_all(domain)
    base = {
        "mode": "escalate",
        "domain": domain,
        "locked_pattern": locked_pattern,
        "mx": mx_info.to_dict(),
    }
    if mx_info.catch_all == "true":
        return {
            **base,
            "verdict": "smtp_inconclusive",
            "reason": "catch_all",
            "recommendation": "SMTP cannot disambiguate; use verified emails / passive / fail-fast.",
            "people": [],
        }
    if not mx_info.mx:
        return {**base, "verdict": "fail_fast", "reason": "no_mx", "people": []}

    sample = pick_sample(people, max_people, seed=seed)
    people_results = []
    pattern_accepts: dict[str, int] = {}

    for person in sample:
        person_out = {"first": person["first"], "last": person["last"], "probes": []}
        for cand in generate_candidates(person["first"], person["last"], domain):
            probe_sleep()
            result = probe_mailbox(domain, cand["email"], mx_info.mx)
            result["pattern"] = cand["pattern"]
            person_out["probes"].append(result)
            if result["status"] == "accept":
                pattern_accepts[cand["pattern"]] = pattern_accepts.get(cand["pattern"], 0) + 1
        people_results.append(person_out)

    if not pattern_accepts:
        return {
            **base,
            "verdict": "smtp_inconclusive" if any(
                pr.get("status") == "unknown"
                for person in people_results
                for pr in person["probes"]
            )
            else "diverge",
            "reason": "no_accepts",
            "recommendation": "Keep researching verified emails; consider fail-fast if zero verified corporate emails.",
            "pattern_accept_counts": pattern_accepts,
            "people": people_results,
        }

    best = sorted(pattern_accepts.items(), key=lambda t: (-t[1], t[0]))[0][0]
    if locked_pattern and best != locked_pattern:
        verdict = "diverge"
        recommendation = (
            f"SMTP favors '{best}' over locked '{locked_pattern}'. "
            "Collect more public examples before bulk generate, or ship verified-only."
        )
    else:
        verdict = "converge"
        recommendation = f"Escalate supports pattern '{best}'; safe to bulk-generate with caution."

    return {
        **base,
        "verdict": verdict,
        "suggested_pattern": best,
        "pattern_accept_counts": pattern_accepts,
        "recommendation": recommendation,
        "people": people_results,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("spotcheck", "escalate"))
    p.add_argument("--domain", required=True)
    p.add_argument("--pattern", default="", help="Locked pattern name (e.g. first.last)")
    p.add_argument("--csv", type=Path, help="People CSV (First Name, Last Name[, Email])")
    p.add_argument("--sample-size", type=int, default=8)
    p.add_argument("--max-people", type=int, default=3, help="Escalate: people to probe fully")
    p.add_argument(
        "--known-email",
        action="append",
        default=[],
        help="Publicly verified email to include in spotcheck (repeatable)",
    )
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("-o", "--output", type=Path)
    args = p.parse_args()

    people: list[dict] = []
    if args.csv:
        people = _load_people(args.csv, normalize_domain(args.domain))

    if args.mode == "spotcheck":
        if not args.pattern:
            p.error("spotcheck requires --pattern")
        result = spotcheck(
            people=people,
            domain=args.domain,
            pattern=args.pattern,
            sample_size=args.sample_size,
            known_emails=list(args.known_email),
            seed=args.seed,
        )
    else:
        if not people:
            p.error("escalate requires --csv with people")
        result = escalate(
            people=people,
            domain=args.domain,
            locked_pattern=args.pattern,
            max_people=args.max_people,
            seed=args.seed,
        )

    text = dump_json(result)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)

    # Exit codes for scripting: 0 converge, 1 diverge/inconclusive, 2 fail_fast
    verdict = result.get("verdict")
    if verdict == "converge":
        return 0
    if verdict == "fail_fast":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
