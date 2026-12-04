#!/usr/bin/env python3
"""Shared helpers for corporate email candidate generation and SMTP probes."""

from __future__ import annotations

import os
import random
import re
import smtplib
import socket
import time
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any, Iterable

PATTERN_NAMES = (
    "first.last",
    "firstlast",
    "f.last",
    "flast",
    "first.l",
    "first",
    "last.first",
    "first_last",
    "firstl",
)

DEFAULT_SLEEP = float(os.environ.get("OUTREACH_SMTP_SLEEP", "1.25") or "1.25")
SMTP_TIMEOUT = float(os.environ.get("OUTREACH_SMTP_TIMEOUT", "8") or "8")
HELO_DOMAIN = "verify.example.com"
MAIL_FROM = "verify@example.com"


def smtp_enabled() -> bool:
    raw = os.environ.get("OUTREACH_SMTP_ENABLED", "").strip().lower()
    if raw in {"0", "false", "off", "no"}:
        return False
    if raw in {"1", "true", "on", "yes"}:
        return True
    # Default: attempt SMTP; callers handle port-blocked / connect failures.
    return True


def probe_sleep(seconds: float | None = None) -> None:
    time.sleep(seconds if seconds is not None else DEFAULT_SLEEP)


def normalize_name_part(value: str) -> str:
    text = (value or "").strip()
    # Strip accents → ASCII
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    # Keep letters/digits; drop apostrophes; collapse other punctuation to nothing
    # for local-part pieces (hyphens kept — callers may strip if examples require).
    text = text.replace("'", "").replace("'", "")
    text = re.sub(r"[^a-z0-9\-]+", "", text)
    return text


def normalize_domain(domain: str) -> str:
    d = (domain or "").strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = d.split("/")[0]
    d = d.removeprefix("www.")
    return d


def local_part_for_pattern(first: str, last: str, pattern: str) -> str | None:
    f = normalize_name_part(first)
    l = normalize_name_part(last)
    if not f or not l:
        if pattern == "first" and f:
            return f
        return None
    fi = f[0]
    li = l[0]
    mapping = {
        "first.last": f"{f}.{l}",
        "firstlast": f"{f}{l}",
        "f.last": f"{fi}.{l}",
        "flast": f"{fi}{l}",
        "first.l": f"{f}.{li}",
        "first": f,
        "last.first": f"{l}.{f}",
        "first_last": f"{f}_{l}",
        "firstl": f"{f}{li}",
    }
    return mapping.get(pattern)


def generate_candidates(first: str, last: str, domain: str) -> list[dict[str, str]]:
    domain = normalize_domain(domain)
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for pattern in PATTERN_NAMES:
        local = local_part_for_pattern(first, last, pattern)
        if not local or not domain:
            continue
        email = f"{local}@{domain}"
        if email in seen:
            continue
        seen.add(email)
        out.append({"pattern": pattern, "email": email, "local": local, "domain": domain})
    return out


