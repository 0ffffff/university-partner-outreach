#!/usr/bin/env python3
"""Canonical company/org entity store for campaign dedupe.

Entity IDs:
  company:{primary_domain}   e.g. company:company1.example
  org:{org_domain_or_slug}   e.g. org:org.example or org:my-org
"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

DEFAULT_ENTITIES = "outreach-registry/entities.json"


def entities_path() -> Path:
    raw = os.environ.get("OUTREACH_ENTITIES_PATH", "").strip()
    return Path(raw) if raw else Path(DEFAULT_ENTITIES)


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on ``<path>.lock`` (no-op where fcntl is missing)."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def normalize_alias(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip()).lower()


def normalize_domain(value: str) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if "://" not in raw and "/" not in raw and " " not in raw and "." in raw:
        # bare domain
        return raw.removeprefix("www.")
    if "://" not in raw and re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", raw):
        return raw.removeprefix("www.")
    # URL or free text containing URL
    m = re.search(r"https?://[^\s]+", raw)
    if m:
        raw = m.group(0)
    if "://" not in raw:
        # try first token that looks like a domain
        for tok in re.split(r"[\s,;]+", raw):
            tok = tok.strip().lower().removeprefix("www.")
            if re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", tok):
                return tok
        return ""
    parsed = urlparse(raw if "://" in raw else "https://" + raw)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    return host


def company_entity_id(domain: str) -> str:
    d = normalize_domain(domain)
    if not d:
        raise ValueError("company entity requires a domain")
    return f"company:{d}"


def org_entity_id_from_domain(domain: str) -> str:
    d = normalize_domain(domain)
    if not d:
        raise ValueError("org entity requires a domain")
    return f"org:{d}"


def org_entity_id_from_text(org_text: str) -> str:
    """Prefer domain in text; else stable slug hash id."""
    import hashlib

    domain = normalize_domain(org_text)
    if domain:
        return org_entity_id_from_domain(domain)
    normalized = normalize_alias(org_text)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "-", normalized[:40]).strip("-") or "org"
    return f"org:{slug}-{digest}"


def normalize_org_entity_id(raw: str) -> str:
    """Normalize a forced org id to ``org:{slug}`` form."""
    s = raw.strip().lower()
    if s.startswith("org:"):
        s = s.removeprefix("org:")
    s = re.sub(r"[^a-z0-9._-]+", "-", s).strip("-._")
    if not s:
        raise ValueError("org entity_id requires a non-empty slug")
    return f"org:{s}"


def load_entities(path: Path | None = None) -> dict[str, Any]:
    path = path or entities_path()
    if not path.is_file():
        return {"version": 1, "companies": [], "orgs": []}
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"invalid entities format: {path}")
    data.setdefault("version", 1)
    data.setdefault("companies", [])
    data.setdefault("orgs", [])
    return data


def save_entities(data: dict[str, Any], path: Path | None = None) -> None:
    path = path or entities_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    tmp.replace(path)


def _find_company(data: dict[str, Any], *, name: str = "", domain: str = "") -> dict[str, Any] | None:
    alias = normalize_alias(name) if name else ""
    dom = normalize_domain(domain) if domain else ""
    for ent in data["companies"]:
        eid = ent.get("entity_id") or ""
        if dom and eid == f"company:{dom}":
            return ent
        if dom and normalize_domain(ent.get("domain") or "") == dom:
            return ent
        aliases = [normalize_alias(a) for a in (ent.get("aliases") or [])]
        if alias and (alias in aliases or alias == normalize_alias(ent.get("canonical_name") or "")):
            return ent
    return None


def _find_org(
    data: dict[str, Any],
    *,
    text: str = "",
    domain: str = "",
    entity_id: str = "",
) -> dict[str, Any] | None:
    if entity_id.strip():
        forced = normalize_org_entity_id(entity_id)
        for ent in data["orgs"]:
            if (ent.get("entity_id") or "") == forced:
                return ent
    alias = normalize_alias(text) if text else ""
    dom = normalize_domain(domain) if domain else normalize_domain(text)
    for ent in data["orgs"]:
        eid = ent.get("entity_id") or ""
        if dom and eid == f"org:{dom}":
            return ent
        if dom and normalize_domain(ent.get("domain") or "") == dom:
            return ent
        aliases = [normalize_alias(a) for a in (ent.get("aliases") or [])]
        if alias and (alias in aliases or alias == normalize_alias(ent.get("canonical_name") or "")):
            return ent
    return None


def resolve_company(
    name: str,
    domain: str = "",
    *,
    create: bool = True,
    path: Path | None = None,
    data: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Resolve/create a company entity.

    Pass a shared ``data`` dict and ``persist=False`` to batch many resolves,
    then call ``save_entities`` once (avoids N disk writes in registry filter).
    """
    data = load_entities(path) if data is None else data
    # Prefer exact alias match first so a wrong shared --domain cannot merge firms.
    ent = None
    if name.strip():
        ent = _find_company(data, name=name, domain="")
    if ent is None and domain:
        ent = _find_company(data, name="", domain=domain)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if ent is not None:
        aliases = list(ent.get("aliases") or [])
        alias = name.strip()
        if alias and normalize_alias(alias) not in [normalize_alias(a) for a in aliases]:
            # Only attach alias if domain matches or entity has no domain yet
            ent_dom = normalize_domain(ent.get("domain") or "")
            new_dom = normalize_domain(domain) if domain else ""
            if not new_dom or not ent_dom or new_dom == ent_dom:
                aliases.append(alias)
                ent["aliases"] = aliases
            elif new_dom and ent_dom and new_dom != ent_dom:
                # Name matched a different company's alias with conflicting domain — treat as unknown
                ent = None
        if ent is not None:
            if domain and not ent.get("domain"):
                ent["domain"] = normalize_domain(domain)
                ent["entity_id"] = company_entity_id(ent["domain"])
            ent["updated_at"] = now
            if persist:
                save_entities(data, path)
            return ent

    if not create:
        return {}

    dom = normalize_domain(domain)
    if not dom:
        # Cannot create stable company entity without domain — use placeholder slug
        slug = re.sub(r"[^a-z0-9]+", "-", normalize_alias(name))[:48].strip("-") or "unknown"
        entity_id = f"company:name-{slug}"
        dom = ""
    else:
        # If domain already exists under another canonical name, add alias there
        existing = _find_company(data, name="", domain=dom)
        if existing is not None:
            aliases = list(existing.get("aliases") or [])
            if name.strip() and normalize_alias(name) not in [normalize_alias(a) for a in aliases]:
                aliases.append(name.strip())
                existing["aliases"] = aliases
            existing["updated_at"] = now
            if persist:
                save_entities(data, path)
            return existing
        entity_id = company_entity_id(dom)

    ent = {
        "entity_id": entity_id,
        "canonical_name": name.strip() or dom,
        "domain": dom,
        "aliases": [a for a in [name.strip()] if a],
        "created_at": now,
        "updated_at": now,
    }
    data["companies"].append(ent)
    if persist:
        save_entities(data, path)
    return ent


