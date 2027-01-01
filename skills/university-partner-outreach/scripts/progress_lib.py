"""Shared run-state helpers for outreach progress (status.json + company files).

Timestamps are Unix epoch seconds (int). The TUI / watchers are read-only
observers — writers use atomic JSON replaces. track.py is unrelated and must
never appear in progress state or UI.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

PHASES = (
    "org",
    "niche",
    "harvest",
    "filter",
    "pattern",
    "verify",
    "keepers",
    "deliver",
)

COMPANY_STATUSES = frozenset(
    {
        "queued",
        "running",
        "ok",
        "under-target",
        "fail-fast",
        "agent-failed",
        "missing-csv",
        "invalid-csv",
        "dry-run",
        "waiting-org",
    }
)

TERMINAL_COMPANY = frozenset(
    {
        "ok",
        "under-target",
        "fail-fast",
        "agent-failed",
        "missing-csv",
        "invalid-csv",
        "dry-run",
    }
)

RUN_STATES = frozenset({"waiting-org", "running", "completed"})

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def now_ts() -> int:
    return int(time.time())


def slugify(name: str) -> str:
    s = _SLUG_RE.sub("_", name.strip().lower()).strip("_")
    return s or "company"


def default_phases(active: str | None = None) -> list[dict[str, str]]:
    """Build phase checklist. active marks one phase; prior are done, rest pending."""
    out: list[dict[str, str]] = []
    seen_active = False
    for name in PHASES:
        if active is None:
            status = "pending"
        elif name == active:
            status = "active"
            seen_active = True
        elif not seen_active:
            status = "done"
        else:
            status = "pending"
        out.append({"id": name, "status": status})
    return out


def set_phase_list(phases: list[dict[str, str]], phase: str) -> list[dict[str, str]]:
    if phase not in PHASES:
        raise ValueError(f"unknown phase: {phase} (expected one of {PHASES})")
    return default_phases(phase)


def advance_phase_list(phases: list[dict[str, str]], phase: str) -> list[dict[str, str]]:
    """Move checklist forward to phase; never regress an already-later active/done phase."""
    if phase not in PHASES:
        raise ValueError(f"unknown phase: {phase} (expected one of {PHASES})")
    target_idx = PHASES.index(phase)
    current_idx = -1
    for ph in phases or []:
        st = ph.get("status")
        pid = ph.get("id")
        if pid not in PHASES:
            continue
        i = PHASES.index(pid)
        if st == "active":
            current_idx = max(current_idx, i)
        elif st == "done":
            current_idx = max(current_idx, i)
    if current_idx > target_idx:
        return list(phases) if phases else default_phases(PHASES[current_idx])
    return default_phases(phase)


def mark_phases_done_through(phases: list[dict[str, str]], phase: str) -> list[dict[str, str]]:
    """Mark phase and all prior as done; next as active if any."""
    if phase not in PHASES:
        raise ValueError(f"unknown phase: {phase}")
    idx = PHASES.index(phase)
    out: list[dict[str, str]] = []
    for i, name in enumerate(PHASES):
        if i <= idx:
            status = "done"
        elif i == idx + 1:
            status = "active"
        else:
            status = "pending"
        out.append({"id": name, "status": status})
    return out


def resolve_run_dir(path: str | Path | None = None) -> Path:
    if path:
        return Path(path).expanduser().resolve()
    env = os.environ.get("OUTREACH_PROGRESS_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    raise ValueError("run dir required (path arg or OUTREACH_PROGRESS_DIR)")


def companies_dir(run_dir: Path) -> Path:
    return run_dir / "companies"


def status_path(run_dir: Path) -> Path:
    return run_dir / "status.json"


def company_path(run_dir: Path, slug: str) -> Path:
    return companies_dir(run_dir) / f"{slug}.json"


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(raw)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def count_csv_rows(path: Path | str | None) -> int | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        with p.open(encoding="utf-8", newline="") as f:
            # skip header
            next(f, None)
            return sum(1 for line in f if line.strip())
    except OSError:
        return None


def empty_company(
    *,
    slug: str,
    name: str,
    status: str = "queued",
    phase: str | None = None,
    target_rows: int = 100,
) -> dict[str, Any]:
    if status not in COMPANY_STATUSES:
        raise ValueError(f"invalid company status: {status}")
    ts = now_ts()
    active = phase
    if status == "waiting-org":
        active = None
        phases = [{"id": p, "status": "pending"} for p in PHASES]
    elif status == "queued":
        phases = default_phases("org")
        active = "org"
    else:
        phases = default_phases(active or "org")
        active = active or "org"
    return {
        "schema_version": SCHEMA_VERSION,
        "slug": slug,
        "name": name,
        "status": status,
        "phase": active or "",
        "phases": phases,
        "target_rows": int(target_rows),
        "rows": 0,
        "harvest_raw": 0,
        "filter_kept": 0,
        "serp_added": 0,
        "verified_emails": 0,
        "pattern_derived": 0,
        "pattern": "",
        "pattern_confidence": "",
        "mail_domain": "",
        "catch_all": "",
        "blocker": "",
        "fail_fast_reason": "",
        "partial_csv": "",
        "final_csv": "",
        "updated_at": ts,
    }


def empty_status(
    *,
    run_id: str,
    kind: str,
    org: str = "",
    org_id: str = "",
    target_rows: int = 100,
    jobs: int = 1,
    state: str = "running",
    companies: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if kind not in ("campaign", "company"):
        raise ValueError("kind must be campaign|company")
    if state not in RUN_STATES:
        raise ValueError(f"invalid run state: {state}")
    ts = now_ts()
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "kind": kind,
        "org": org,
        "org_id": org_id,
        "target_rows": int(target_rows),
        "jobs": int(jobs),
        "started_at": ts,
        "updated_at": ts,
        "state": state,
        "companies": companies or [],
    }


def init_campaign(
    run_dir: Path,
    *,
    run_id: str,
    org: str,
    org_id: str = "",
    target_rows: int = 100,
    jobs: int = 3,
    companies: list[tuple[str, str]],
) -> dict[str, Any]:
    """companies: list of (display_name, slug)."""
    run_dir.mkdir(parents=True, exist_ok=True)
    companies_dir(run_dir).mkdir(parents=True, exist_ok=True)
    summaries: list[dict[str, Any]] = []
    for name, slug in companies:
        slug = slug or slugify(name)
        company = empty_company(slug=slug, name=name, status="queued", target_rows=target_rows)
        atomic_write_json(company_path(run_dir, slug), company)
        summaries.append(_company_summary(company))
    status = empty_status(
        run_id=run_id,
        kind="campaign",
        org=org,
        org_id=org_id,
        target_rows=target_rows,
        jobs=jobs,
        state="running",
        companies=summaries,
    )
    atomic_write_json(status_path(run_dir), status)
    return status


def init_company(
    run_dir: Path,
    *,
    run_id: str,
    company: str,
    slug: str = "",
    org: str = "",
    org_id: str = "",
    target_rows: int = 100,
    waiting_org: bool = False,
) -> dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    companies_dir(run_dir).mkdir(parents=True, exist_ok=True)
    slug = slug or slugify(company)
    st = "waiting-org" if waiting_org else "running"
    phase = None if waiting_org else "org"
    c = empty_company(
        slug=slug,
        name=company,
        status=st,
        phase=phase,
        target_rows=target_rows,
    )
    if waiting_org:
        c["phase"] = ""
        c["blocker"] = "Waiting for university org profile"
    atomic_write_json(company_path(run_dir, slug), c)
    status = empty_status(
        run_id=run_id,
        kind="company",
        org=org,
        org_id=org_id,
        target_rows=target_rows,
        jobs=1,
        state="waiting-org" if waiting_org else "running",
        companies=[_company_summary(c)],
    )
    atomic_write_json(status_path(run_dir), status)
    return status


def _company_summary(company: dict[str, Any]) -> dict[str, Any]:
    return {
        "slug": company.get("slug", ""),
        "name": company.get("name", ""),
        "status": company.get("status", "queued"),
        "rows": int(company.get("rows") or 0),
        "phase": company.get("phase") or "",
        "pattern": company.get("pattern") or "",
        "blocker": company.get("blocker") or "",
    }


def load_status(run_dir: Path) -> dict[str, Any] | None:
    return read_json(status_path(run_dir))


def load_company(run_dir: Path, slug: str) -> dict[str, Any] | None:
    return read_json(company_path(run_dir, slug))


def sync_status_from_companies(run_dir: Path) -> dict[str, Any] | None:
    status = load_status(run_dir)
    if not status:
        return None
    summaries: list[dict[str, Any]] = []
    for entry in status.get("companies") or []:
        slug = entry.get("slug") or ""
        company = load_company(run_dir, slug) if slug else None
        if company:
            summaries.append(_company_summary(company))
        else:
            summaries.append(entry)
    status["companies"] = summaries
    status["updated_at"] = now_ts()
    if status.get("state") != "waiting-org":
        if summaries and all(s.get("status") in TERMINAL_COMPANY for s in summaries):
            status["state"] = "completed"
        elif status.get("state") != "completed":
            status["state"] = "running"
    atomic_write_json(status_path(run_dir), status)
    return status


def patch_company(
    run_dir: Path,
    slug: str,
    *,
    status: str | None = None,
    phase: str | None = None,
    phase_done: str | None = None,
    advance_phase: bool = False,
    blocker: str | None = None,
    clear_blocker: bool = False,
    fail_fast_reason: str | None = None,
    pattern: str | None = None,
    pattern_confidence: str | None = None,
    mail_domain: str | None = None,
    catch_all: str | None = None,
    harvest_raw: int | None = None,
    filter_kept: int | None = None,
    serp_added: int | None = None,
    verified_emails: int | None = None,
    pattern_derived: int | None = None,
    rows: int | None = None,
    partial_csv: str | None = None,
    final_csv: str | None = None,
    name: str | None = None,
    sync_rollup: bool = True,
) -> dict[str, Any]:
    company = load_company(run_dir, slug)
    if not company:
        company = empty_company(slug=slug, name=name or slug)
    if name:
        company["name"] = name
    if status is not None:
        if status not in COMPANY_STATUSES:
            raise ValueError(f"invalid company status: {status}")
        company["status"] = status
    if phase is not None:
        if advance_phase:
            company["phases"] = advance_phase_list(company.get("phases") or [], phase)
            # Reflect active phase after monotonic advance
            active = next(
                (p["id"] for p in company["phases"] if p.get("status") == "active"),
                "",
            )
            company["phase"] = active or phase
        else:
            company["phases"] = set_phase_list(company.get("phases") or [], phase)
            company["phase"] = phase
    if phase_done is not None:
        company["phases"] = mark_phases_done_through(company.get("phases") or [], phase_done)
        nxt = next((p["id"] for p in company["phases"] if p["status"] == "active"), "")
        company["phase"] = nxt or phase_done
    if blocker is not None:
        company["blocker"] = blocker
    if clear_blocker:
        company["blocker"] = ""
    if fail_fast_reason is not None:
        company["fail_fast_reason"] = fail_fast_reason
        company["status"] = "fail-fast"
        company["blocker"] = fail_fast_reason
    for key, val in (
        ("pattern", pattern),
        ("pattern_confidence", pattern_confidence),
        ("mail_domain", mail_domain),
        ("catch_all", catch_all),
        ("partial_csv", partial_csv),
        ("final_csv", final_csv),
    ):
        if val is not None:
            # Watchers run from other folders, so a relative path would not resolve
            if key.endswith("_csv") and val:
                val = str(Path(val).expanduser().absolute())
            company[key] = val
    for key, val in (
        ("harvest_raw", harvest_raw),
        ("filter_kept", filter_kept),
        ("serp_added", serp_added),
        ("verified_emails", verified_emails),
        ("pattern_derived", pattern_derived),
        ("rows", rows),
    ):
        if val is not None:
            company[key] = int(val)

    # Prefer live CSV counts when paths exist
    derived = count_csv_rows(company.get("final_csv"))
    if derived is None:
        derived = count_csv_rows(company.get("partial_csv"))
    if derived is not None:
        company["rows"] = derived

    company["updated_at"] = now_ts()
    atomic_write_json(company_path(run_dir, slug), company)
    if sync_rollup:
        sync_status_from_companies(run_dir)
    return company


def complete_run(run_dir: Path) -> dict[str, Any] | None:
    """Mark completed only when every company is terminal (never force while running)."""
    status = sync_status_from_companies(run_dir)
    if not status:
        return None
    companies = status.get("companies") or []
    if companies and all(c.get("status") in TERMINAL_COMPANY for c in companies):
        status["state"] = "completed"
    elif status.get("state") != "waiting-org":
        status["state"] = "running"
    status["updated_at"] = now_ts()
    atomic_write_json(status_path(run_dir), status)
    return status


def run_dir_fingerprint(run_dir: Path) -> tuple[Any, ...]:
    """Cheap change detector over status, company JSON, and referenced CSVs."""
    parts: list[tuple[str, int, int]] = []
    if not run_dir.is_dir():
        return tuple(parts)
    for path in sorted(run_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        parts.append((str(path.relative_to(run_dir)), st.st_mtime_ns, st.st_size))
    status = load_status(run_dir) or {}
    for entry in status.get("companies") or []:
        slug = entry.get("slug") or ""
        company = load_company(run_dir, slug) if slug else None
        if not company:
            continue
        for key in ("partial_csv", "final_csv"):
            raw = company.get(key) or ""
            if not raw:
                continue
            p = Path(raw)
            if not p.is_file():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            parts.append((f"csv:{p}", st.st_mtime_ns, st.st_size))
    return tuple(parts)


def enrich_for_display(run_dir: Path) -> dict[str, Any] | None:
    """Load status + companies with CSV-derived row counts (read-only view model)."""
    status = load_status(run_dir)
    if not status:
        return None
    companies_out: list[dict[str, Any]] = []
    for entry in status.get("companies") or []:
        slug = entry.get("slug") or ""
        company = load_company(run_dir, slug) if slug else None
        if not company:
            companies_out.append({**entry, "detail": None})
            continue
        rows = count_csv_rows(company.get("final_csv"))
        if rows is None:
            rows = count_csv_rows(company.get("partial_csv"))
        if rows is not None:
            company = {**company, "rows": rows}
            entry = {**_company_summary(company)}
        companies_out.append({**entry, "detail": company})
    return {**status, "run_dir": str(run_dir), "companies": companies_out}


def is_run_terminal(status: dict[str, Any]) -> bool:
    """Terminal only when every company is terminal — ignore a stale completed flag."""
    companies = status.get("companies") or []
    if not companies:
        return status.get("state") == "completed"
    return all((c.get("status") in TERMINAL_COMPANY) for c in companies)


def progress_dir_from_env() -> Path | None:
    raw = os.environ.get("OUTREACH_PROGRESS_DIR", "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def best_effort_script_patch(
    *,
    slug: str | None = None,
    company: str | None = None,
    **fields: Any,
) -> None:
    """No-op unless OUTREACH_PROGRESS_DIR is set. Never raises to callers.

    Resolves company via explicit args, then OUTREACH_COMPANY_SLUG /
    OUTREACH_COMPANY_NAME, then single-company status.json fallback.
    Script-driven phase updates are monotonic (advance_phase=True) so a late
    harvest cannot rewind the checklist.
    """
    try:
        run_dir = progress_dir_from_env()
        if not run_dir:
            return
        env_slug = os.environ.get("OUTREACH_COMPANY_SLUG", "").strip()
        env_name = os.environ.get("OUTREACH_COMPANY_NAME", "").strip()
        s = slug or env_slug or (slugify(company) if company else "")
        if not s and env_name:
            s = slugify(env_name)
        name = company or env_name or None
        if not s:
            status = load_status(run_dir)
            comps = (status or {}).get("companies") or []
            if len(comps) == 1:
                s = comps[0].get("slug") or ""
                if not name:
                    name = comps[0].get("name") or None
        if not s:
            return
        if fields.get("phase") is not None and "advance_phase" not in fields:
            fields = {**fields, "advance_phase": True}
        patch_company(run_dir, s, name=name, **fields)
    except Exception:
        pass


# --- demo fixtures ---------------------------------------------------------

DEMO_SCENARIOS = (
    "mid-run",
    "single-progress",
    "fail-fast",
    "complete",
    "waiting-org",
)


def write_demo(run_dir: Path, scenario: str) -> Path:
    if scenario not in DEMO_SCENARIOS:
        raise ValueError(f"unknown scenario: {scenario} (expected {DEMO_SCENARIOS})")
    run_dir = run_dir.resolve()
    if run_dir.exists():
        # wipe prior demo contents carefully
        for p in sorted(run_dir.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
    run_dir.mkdir(parents=True, exist_ok=True)

    if scenario == "mid-run":
        init_campaign(
            run_dir,
            run_id="demo-mid-run",
            org="Bits & Bytes SWE Club",
            org_id="bits-bytes",
            target_rows=100,
            jobs=3,
            companies=[
                ("Okta", "okta"),
                ("Stripe", "stripe"),
                ("HubSpot", "hubspot"),
                ("Notion", "notion"),
                ("GitLab", "gitlab"),
                ("Zapier", "zapier"),
                ("Twilio", "twilio"),
            ],
        )
        patch_company(
            run_dir,
            "okta",
            status="running",
            phase="filter",
            harvest_raw=19,
            filter_kept=2,
            rows=18,
            partial_csv="",
        )
        # fake rows via company field only
        c = load_company(run_dir, "okta")
        assert c
        c["rows"] = 18
        c["updated_at"] = now_ts()
        atomic_write_json(company_path(run_dir, "okta"), c)

        patch_company(
            run_dir,
            "stripe",
            status="running",
            phase="pattern",
            harvest_raw=54,
            filter_kept=22,
            serp_added=19,
            verified_emails=3,
            pattern_derived=38,
            pattern="first@",
            pattern_confidence="medium",
            mail_domain="stripe.com",
            catch_all="yes",
        )
        c = load_company(run_dir, "stripe")
        assert c
        c["rows"] = 41
        atomic_write_json(company_path(run_dir, "stripe"), c)

        patch_company(
            run_dir,
            "hubspot",
            status="running",
            phase="keepers",
            pattern="flast",
            pattern_confidence="high",
            mail_domain="hubspot.com",
        )
        c = load_company(run_dir, "hubspot")
        assert c
        c["rows"] = 67
        atomic_write_json(company_path(run_dir, "hubspot"), c)

        patch_company(
            run_dir,
            "gitlab",
            status="ok",
            phase_done="deliver",
            pattern="first@",
            pattern_confidence="high",
        )
        c = load_company(run_dir, "gitlab")
        assert c
        c["rows"] = 102
        c["phase"] = "deliver"
        c["phases"] = [{"id": p, "status": "done"} for p in PHASES]
        atomic_write_json(company_path(run_dir, "gitlab"), c)

        patch_company(
            run_dir,
            "zapier",
            status="fail-fast",
            fail_fast_reason="no pattern lock + 0 verified",
            phase="pattern",
        )
        sync_status_from_companies(run_dir)

    elif scenario == "single-progress":
        init_company(
            run_dir,
            run_id="demo-single",
            company="Stripe",
            slug="stripe",
            org="Bits & Bytes SWE Club",
            org_id="bits-bytes",
            target_rows=100,
        )
        patch_company(
            run_dir,
            "stripe",
            status="running",
            phase="pattern",
            harvest_raw=54,
            filter_kept=22,
            serp_added=19,
            verified_emails=3,
            pattern_derived=38,
            pattern="first@",
            pattern_confidence="medium",
            mail_domain="stripe.com",
            catch_all="yes",
            partial_csv="",
        )
        c = load_company(run_dir, "stripe")
        assert c
        c["rows"] = 41
        atomic_write_json(company_path(run_dir, "stripe"), c)
        sync_status_from_companies(run_dir)

    elif scenario == "fail-fast":
        init_company(
            run_dir,
            run_id="demo-fail-fast",
            company="Acme Labs",
            slug="acme_labs",
            org="Bits & Bytes SWE Club",
            target_rows=100,
        )
        patch_company(
            run_dir,
            "acme_labs",
            status="fail-fast",
            phase="pattern",
            harvest_raw=40,
            filter_kept=14,
            fail_fast_reason="No evidence-backed pattern lock; zero verified @acmelabs.com emails",
            final_csv="",
        )
        c = load_company(run_dir, "acme_labs")
        assert c
        c["phases"] = default_phases("pattern")
        for ph in c["phases"]:
            if ph["id"] in ("org", "niche", "harvest", "filter"):
                ph["status"] = "done"
            elif ph["id"] == "pattern":
                ph["status"] = "active"
        c["rows"] = 0
        atomic_write_json(company_path(run_dir, "acme_labs"), c)
        sync_status_from_companies(run_dir)
        complete_run(run_dir)

    elif scenario == "complete":
        names = [
            ("Okta", "okta", "ok", 102),
            ("Stripe", "stripe", "ok", 100),
            ("HubSpot", "hubspot", "ok", 105),
            ("Notion", "notion", "under-target", 74),
            ("GitLab", "gitlab", "ok", 110),
            ("Zapier", "zapier", "fail-fast", 0),
            ("Twilio", "twilio", "ok", 101),
            ("DigitalOcean", "digitalocean", "under-target", 81),
            ("HashiCorp", "hashicorp", "ok", 100),
            ("Datadog", "datadog", "ok", 103),
            ("Cloudflare", "cloudflare", "ok", 100),
            ("Figma", "figma", "ok", 100),
        ]
        init_campaign(
            run_dir,
            run_id="demo-complete",
            org="Bits & Bytes SWE Club",
            org_id="bits-bytes",
            target_rows=100,
            jobs=3,
            companies=[(n, s) for n, s, _, _ in names],
        )
        for name, slug, st, rows in names:
            kwargs: dict[str, Any] = {"status": st, "phase_done": "deliver"}
            if st == "fail-fast":
                kwargs = {
                    "status": "fail-fast",
                    "fail_fast_reason": "no pattern + 0 verified",
                    "phase": "pattern",
                }
            patch_company(run_dir, slug, name=name, sync_rollup=False, **kwargs)
            c = load_company(run_dir, slug)
            assert c
            c["rows"] = rows
            if st != "fail-fast":
                c["phases"] = [{"id": p, "status": "done"} for p in PHASES]
                c["phase"] = "deliver"
            atomic_write_json(company_path(run_dir, slug), c)
        complete_run(run_dir)

    elif scenario == "waiting-org":
        init_company(
            run_dir,
            run_id="demo-waiting-org",
            company="Stripe",
            slug="stripe",
            waiting_org=True,
            target_rows=100,
        )

    return run_dir
