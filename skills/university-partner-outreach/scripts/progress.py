#!/usr/bin/env python3
"""Outreach run progress: init / patch / watch / demo.

Watch is a read-only observer (gh run watch + picobot style). It redraws when
run-dir files change (mtime fingerprint), not on a fixed cadence. track.py is
not part of this surface.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from progress_lib import (  # noqa: E402
    DEMO_SCENARIOS,
    PHASES,
    TERMINAL_COMPANY,
    complete_run,
    enrich_for_display,
    init_campaign,
    init_company,
    is_run_terminal,
    patch_company,
    run_dir_fingerprint,
    slugify,
    sync_status_from_companies,
    write_demo,
)

DEFAULT_REPO_RUNS = Path("outreach-runs")


def _try_rich():
    try:
        from rich.console import Console
        from rich.live import Live
        from rich.panel import Panel
        from rich.progress import BarColumn, Progress, TextColumn
        from rich.table import Table
        from rich.text import Text

        return {
            "Console": Console,
            "Live": Live,
            "Panel": Panel,
            "Progress": Progress,
            "BarColumn": BarColumn,
            "TextColumn": TextColumn,
            "Table": Table,
            "Text": Text,
        }
    except ImportError:
        return None


STATUS_GLYPH = {
    "queued": "○",
    "running": "●",
    "ok": "✓",
    "under-target": "△",
    "fail-fast": "✕",
    "agent-failed": "✕",
    "missing-csv": "✕",
    "invalid-csv": "✕",
    "dry-run": "◇",
    "waiting-org": "…",
}

# Display order: active work first, then queued, then outcomes, failures last.
STATUS_SORT_ORDER = {
    "running": 0,
    "waiting-org": 1,
    "queued": 2,
    "ok": 3,
    "dry-run": 4,
    "under-target": 5,
    "fail-fast": 6,
    "missing-csv": 7,
    "invalid-csv": 7,
    "agent-failed": 8,
}

PHASE_GLYPH = {"done": "✓", "active": "●", "pending": "○"}


def _sorted_companies(companies: list) -> list:
    """Sort by status priority, then company name (case-insensitive)."""
    return sorted(
        companies,
        key=lambda c: (
            STATUS_SORT_ORDER.get(str(c.get("status") or ""), 99),
            str(c.get("name") or c.get("slug") or "").lower(),
        ),
    )


def _bar(done: int, total: int, width: int = 24) -> str:
    if total <= 0:
        total = 1
    filled = max(0, min(width, int(round(width * done / total))))
    return "█" * filled + "░" * (width - filled)


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "—"
    try:
        return time.strftime("%H:%M:%S", time.localtime(int(ts)))
    except (OverflowError, OSError, ValueError):
        return str(ts)


def _pick_detail(view: dict) -> dict | None:
    companies = _sorted_companies(view.get("companies") or [])
    for c in companies:
        if c.get("status") == "running" and c.get("detail"):
            return c["detail"]
    for c in companies:
        if c.get("detail"):
            return c["detail"]
    return None


def render_plain(view: dict) -> str:
    lines: list[str] = []
    kind = view.get("kind", "?")
    org = view.get("org") or "(no org)"
    run_id = view.get("run_id", "")
    state = view.get("state", "")
    target = int(view.get("target_rows") or 0)
    jobs = int(view.get("jobs") or 1)
    companies = _sorted_companies(view.get("companies") or [])

    done_n = sum(1 for c in companies if c.get("status") in TERMINAL_COMPANY)
    total_n = len(companies) or 1
    rows_sum = sum(int(c.get("rows") or 0) for c in companies)

    lines.append(f"Outreach Run  {run_id}  [{kind}]  state={state}")
    lines.append(f"Org: {org}  ·  target {target}/company  ·  jobs {jobs}  ·  {done_n}/{total_n} done")
    lines.append(f"{_bar(done_n, total_n)}  {int(100 * done_n / total_n)}%")
    lines.append("")

    if view.get("state") == "waiting-org" or (
        kind == "company" and companies and companies[0].get("status") == "waiting-org"
    ):
        lines.append("Waiting for university org profile")
        lines.append("Link, file, or short description · row target (default 100+)")
        if companies:
            lines.append(f"Company: {companies[0].get('name', '')}")
        return "\n".join(lines)

    if kind == "campaign" or len(companies) > 1:
        lines.append(f"{'':1}{'Company':18} {'Status':14} {'Phase':12} {'Rows':12} Pattern")
        for c in companies:
            g = STATUS_GLYPH.get(c.get("status", ""), "?")
            rows = f"{int(c.get('rows') or 0)} / {target}"
            lines.append(
                f"{g} {str(c.get('name') or c.get('slug') or ''):18.18} "
                f"{str(c.get('status') or ''):14.14} "
                f"{str(c.get('phase') or '—'):12.12} "
                f"{rows:12} "
                f"{c.get('pattern') or '—'}"
            )
        lines.append("")

    detail = _pick_detail(view)
    if detail:
        lines.append(f"Selected: {detail.get('name') or detail.get('slug')}")
        lines.append(
            f"Rows  {_bar(int(detail.get('rows') or 0), int(detail.get('target_rows') or target))}  "
            f"{int(detail.get('rows') or 0)} / {int(detail.get('target_rows') or target)}"
        )
        phase_bits = []
        for ph in detail.get("phases") or []:
            g = PHASE_GLYPH.get(ph.get("status"), "?")
            phase_bits.append(f"{g} {ph.get('id')}")
        if phase_bits:
            lines.append("Phases  " + "  ".join(phase_bits))
        lines.append(
            f"harvest={detail.get('harvest_raw', 0)}  filter={detail.get('filter_kept', 0)}  "
            f"serp={detail.get('serp_added', 0)}  verified={detail.get('verified_emails', 0)}  "
            f"pattern_derived={detail.get('pattern_derived', 0)}"
        )
        if detail.get("pattern"):
            lines.append(
                f"pattern={detail.get('pattern')}  conf={detail.get('pattern_confidence') or '—'}  "
                f"domain={detail.get('mail_domain') or '—'}  catch_all={detail.get('catch_all') or '—'}"
            )
        if detail.get("blocker") or detail.get("fail_fast_reason"):
            lines.append(f"blocker: {detail.get('blocker') or detail.get('fail_fast_reason')}")
        lines.append(f"updated {_fmt_ts(detail.get('updated_at'))}")

    if state == "completed":
        ok = sum(1 for c in companies if c.get("status") == "ok")
        under = sum(1 for c in companies if c.get("status") == "under-target")
        fail = sum(
            1
            for c in companies
            if c.get("status") in {"fail-fast", "agent-failed", "missing-csv", "invalid-csv"}
        )
        lines.append("")
        lines.append(
            f"COMPLETE  ok={ok}  under-target={under}  failed={fail}  rows_written={rows_sum}"
        )

    return "\n".join(lines)


def render_rich(view: dict, rich: dict):
    Table = rich["Table"]
    Panel = rich["Panel"]
    Text = rich["Text"]
    from rich.console import Group

    kind = view.get("kind", "?")
    org = view.get("org") or "(no org)"
    run_id = view.get("run_id", "")
    state = view.get("state", "")
    target = int(view.get("target_rows") or 0)
    jobs = int(view.get("jobs") or 1)
    companies = _sorted_companies(view.get("companies") or [])
    done_n = sum(1 for c in companies if c.get("status") in TERMINAL_COMPANY)
    total_n = max(1, len(companies))
    pct = int(100 * done_n / total_n)

    header = Text()
    header.append(f"Outreach Run  ", style="bold")
    header.append(f"{run_id}", style="cyan")
    header.append(f"  [{kind}]  ")
    header.append(f"{state}", style="bold yellow" if state == "running" else "bold")
    header.append(
        f"\nOrg: {org}  ·  target {target}/company  ·  jobs {jobs}  ·  {done_n}/{len(companies)} done\n"
    )
    header.append(f"{_bar(done_n, total_n)}  {pct}%")

    if view.get("state") == "waiting-org" or (
        kind == "company" and companies and companies[0].get("status") == "waiting-org"
    ):
        body = Text()
        body.append("\nWaiting for university org profile\n\n", style="bold")
        body.append("Link, file, or short description · row target (default 100+)\n")
        if companies:
            body.append(f"\nCompany: {companies[0].get('name', '')}")
        return Panel(Group(header, body), title="progress", border_style="blue")

    parts = [header]

    if kind == "campaign" or len(companies) > 1:
        table = Table(expand=True, show_edge=False, pad_edge=False)
        table.add_column("", width=1)
        table.add_column("Company", style="bold")
        table.add_column("Status")
        table.add_column("Phase")
        table.add_column("Rows", justify="right")
        table.add_column("Pattern")
        for c in companies:
            st = c.get("status") or ""
            style = {
                "running": "cyan",
                "ok": "green",
                "under-target": "yellow",
                "fail-fast": "red",
                "agent-failed": "red",
                "missing-csv": "red",
                "invalid-csv": "red",
                "queued": "dim",
            }.get(st, "")
            table.add_row(
                STATUS_GLYPH.get(st, "?"),
                str(c.get("name") or c.get("slug") or ""),
                Text(st, style=style),
                str(c.get("phase") or "—"),
                f"{int(c.get('rows') or 0)} / {target}",
                str(c.get("pattern") or "—"),
            )
        parts.append(Text(""))
        parts.append(table)

    detail = _pick_detail(view)
    if detail:
        dlines = Text()
        dlines.append(f"\nSelected: {detail.get('name') or detail.get('slug')}\n", style="bold")
        dlines.append(
            f"Rows  {_bar(int(detail.get('rows') or 0), int(detail.get('target_rows') or target))}  "
            f"{int(detail.get('rows') or 0)} / {int(detail.get('target_rows') or target)}\n"
        )
        for ph in detail.get("phases") or []:
            g = PHASE_GLYPH.get(ph.get("status"), "?")
            style = {"done": "green", "active": "cyan", "pending": "dim"}.get(ph.get("status"), "")
            dlines.append(f"{g} {ph.get('id')}  ", style=style)
        dlines.append("\n")
        dlines.append(
            f"harvest={detail.get('harvest_raw', 0)}  filter={detail.get('filter_kept', 0)}  "
            f"serp={detail.get('serp_added', 0)}  verified={detail.get('verified_emails', 0)}  "
            f"pattern_derived={detail.get('pattern_derived', 0)}\n"
        )
        if detail.get("pattern"):
            dlines.append(
                f"pattern={detail.get('pattern')}  conf={detail.get('pattern_confidence') or '—'}  "
                f"domain={detail.get('mail_domain') or '—'}  catch_all={detail.get('catch_all') or '—'}\n"
            )
        if detail.get("blocker") or detail.get("fail_fast_reason"):
            dlines.append(
                f"blocker: {detail.get('blocker') or detail.get('fail_fast_reason')}\n",
                style="red",
            )
        dlines.append(f"updated {_fmt_ts(detail.get('updated_at'))}", style="dim")
        parts.append(dlines)

    if state == "completed":
        ok = sum(1 for c in companies if c.get("status") == "ok")
        under = sum(1 for c in companies if c.get("status") == "under-target")
        fail = sum(
            1
            for c in companies
            if c.get("status") in {"fail-fast", "agent-failed", "missing-csv", "invalid-csv"}
        )
        rows_sum = sum(int(c.get("rows") or 0) for c in companies)
        parts.append(
            Text(
                f"\nCOMPLETE  ok={ok}  under-target={under}  failed={fail}  rows_written={rows_sum}",
                style="bold green",
            )
        )

    return Panel(Group(*parts), title="progress", border_style="blue")


def cmd_init(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve()
    if args.campaign:
        if not args.company:
            print("error: --campaign requires one or more --company NAME", file=sys.stderr)
            return 2
        companies = []
        for raw in args.company:
            if "=" in raw:
                name, slug = raw.split("=", 1)
            else:
                name, slug = raw, slugify(raw)
            companies.append((name.strip(), slug.strip() or slugify(name)))
        init_campaign(
            run_dir,
            run_id=args.run_id or run_dir.name,
            org=args.org or "",
            org_id=args.org_id or "",
            target_rows=args.rows,
            jobs=args.jobs,
            companies=companies,
        )
    else:
        if not args.company or len(args.company) != 1:
            print("error: single-company init needs exactly one --company", file=sys.stderr)
            return 2
        raw = args.company[0]
        if "=" in raw:
            name, slug = raw.split("=", 1)
        else:
            name, slug = raw, slugify(raw)
        init_company(
            run_dir,
            run_id=args.run_id or run_dir.name,
            company=name.strip(),
            slug=slug.strip() or slugify(name),
            org=args.org or "",
            org_id=args.org_id or "",
            target_rows=args.rows,
            waiting_org=args.waiting_org,
        )
    print(str(run_dir))
    return 0


def cmd_patch(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve()
    if args.complete_run:
        sync_status_from_companies(run_dir)
        complete_run(run_dir)
        print(str(run_dir))
        return 0
    slug = args.slug or (slugify(args.company) if args.company else "")
    if not slug:
        print("error: --slug or --company required", file=sys.stderr)
        return 2
    kwargs = {}
    if args.status:
        kwargs["status"] = args.status
    if args.phase:
        kwargs["phase"] = args.phase
    if args.phase_done:
        kwargs["phase_done"] = args.phase_done
    if args.blocker is not None:
        kwargs["blocker"] = args.blocker
    if args.clear_blocker:
        kwargs["clear_blocker"] = True
    if args.fail_fast_reason:
        kwargs["fail_fast_reason"] = args.fail_fast_reason
    if args.pattern is not None:
        kwargs["pattern"] = args.pattern
    if args.pattern_confidence is not None:
        kwargs["pattern_confidence"] = args.pattern_confidence
    if args.mail_domain is not None:
        kwargs["mail_domain"] = args.mail_domain
    if args.catch_all is not None:
        kwargs["catch_all"] = args.catch_all
    for name in (
        "harvest_raw",
        "filter_kept",
        "serp_added",
        "verified_emails",
        "pattern_derived",
        "rows",
    ):
        val = getattr(args, name)
        if val is not None:
            kwargs[name] = val
    if args.partial_csv is not None:
        kwargs["partial_csv"] = args.partial_csv
    if args.final_csv is not None:
        kwargs["final_csv"] = args.final_csv
    if args.company:
        kwargs["name"] = args.company
    patch_company(run_dir, slug, **kwargs)
    if args.sync_only:
        sync_status_from_companies(run_dir)
    print(str(run_dir / "companies" / f"{slug}.json"))
    return 0


def _failure_exit(view: dict) -> bool:
    for c in view.get("companies") or []:
        if c.get("status") in {"fail-fast", "agent-failed", "missing-csv", "invalid-csv", "under-target"}:
            return True
    return False


def cmd_watch(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve()
    rich = _try_rich()
    tty = sys.stdout.isatty() and not args.once

    def load_view():
        return enrich_for_display(run_dir)

    view = load_view()
    if not view:
        print(f"error: no status.json in {run_dir}", file=sys.stderr)
        return 2

    if args.once or not tty:
        print(render_plain(view))
        if is_run_terminal(view) and args.exit_status and _failure_exit(view):
            return 1
        return 0

    last_fp = None
    # Prefer Rich Live; fallback to ANSI alt-screen like gh run watch
    if rich:
        console = rich["Console"]()
        Live = rich["Live"]
        with Live(render_rich(view, rich), console=console, refresh_per_second=8, screen=True) as live:
            while True:
                fp = run_dir_fingerprint(run_dir)
                if fp != last_fp:
                    last_fp = fp
                    view = load_view() or view
                    live.update(render_rich(view, rich))
                    if is_run_terminal(view):
                        break
                time.sleep(0.25)
        print(render_plain(view))
    else:
        # alt screen
        sys.stdout.write("\x1b[?1049h")
        sys.stdout.flush()
        try:
            while True:
                fp = run_dir_fingerprint(run_dir)
                if fp != last_fp:
                    last_fp = fp
                    view = load_view() or view
                    sys.stdout.write("\x1b[H\x1b[J")
                    sys.stdout.write(render_plain(view))
                    sys.stdout.write("\n\n(refresh on file change · Ctrl+C to quit)\n")
                    sys.stdout.flush()
                    if is_run_terminal(view):
                        break
                time.sleep(0.25)
        except KeyboardInterrupt:
            pass
        finally:
            sys.stdout.write("\x1b[?1049l")
            sys.stdout.flush()
        print(render_plain(view))

    if args.exit_status and _failure_exit(view):
        return 1
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve() if args.run_dir else (
        DEFAULT_REPO_RUNS / f"demo-{args.scenario}"
    ).resolve()
    write_demo(run_dir, args.scenario)
    print(str(run_dir))
    if args.watch:
        args.run_dir = str(run_dir)
        args.once = False
        args.exit_status = False
        return cmd_watch(args)
    # one-shot print
    view = enrich_for_display(run_dir)
    if view:
        print(render_plain(view))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    init_p = sub.add_parser("init", help="Create run dir + status.json")
    init_p.add_argument("run_dir", help="Path e.g. outreach-runs/20260303-2115")
    init_p.add_argument("--campaign", action="store_true", help="Multi-company campaign")
    init_p.add_argument("--company", action="append", default=[], help="Name or Name=slug (repeatable)")
    init_p.add_argument("--org", default="")
    init_p.add_argument("--org-id", default="")
    init_p.add_argument("--run-id", default="")
    init_p.add_argument("--rows", type=int, default=100)
    init_p.add_argument("--jobs", type=int, default=3)
    init_p.add_argument("--waiting-org", action="store_true")
    init_p.set_defaults(func=cmd_init)

    patch_p = sub.add_parser("patch", help="Update a company progress file")
    patch_p.add_argument("run_dir")
    patch_p.add_argument("--slug", default="")
    patch_p.add_argument("--company", default="")
    patch_p.add_argument("--status", default="")
    patch_p.add_argument("--phase", choices=PHASES, default="")
    patch_p.add_argument("--phase-done", choices=PHASES, default="")
    patch_p.add_argument("--blocker", default=None)
    patch_p.add_argument("--clear-blocker", action="store_true")
    patch_p.add_argument("--fail-fast-reason", default="")
    patch_p.add_argument("--pattern", default=None)
    patch_p.add_argument("--pattern-confidence", default=None)
    patch_p.add_argument("--mail-domain", default=None)
    patch_p.add_argument("--catch-all", default=None)
    patch_p.add_argument("--harvest-raw", type=int, default=None)
    patch_p.add_argument("--filter-kept", type=int, default=None)
    patch_p.add_argument("--serp-added", type=int, default=None)
    patch_p.add_argument("--verified-emails", type=int, default=None)
    patch_p.add_argument("--pattern-derived", type=int, default=None)
    patch_p.add_argument("--rows", type=int, default=None)
    patch_p.add_argument("--partial-csv", default=None)
    patch_p.add_argument("--final-csv", default=None)
    patch_p.add_argument("--complete-run", action="store_true", help="Mark whole run completed")
    patch_p.add_argument("--sync-only", action="store_true")
    patch_p.set_defaults(func=cmd_patch)

    watch_p = sub.add_parser("watch", help="Watch run dir until complete (redraw on file change)")
    watch_p.add_argument("run_dir")
    watch_p.add_argument("--once", action="store_true", help="Print once and exit (non-TTY default)")
    watch_p.add_argument("--exit-status", action="store_true", help="Exit 1 if any company failed/undershot")
    watch_p.set_defaults(func=cmd_watch)

    demo_p = sub.add_parser("demo", help="Write fixture scenario and optionally watch")
    demo_p.add_argument("scenario", choices=DEMO_SCENARIOS)
    demo_p.add_argument("--run-dir", default="", help="Defaults to outreach-runs/demo-<scenario>")
    demo_p.add_argument("--watch", action="store_true")
    demo_p.set_defaults(func=cmd_demo)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
