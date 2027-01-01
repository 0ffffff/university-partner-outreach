#!/usr/bin/env python3
"""Outreach run progress: init / patch / watch / demo.

Watch is a read-only observer; the display lives in progress_tui.py. track.py
is not part of this surface.
"""

from __future__ import annotations

import argparse
import shlex
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from progress_lib import (  # noqa: E402
    DEMO_SCENARIOS,
    PHASES,
    complete_run,
    enrich_for_display,
    init_campaign,
    init_company,
    is_run_terminal,
    patch_company,
    slugify,
    sync_status_from_companies,
    write_demo,
)
from progress_tui import FAILED, render, use_color, watch  # noqa: E402

DEFAULT_REPO_RUNS = Path("outreach-runs")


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


def _print_view(view: dict) -> None:
    width = shutil.get_terminal_size((100, 24)).columns
    print("\n".join(render(view, width=width, color=use_color(sys.stdout))))


def _exit_code(view: dict, exit_status: bool) -> int:
    if not exit_status or not is_run_terminal(view):
        return 0
    bad = FAILED | {"under-target"}
    return int(any(c.get("status") in bad for c in view.get("companies") or []))


def cmd_watch(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve()
    view = enrich_for_display(run_dir)
    if not view:
        print(f"error: no status.json in {run_dir}", file=sys.stderr)
        return 2
    closed = False
    if sys.stdout.isatty() and not args.once:
        view, closed = watch(run_dir)
    _print_view(view)
    if closed:
        command = f"python3 {shlex.quote(str(Path(__file__).resolve()))} watch {shlex.quote(str(run_dir))}"
        print(f"\nView closed; the agents keep going. Reopen with:\n  {command}")
    return _exit_code(view, args.exit_status)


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
        _print_view(view)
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