@dataclass
class MxResult:
    domain: str
    mx: list[str]
    primary_mx: str | None
    catch_all: str  # true | false | unknown
    error: str = ""
    smtp_enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def lookup_mx(domain: str) -> list[str]:
    domain = normalize_domain(domain)
    try:
        import dns.resolver  # type: ignore

        answers = dns.resolver.resolve(domain, "MX")
        records = sorted(
            ((r.preference, str(r.exchange).rstrip(".")) for r in answers),
            key=lambda t: t[0],
        )
        return [host for _, host in records if host and host != "."]
    except ImportError:
        pass
    except Exception:
        pass

    # Fallback: dig
    try:
        import subprocess

        proc = subprocess.run(
            ["dig", "+short", "MX", domain],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        pairs: list[tuple[int, str]] = []
        for ln in lines:
            parts = ln.split()
            if len(parts) >= 2 and parts[0].isdigit():
                host = parts[1].rstrip(".")
                if host and host != ".":
                    pairs.append((int(parts[0]), host))
        pairs.sort(key=lambda t: t[0])
        if pairs:
            return [h for _, h in pairs]
    except Exception:
        pass

    # Last resort: getaddrinfo on mail./smtp. prefixes is unreliable; return empty.
    return []


def _smtp_rcpt(mx_host: str, email: str) -> tuple[str, str]:
    """Return (status, detail) where status is accept|reject|unknown."""
    if not smtp_enabled():
        return "unknown", "smtp_disabled"
    smtp: smtplib.SMTP | None = None
    try:
        sock = socket.create_connection((mx_host, 25), timeout=SMTP_TIMEOUT)
        sock.settimeout(SMTP_TIMEOUT)
        smtp = smtplib.SMTP(timeout=SMTP_TIMEOUT)
        smtp.sock = sock
        code, msg = smtp.getreply()
        if code != 220:
            detail = msg.decode("utf-8", errors="replace") if isinstance(msg, bytes) else str(msg)
            return "unknown", f"banner:{code} {detail}".strip()
        try:
            smtp.ehlo(HELO_DOMAIN)
        except smtplib.SMTPException:
            smtp.helo(HELO_DOMAIN)
        code, _ = smtp.mail(f"<{MAIL_FROM}>")
        if code >= 400:
            return "unknown", f"mail_from:{code}"
        code, msg = smtp.rcpt(f"<{email}>")
        detail = msg.decode("utf-8", errors="replace") if isinstance(msg, bytes) else str(msg)
        if 200 <= code < 300:
            return "accept", f"{code} {detail}".strip()
        if code >= 500:
            return "reject", f"{code} {detail}".strip()
        return "unknown", f"{code} {detail}".strip()
    except (socket.timeout, TimeoutError) as e:
        return "unknown", f"timeout:{e}"
    except OSError as e:
        return "unknown", f"oserror:{e}"
    except smtplib.SMTPServerDisconnected as e:
        return "unknown", f"disconnected:{e}"
    except Exception as e:
        return "unknown", f"{type(e).__name__}:{e}"
    finally:
        if smtp is not None:
            try:
                smtp.close()
            except Exception:
                pass


def probe_mailbox(domain: str, email: str, mx_hosts: list[str] | None = None) -> dict[str, Any]:
    domain = normalize_domain(domain)
    hosts = mx_hosts if mx_hosts is not None else lookup_mx(domain)
    if not hosts:
        return {
            "email": email,
            "domain": domain,
            "status": "unknown",
            "detail": "no_mx",
            "mx": None,
        }
    primary = hosts[0]
    status, detail = _smtp_rcpt(primary, email)
    return {
        "email": email,
        "domain": domain,
        "status": status,
        "detail": detail,
        "mx": primary,
    }


def resolve_catch_all(domain: str, mx_hosts: list[str] | None = None) -> MxResult:
    domain = normalize_domain(domain)
    enabled = smtp_enabled()
    hosts = mx_hosts if mx_hosts is not None else lookup_mx(domain)
    if not hosts:
        return MxResult(
            domain=domain,
            mx=[],
            primary_mx=None,
            catch_all="unknown",
            error="no_mx",
            smtp_enabled=enabled,
        )
    if not enabled:
        return MxResult(
            domain=domain,
            mx=hosts,
            primary_mx=hosts[0],
            catch_all="unknown",
            error="smtp_disabled",
            smtp_enabled=False,
        )

    dummy = f"nonexistent_user_{random.randint(100000, 999999)}@{domain}"
    probe_sleep()
    result = probe_mailbox(domain, dummy, hosts)
    if result["status"] == "accept":
        catch_all = "true"
        err = ""
    elif result["status"] == "reject":
        catch_all = "false"
        err = ""
    else:
        catch_all = "unknown"
        err = result.get("detail") or "inconclusive"
    return MxResult(
        domain=domain,
        mx=hosts,
        primary_mx=hosts[0],
        catch_all=catch_all,
        error=err,
        smtp_enabled=enabled,
    )


def pick_sample(items: list[Any], n: int, seed: int | None = None) -> list[Any]:
    if n <= 0 or not items:
        return []
    rng = random.Random(seed)
    if len(items) <= n:
        return list(items)
    return rng.sample(items, n)


def pattern_from_email(email: str, first: str, last: str) -> str | None:
    email = email.strip().lower()
    if "@" not in email:
        return None
    local, _, domain = email.partition("@")
    for cand in generate_candidates(first, last, domain):
        if cand["local"] == local:
            return cand["pattern"]
    return None


def dump_json(obj: Any) -> str:
    import json

    return json.dumps(obj, indent=2, sort_keys=True) + "\n"
