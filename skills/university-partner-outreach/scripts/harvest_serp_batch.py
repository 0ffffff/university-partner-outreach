#!/usr/bin/env python3
"""Capped SERP snippet harvest for people candidates (no LinkedIn HTML scrape).

Providers (first match wins):
  - OUTREACH_SERP_PROVIDER=serper + OUTREACH_SERP_API_KEY  → Serper.dev
  - OUTREACH_SERP_PROVIDER=serpapi + OUTREACH_SERP_API_KEY → SerpAPI
  - OUTREACH_SERP_PROVIDER=none | missing key             → dry templates only

Optional people-API hooks (documented; not required):
  OUTREACH_PEOPLE_API_PROVIDER=apollo|pdl
  OUTREACH_PEOPLE_API_KEY=...
  (Reserved — this script does not call people DBs; use a future harvest_people_api.py.)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from name_lib import find_name_title_pairs, parse_person_name  # noqa: E402

USER_AGENT = "university-partner-outreach-serp/1.0"
DEFAULT_MAX_QUERIES = 30

TITLE_HINTS = re.compile(
    r"\b(CEO|CTO|VP|SVP|Director|Manager|Head|Partner|Principal|Recruiter|"
    r"Recruiting|Recruitment|Alliances|Partnerships|Founder|"
    r"Advocate|Engineer|Lead|President|Chief)\b",
    re.I,
)

# LinkedIn snippets carry "Location: Austin, Texas · 500+ connections"
LOCATION_RE = re.compile(r"\bLocation:\s*([^·|\n]{2,80})")


def default_queries(company: str, domain: str) -> list[str]:
    c = company
    d = domain
    return [
        f'{c} leadership team',
        f'{c} "Vice President" OR "Senior Director" OR Director partners OR alliances ("United States" OR USA)',
        f'{c} "University Recruiting" OR "Early Career" OR Campus OR Academic (USA OR "United States")',
        f'{c} "Alliance Manager" OR "Partner Manager" OR Channel OR GSI ("United States" OR USA)',
        f'"{c}" Partner (Director OR Manager) ("United States" OR "San Francisco" OR "New York") site:linkedin.com',
        f'site:{d}/blog/ author OR "posted by"',
        f'site:{d}/newsroom OR site:{d}/press',
        f'{c} "Head of" (University OR Campus OR Partner OR Alliance) USA',
        f'{c} "Developer Relations" OR DevRel OR "Developer Advocate" ("United States" OR USA)',
        f'{c} "Solutions Engineer" OR "Sales Engineer" Manager OR Director USA',
    ]


def http_json(url: str, headers: dict | None = None, data: bytes | None = None) -> dict:
    req = urllib.request.Request(
        url,
        data=data,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        method="POST" if data else "GET",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def serper_search(query: str, api_key: str) -> list[dict]:
    payload = json.dumps({"q": query, "num": 10}).encode("utf-8")
    data = http_json(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        data=payload,
    )
    out = []
    for item in data.get("organic") or []:
        out.append(
            {
                "title": item.get("title") or "",
                "snippet": item.get("snippet") or "",
                "link": item.get("link") or "",
            }
        )
    return out


def serpapi_search(query: str, api_key: str) -> list[dict]:
    qs = urllib.parse.urlencode({"engine": "google", "q": query, "api_key": api_key, "num": 10})
    data = http_json(f"https://serpapi.com/search.json?{qs}")
    out = []
    for item in data.get("organic_results") or []:
        out.append(
            {
                "title": item.get("title") or "",
                "snippet": item.get("snippet") or "",
                "link": item.get("link") or "",
            }
        )
    return out


def parse_people(company: str, domain: str, result: dict, query: str) -> list[dict]:
    headline = result.get("title") or ""
    snippet = result.get("snippet") or ""
    location = LOCATION_RE.search(snippet)
    company_word = company.lower().split()[0] if company.split() else ""

    # Result titles read "Jane Doe - Director, Partnerships - Acme | LinkedIn"
    pairs = []
    segments = re.split(r"\s+[-–—|]\s+", headline)
    if len(segments) >= 2:
        name = parse_person_name(segments[0].split(",")[0])
        if name:
            pairs.append((name, segments[1].strip()))
    pairs += find_name_title_pairs(headline) + find_name_title_pairs(snippet)

    people = []
    seen: set[tuple[str, str]] = set()
    for (first, last, name), title in pairs:
        key = (first.lower(), last.lower())
        if key in seen or not TITLE_HINTS.search(title):
            continue
        # "Acme Names New …" is a headline about the company, not a person
        if first.lower() == company_word:
            continue
        seen.add(key)
        people.append(
            {
                "first_name": first,
                "last_name": last,
                "name": name,
                "title": title[:120],
                "company": company,
                "domain": domain,
                "source_url": result.get("link") or "",
                "snippet": snippet[:300],
                "location": location.group(1).strip() if location else "",
                "query": query,
                "source": "serp_snippet",
                "date": "",
            }
        )
    return people


def resolve_provider() -> tuple[str, str]:
    provider = (os.environ.get("OUTREACH_SERP_PROVIDER") or "").strip().lower()
    key = (os.environ.get("OUTREACH_SERP_API_KEY") or "").strip()
    if provider in {"none", "off", "dry"}:
        return "dry", ""
    if not key:
        return "dry", ""
    if provider in {"", "auto"}:
        # Prefer serper if key present without explicit provider
        return "serper", key
    if provider in {"serper", "serpapi"}:
        return provider, key
    return "dry", ""


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--company", required=True)
    p.add_argument("--domain", required=True)
    p.add_argument("--max-queries", type=int, default=DEFAULT_MAX_QUERIES)
    p.add_argument(
        "--query",
        action="append",
        default=[],
        help="Extra/custom query (repeatable); still subject to --max-queries",
    )
    p.add_argument(
        "--queries-file",
        type=Path,
        help="Optional file with one query per line",
    )
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned queries only; write empty JSONL",
    )
    args = p.parse_args()

    queries = default_queries(args.company, args.domain)
    if args.queries_file and args.queries_file.is_file():
        for line in args.queries_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                queries.append(line)
    queries.extend(args.query)
    # Dedupe
    seen_q: set[str] = set()
    uniq_q: list[str] = []
    for q in queries:
        if q not in seen_q:
            seen_q.add(q)
            uniq_q.append(q)
    queries = uniq_q[: max(0, args.max_queries)]

    provider, api_key = resolve_provider()
    if args.dry_run:
        provider = "dry"

    people: list[dict] = []
    seen: set[tuple[str, str]] = set()
    errors: list[str] = []

    if provider == "dry":
        summary = {
            "provider": "dry",
            "note": "No SERP key or --dry-run; wrote query plan only. Set OUTREACH_SERP_PROVIDER=serper|serpapi and OUTREACH_SERP_API_KEY.",
            "queries": queries,
            "people_api_hint": {
                "OUTREACH_PEOPLE_API_PROVIDER": "apollo|pdl (optional future)",
                "OUTREACH_PEOPLE_API_KEY": "optional",
            },
            "count": 0,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("", encoding="utf-8")
        # Also write queries sidecar for agents
        side = args.output.with_suffix(".queries.json")
        side.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        sys.stdout.write(json.dumps(summary, indent=2) + "\n")
        try:
            from progress_lib import best_effort_script_patch

            best_effort_script_patch(
                company=args.company,
                phase="harvest",
                serp_added=0,
                status="running",
            )
        except Exception:
            pass
        return 0

    search_fn = serper_search if provider == "serper" else serpapi_search
    for q in queries:
        try:
            results = search_fn(q, api_key)
        except Exception as e:
            errors.append(f"{q}: {type(e).__name__}:{e}")
            continue
        for item in results:
            for person in parse_people(args.company, args.domain, item, q):
                key = (person["first_name"].lower(), person["last_name"].lower())
                if key in seen:
                    continue
                seen.add(key)
                people.append(person)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        for row in people:
            f.write(json.dumps(row, sort_keys=True) + "\n")

    summary = {
        "provider": provider,
        "queries_run": len(queries),
        "max_queries": args.max_queries,
        "count": len(people),
        "errors": errors,
        "output": str(args.output),
        "people_api_hint": {
            "OUTREACH_PEOPLE_API_PROVIDER": "apollo|pdl (optional; not called by this script)",
            "OUTREACH_PEOPLE_API_KEY": "optional",
        },
    }
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    try:
        from progress_lib import best_effort_script_patch

        best_effort_script_patch(
            company=args.company,
            phase="harvest",
            serp_added=len(people),
            status="running",
        )
    except Exception:
        pass
    return 0 if not errors else 0  # soft-fail on partial errors


if __name__ == "__main__":
    raise SystemExit(main())
