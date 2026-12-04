#!/usr/bin/env python3
"""Harvest name/title candidates from a company's public site (about/team/news/blog).

Writes JSONL records: name, title, source_url, date, company, domain.
Best-effort HTML heuristics — not a full SPA renderer.
"""

from __future__ import annotations

import argparse
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from email_lib import normalize_domain  # noqa: E402

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
TIMEOUT = 20.0
_SSL_CONTEXT: ssl.SSLContext | None = None

DEFAULT_PATHS = (
    "/about",
    "/about-us",
    "/about/team",
    "/about/leadership",
    "/team",
    "/leadership",
    "/company",
    "/company/team",
    "/company/leadership",
    "/people",
    "/news",
    "/newsroom",
    "/press",
    "/blog",
)

# "Jane Doe, Director of X" / "Jane Doe — VP, Partnerships"
NAME_TITLE_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z'\-]+){1,3})\b\s*[,–—\-|:]\s*([A-Z][^.\n|]{2,100})"
)
# Leadership cards often end with "Learn more" between people
TITLE_START = (
    r"(?:Chief|President|Vice\s+President|Executive\s+Vice\s+President|"
    r"Senior\s+Vice\s+President|EVP|SVP|VP|Director|Head\s+of|"
    r"Managing\s+Director|General\s+Manager|Partner|Co-?Founder|CEO|CTO|CFO|COO)"
)
TITLE_WORD = re.compile(
    r"^(?:Chief|President|Vice|Executive|Senior|EVP|SVP|VP|Director|Head|"
    r"Managing|General|Partner|Co-?Founder|CEO|CTO|CFO|COO|Officer|of|and|the)$",
    re.I,
)
TITLE_HINTS = re.compile(
    r"\b(CEO|CTO|CFO|COO|Chief|President|Vice\s+President|VP|SVP|EVP|"
    r"Director|Managing\s+Director|Manager|Head\s+of|Partner|Principal|"
    r"Engineer|Recruiter|Advocate|Scientist|Counsel|Lead|Officer)\b",
    re.I,
)
NAV_NOISE = re.compile(
    r"\b(Resources|Support|Community|Developers|Products|Solutions|Cookie|"
    r"Privacy|Terms|Access Gateway|Universal Directory|Free Trial)\b",
    re.I,
)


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
    ctx = ssl.create_default_context()
    cafile = ssl.get_default_verify_paths().cafile
    if not cafile or not Path(cafile).is_file():
        for candidate in (
            "/etc/ssl/cert.pem",
            "/etc/ssl/certs/ca-certificates.crt",
            "/Library/Frameworks/Python.framework/Versions/3.14/etc/openssl/cert.pem",
        ):
            if Path(candidate).is_file():
                _SSL_CONTEXT = ssl.create_default_context(cafile=candidate)
                return _SSL_CONTEXT
    _SSL_CONTEXT = ctx
    return _SSL_CONTEXT


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self.parts: list[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = data.strip()
        if not text:
            return
        if self._in_title and not self.title:
            self.title = text
        self.parts.append(text)


def fetch(url: str) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            body = raw.decode(charset, errors="replace")
            final = resp.geturl()
            return getattr(resp, "status", 200), body, final
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return e.code, body, url
    except Exception as e:
        return 0, f"{type(e).__name__}:{e}", url


def extract_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    return parser.title, "\n".join(parser.parts)


def _person_row(
    name: str, title: str, source_url: str, company: str, domain: str
) -> dict | None:
    name = re.sub(r"\s+", " ", name).strip()
    title = re.sub(r"\s+", " ", title).strip(" ,;|-")
    title = re.sub(r"\s+Learn more.*$", "", title, flags=re.I).strip()
    if len(name.split()) < 2 or len(name.split()) > 4:
        return None
    if not TITLE_HINTS.search(title):
        return None
    if len(title) < 3 or len(title) > 120:
        return None
    if NAV_NOISE.search(name) or NAV_NOISE.search(title):
        return None
    if re.search(r"\b(Board|Directors?|Chairman|Chairperson)\b", name, re.I):
        return None
    # Outside directors often list other company CEOs — keep only if title doesn't name another firm
    if re.search(r",\sInc\b|\bGlobal,?\sInc\b|\bat\s+[A-Z]", title):
        if not re.search(rf"\b{re.escape(company)}\b", title, re.I):
            return None
    if title.lower() in {"cookie policy", "privacy policy", "terms of service"}:
        return None
    parts = name.split()
    return {
        "first_name": parts[0],
        "last_name": parts[-1],
        "name": name,
        "title": title,
        "company": company,
        "domain": domain,
        "source_url": source_url,
        "date": "",
        "source": "company_site",
    }


def parse_people_from_text(text: str, source_url: str, company: str, domain: str) -> list[dict]:
    people: list[dict] = []
    seen: set[tuple[str, str]] = set()
    flat = re.sub(r"\s+", " ", text)

    def add(name: str, title: str) -> None:
        row = _person_row(name, title, source_url, company, domain)
        if not row:
            return
        key = (row["first_name"].lower(), row["last_name"].lower())
        if key in seen:
            return
        seen.add(key)
        people.append(row)

    def name_from_prefix(prefix: str) -> str | None:
        words = [w for w in prefix.strip(" .|-").split() if re.match(r"^[A-Z][a-zA-Z'\-]+$", w)]
        # Drop trailing title-ish tokens that snuck into the name side
        while words and TITLE_WORD.match(words[-1]):
            words.pop()
        # Keep last 2–3 person-name tokens
        words = [w for w in words if not TITLE_WORD.match(w)]
        if len(words) < 2:
            return None
        return " ".join(words[-3:])

    chunks = re.split(r"\s+(?:Learn|Read)\s+more\s+", flat, flags=re.I)
    title_finder = re.compile(rf"\b({TITLE_START})\b(.*)$", re.I)
    for chunk in chunks:
        chunk = chunk.strip(" .|-")
        if len(chunk) < 8:
            continue
        m = title_finder.search(chunk)
        if not m:
            continue
        title = (m.group(1) + m.group(2)).strip()
        # Prefer the leftmost title start so "President and Chief…" keeps full title
        # but name is everything before that leftmost match among late-chunk candidates.
        # Re-find earliest title token after the putative name region (last 80 chars).
        window = chunk
        matches = list(re.finditer(rf"\b({TITLE_START})\b", window, re.I))
        if not matches:
            continue
        # Use the first title token that leaves a plausible name before it
        chosen = None
        for tm in matches:
            name = name_from_prefix(window[: tm.start()])
            if name:
                title = window[tm.start() :].strip()
                chosen = name
                break
        if chosen:
            add(chosen, title)

    for m in NAME_TITLE_RE.finditer(flat):
        add(m.group(1), m.group(2))
    return people


def discover_sitemap_urls(base: str, limit: int = 40) -> list[str]:
    urls: list[str] = []
    for path in ("/sitemap.xml", "/sitemap_index.xml"):
        code, body, _ = fetch(urllib.parse.urljoin(base, path))
        if code != 200 or "<url" not in body.lower():
            continue
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            continue
        for loc in root.iter():
            if loc.tag.endswith("loc") and loc.text:
                u = loc.text.strip()
                if any(
                    k in u.lower()
                    for k in ("about", "team", "leadership", "news", "press", "blog", "people")
                ):
                    urls.append(u)
                if len(urls) >= limit:
                    return urls
    return urls


def candidate_urls(
    domain: str,
    base_url: str | None,
    extra: Iterable[str],
    *,
    max_pages: int,
) -> list[str]:
    """Build fetch list for a single site root (no www+apex double crawl)."""
    domain = normalize_domain(domain)
    if base_url:
        base = base_url.rstrip("/")
        if not base.startswith("http"):
            base = "https://" + base
    else:
        # Prefer www; pass --base-url https://example.com when apex-only.
        base = f"https://www.{domain}"

    out: list[str] = [base]
    for path in DEFAULT_PATHS:
        out.append(base.rstrip("/") + path)
    out.extend(discover_sitemap_urls(base))
    out.extend(extra)

    seen: set[str] = set()
    uniq: list[str] = []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
        if len(uniq) >= max_pages:
            break
    return uniq


def harvest(domain: str, company: str, base_url: str | None, extra: list[str], max_pages: int) -> list[dict]:
    urls = candidate_urls(domain, base_url, extra, max_pages=max_pages)
    people: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for url in urls:
        code, body, final = fetch(url)
        if code != 200 or len(body) < 200:
            continue
        if body.lstrip().startswith("{") or "application/json" in body[:100].lower():
            continue
        _, text = extract_text(body)
        for person in parse_people_from_text(text, final, company, normalize_domain(domain)):
            key = (person["first_name"].lower(), person["last_name"].lower())
            if key in seen:
                continue
            seen.add(key)
            people.append(person)
    return people


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--domain", required=True)
    p.add_argument("--company", required=True)
    p.add_argument("--base-url", default="", help="Override site root (https://...)")
    p.add_argument("--url", action="append", default=[], help="Extra pages to fetch")
    p.add_argument("--max-pages", type=int, default=25)
    p.add_argument("-o", "--output", type=Path, required=True)
    args = p.parse_args()

    people = harvest(
        domain=args.domain,
        company=args.company,
        base_url=args.base_url or None,
        extra=list(args.url),
        max_pages=args.max_pages,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        for row in people:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    summary = {"domain": normalize_domain(args.domain), "company": args.company, "count": len(people), "output": str(args.output)}
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    try:
        from progress_lib import best_effort_script_patch

        best_effort_script_patch(
            company=args.company,
            phase="harvest",
            harvest_raw=len(people),
            status="running",
        )
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