def resolve_org(
    org_text: str,
    domain: str = "",
    *,
    entity_id: str = "",
    create: bool = True,
    path: Path | None = None,
    data: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    data = load_entities(path) if data is None else data
    forced_id = normalize_org_entity_id(entity_id) if entity_id.strip() else ""

    # Prefer forced id so reworded profiles stay on one entity.
    if forced_id:
        ent = _find_org(data, entity_id=forced_id)
    else:
        ent = _find_org(data, text=org_text, domain=domain)

    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    preview = re.sub(r"\s+", " ", org_text.strip())
    if len(preview) > 80:
        preview = preview[:77] + "..."

    if ent is not None:
        aliases = list(ent.get("aliases") or [])
        if org_text.strip() and normalize_alias(org_text) not in [
            normalize_alias(a) for a in aliases
        ]:
            aliases.append(org_text.strip())
            ent["aliases"] = aliases
        ent["updated_at"] = now
        if persist:
            save_entities(data, path)
        return ent

    if not create:
        return {}

    dom = normalize_domain(domain) or normalize_domain(org_text)
    if forced_id:
        new_entity_id = forced_id
    elif dom:
        new_entity_id = org_entity_id_from_domain(dom)
    else:
        new_entity_id = org_entity_id_from_text(org_text)

    ent = {
        "entity_id": new_entity_id,
        "canonical_name": preview or new_entity_id,
        "domain": dom,
        "aliases": [org_text.strip()] if org_text.strip() else [],
        "created_at": now,
        "updated_at": now,
    }
    data["orgs"].append(ent)
    if persist:
        save_entities(data, path)
    return ent
