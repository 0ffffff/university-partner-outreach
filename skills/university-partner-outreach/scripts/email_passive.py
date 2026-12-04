#!/usr/bin/env python3
"""Passive email signals for catch-all / SMTP-inconclusive domains.

- Gravatar d=404: HTTP 200 = weak positive (profile exists for that hash)
- Optional GitHub commit search for corporate emails matching a name
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from email_lib import (  # noqa: E402
    dump_json,
    generate_candidates,
    local_part_for_pattern,
    normalize_domain,
)

USER_AGENT = "university-partner-outreach-email-passive/1.0"
GRAVATAR_TIMEOUT = 8.0
_SSL_CONTEXT: ssl.SSLContext | None = None


def _ssl_context() -> ssl.SSLContext:
    global _SSL_CONTEXT
    if _SSL_CONTEXT is not None:
        return _SSL_CONTEXT
    try:
        import certifi  # type: ignore

        _SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
        return _SSL_CONTEXT
    except Exception:
        pass
    for candidate in (
        "/etc/ssl/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
        "/Library/Frameworks/Python.framework/Versions/3.14/etc/openssl/cert.pem",
    ):
        if Path(candidate).is_file():
            _SSL_CONTEXT = ssl.create_default_context(cafile=candidate)
            return _SSL_CONTEXT
    _SSL_CONTEXT = ssl.create_default_context()
    return _SSL_CONTEXT


def gravatar_hit(email: str) -> dict:
    email_norm = email.strip().lower()
    digest = hashlib.md5(email_norm.encode("utf-8")).hexdigest()
    url = f"https://www.gravatar.com/avatar/{digest}?d=404"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(
            req, timeout=GRAVATAR_TIMEOUT, context=_ssl_context()
        ) as resp:
            code = getattr(resp, "status", 200)
            return {"email": email_norm, "gravatar": code == 200, "http_status": code, "md5": digest}
    except urllib.error.HTTPError as e:
        return {
            "email": email_norm,
            "gravatar": False,
            "http_status": e.code,
            "md5": digest,
        }
    except Exception as e:
        return {
            "email": email_norm,
            "gravatar": False,
            "http_status": None,
            "error": f"{type(e).__name__}:{e}",
            "md5": digest,
        }


def github_search(domain: str, first: str, last: str, token: str | None) -> dict:
    domain = normalize_domain(domain)
    q = f"email:@{domain} {first} {last}"
    url = "https://api.github.com/search/commits?" + urllib.parse.urlencode(
        {"q": q, "per_page": "10"}
    )
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github.cloak-preview+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return {"ok": False, "error": f"HTTP {e.code}", "body": body[:500], "emails": []}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}:{e}", "emails": []}

    emails: list[str] = []
    for item in data.get("items") or []:
        commit = (item.get("commit") or {})
        author = commit.get("author") or {}
        email = (author.get("email") or "").strip().lower()
        if email.endswith("@" + domain) and email not in emails:
            emails.append(email)
    return {"ok": True, "query": q, "emails": emails, "total_count": data.get("total_count")}


def _load_candidate_emails(args: argparse.Namespace) -> list[dict]:
    out: list[dict] = []
    if args.email:
        for e in args.email:
            out.append({"email": e.strip().lower(), "first": "", "last": ""})
    if args.csv and args.domain and args.pattern:
        domain = normalize_domain(args.domain)
        with args.csv.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for raw in reader:
                first = (raw.get("First Name") or raw.get("first_name") or "").strip()
                last = (raw.get("Last Name") or raw.get("last_name") or "").strip()
                if not first or not last:
                    continue
                # Prefer explicit Email column if present
                explicit = (raw.get("Email") or "").strip().lower()
                if explicit:
                    out.append({"email": explicit, "first": first, "last": last})
                    continue
                local = local_part_for_pattern(first, last, args.pattern)
                if local:
                    out.append(
                        {
                            "email": f"{local}@{domain}",
                            "first": first,
                            "last": last,
                        }
                    )
    elif args.first and args.last and args.domain:
        for cand in generate_candidates(args.first, args.last, args.domain):
            out.append({"email": cand["email"], "first": args.first, "last": args.last, "pattern": cand["pattern"]})
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--email", action="append", default=[], help="Email to check (repeatable)")
    p.add_argument("--csv", type=Path)
    p.add_argument("--domain", default="")
    p.add_argument("--pattern", default="", help="When using --csv without Email column")
    p.add_argument("--first", default="")
    p.add_argument("--last", default="")
    p.add_argument("--gravatar", action="store_true", default=True)
    p.add_argument("--no-gravatar", action="store_true")
    p.add_argument("--github", action="store_true", help="Also search GitHub commits")
    p.add_argument("-o", "--output", type=Path)
    args = p.parse_args()

    if args.no_gravatar:
        args.gravatar = False

    candidates = _load_candidate_emails(args)
    if not candidates and not (args.github and args.first and args.last and args.domain):
        p.error("Provide --email, or --csv/--pattern/--domain, or --first/--last/--domain")

    results: dict = {"gravatar": [], "github": None, "positives": []}

    if args.gravatar and candidates:
        for item in candidates:
            hit = gravatar_hit(item["email"])
            hit["first"] = item.get("first", "")
            hit["last"] = item.get("last", "")
            results["gravatar"].append(hit)
            if hit.get("gravatar"):
                results["positives"].append(
                    {"email": hit["email"], "signal": "gravatar", "note": "weak_positive"}
                )

    if args.github:
        if not (args.first and args.last and args.domain):
            # Try first person from candidates
            if candidates and candidates[0].get("first"):
                first, last = candidates[0]["first"], candidates[0]["last"]
                domain = args.domain or normalize_domain(candidates[0]["email"].split("@")[-1])
            else:
                p.error("--github requires --first --last --domain (or CSV rows with names)")
                return 2
        else:
            first, last, domain = args.first, args.last, args.domain
        token = os.environ.get("GITHUB_TOKEN", "").strip() or None
        gh = github_search(domain, first, last, token)
        results["github"] = gh
        for email in gh.get("emails") or []:
            results["positives"].append({"email": email, "signal": "github", "note": "commit_author"})

    text = dump_json(results)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
