#!/usr/bin/env python3
"""Terminal view of a run directory. Read-only; standard library only.

render() turns a view model into lines that fit a given width and height.
watch() redraws it: at once when files change, and every second for the clocks.
"""

from __future__ import annotations

import contextlib
import os
import re
import select
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterator

from progress_lib import (
    PHASES,
    TERMINAL_COMPANY,
    enrich_for_display,
    is_run_terminal,
    run_dir_fingerprint,
)

QUIET_AFTER = 10 * 60  # seconds without an update before a worker is flagged

STYLES = {
    "bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36",
}
# status: (glyph, label, style, sort order)
STATUS = {
    "running": ("●", "running", "cyan", 0),
    "waiting-org": ("…", "needs org profile", "yellow", 1),
    "queued": ("○", "queued", "dim", 2),
    "ok": ("✓", "done", "green", 3),
    "dry-run": ("◇", "dry run", "dim", 4),
    "under-target": ("△", "below target", "yellow", 5),
    "fail-fast": ("✕", "no usable emails", "red", 6),
    "missing-csv": ("✕", "no CSV written", "red", 7),
    "invalid-csv": ("✕", "CSV failed checks", "red", 7),
    "agent-failed": ("✕", "agent crashed", "red", 8),
}
FAILED = frozenset(s for s, v in STATUS.items() if v[2] == "red")
PHASE_LABEL = {
    "org": "reading org profile",
    "niche": "choosing roles",
    "harvest": "finding people",
    "filter": "filtering people",
    "pattern": "email format",
    "verify": "checking emails",
    "keepers": "saving contacts",
    "deliver": "writing CSV",
}
# Which log explains each failure (relative to the campaign's logs/ folder)
FAILURE_LOG = {
    "invalid-csv": "{slug}.validation.txt",
    "agent-failed": "{slug}.log",
    "missing-csv": "{slug}.log",
    "fail-fast": "{slug}.log",
}
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


# --- text helpers ------------------------------------------------------------


def _cells(text: str) -> int:
    """Terminal columns used by text (wide CJK = 2, combining marks = 0)."""
    return sum(
        0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        for ch in _ANSI.sub("", text)
    )


def _clean(value: Any) -> str:
    """One line, no control characters: state files hold agent-written text."""
    text = re.sub(r"\s+", " ", str(value or ""))
    return "".join(ch for ch in text if unicodedata.category(ch)[0] != "C").strip()


def _fit(text: str, width: int) -> str:
    """Pad or shorten unstyled text to exactly width columns."""
    if _cells(text) > width:
        while text and _cells(text) > width - 1:
            text = text[:-1]
        text = text.rstrip() + "…" if width > 0 else ""
    return text + " " * (width - _cells(text))


def _age(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {s % 3600 // 60:02d}m"


def _bar(done: float, total: float, width: int) -> str:
    share = min(1.0, max(0.0, done / total)) if total > 0 else 0.0
    filled = int(share * width)
    if share > 0 and filled == 0:
        filled = 1
    return "█" * filled + "░" * (width - filled)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# --- view model helpers ------------------------------------------------------


def sorted_companies(view: dict) -> list[dict]:
    """Active work first, then queued, then outcomes, failures last."""
    return sorted(
        view.get("companies") or [],
        key=lambda c: (
            STATUS.get(str(c.get("status") or ""), ("", "", "", 99))[3],
            str(c.get("name") or c.get("slug") or "").lower(),
        ),
    )


def _num(source: dict, key: str) -> int:
    return int(source.get(key) or 0)


def _quiet_for(company: dict, now: float) -> int:
    """Seconds since a running worker last reported; 0 when not applicable."""
    updated = _num(company.get("detail") or {}, "updated_at")
    if company.get("status") != "running" or not updated:
        return 0
    return max(0, int(now - updated))


def _failure_reason(company: dict) -> str:
    detail = company.get("detail") or {}
    reason = _clean(detail.get("fail_fast_reason") or company.get("blocker"))
    return "" if reason in STATUS else reason


def _failure_log(view: dict, company: dict) -> str:
    template = FAILURE_LOG.get(str(company.get("status")))
    if not template or not view.get("run_dir"):
        return ""
    path = Path(view["run_dir"]).parent / "logs" / template.format(slug=company.get("slug"))
    return f"{path.parent.name}/{path.name}" if path.is_file() else ""


# --- rendering ---------------------------------------------------------------


def render(
    view: dict,
    *,
    width: int = 100,
    height: int | None = None,
    color: bool = False,
    selected: str | None = None,
    interactive: bool = False,
    now: float | None = None,
) -> list[str]:
    """Lines no wider than width and, when height is given, no more than height."""
    now = time.time() if now is None else now
    width = max(20, width)

    def paint(text: str, *styles: str) -> str:
        codes = ";".join(STYLES[s] for s in styles if s)
        return f"\x1b[{codes}m{text}\x1b[0m" if color and codes else text

    def line(*parts: tuple[str, str]) -> str:
        """Join (text, style) parts, shortening whatever passes the right edge."""
        out, left = [], width
        for text, style in parts:
            if left <= 0:
                break
            if _cells(text) > left:
                text = _fit(text, left)
            left -= _cells(text)
            out.append(paint(text, style))
        return "".join(out)

    companies = sorted_companies(view)
    target = _num(view, "target_rows")
    finished = [c for c in companies if c.get("status") in TERMINAL_COMPANY]
    failures = [c for c in companies if c.get("status") in FAILED]
    complete = bool(companies) and len(finished) == len(companies)
    is_table = view.get("kind") == "campaign" or len(companies) > 1

    # Header: what this is, how long it has run, and contacts against the goal
    started = _num(view, "started_at")
    end = _num(view, "updated_at") if complete else now
    clock = _age(end - started) if started else ""
    title = "Outreach" + (f" · {_clean(view.get('org'))}" if view.get("org") else "")
    head_right = f"{'finished in' if complete else 'running'} {clock}".strip()
    waiting = view.get("state") == "waiting-org" or any(
        c.get("status") == "waiting-org" for c in companies
    )
    if waiting:
        head_right = "waiting for you"
    room = max(10, width - _cells(head_right) - 2)
    title = _fit(title, room)
    header = [line((title, "bold"), ("  ", ""), (head_right, "yellow" if waiting else "dim"))]

    if waiting:
        name = _clean(companies[0].get("name")) if companies else "this company"
        return header + [
            "",
            line((f"Tell the agent about your university org to start on {name}.", "yellow")),
            line(("A link, a file or a short description works. Add how many contacts you want.", "")),
        ]

    rows_total = sum(_num(c, "rows") for c in companies)
    # Extra contacts at one company do not make up for a shortfall at another
    toward_goal = sum(min(_num(c, "rows"), target) for c in companies)
    goal = target * len(companies)
    summary = f"{rows_total} of {goal} contacts"
    if is_table:
        summary += f" · {len(finished)} of {_plural(len(companies), 'company', 'companies')} finished"
    bar_w = min(30, max(8, width - _cells(summary) - 2))
    header.append(
        line((_bar(toward_goal, goal, bar_w), "green" if complete else "cyan"), ("  " + summary, ""))
    )
    if is_table:
        counts = []
        for status, (glyph, label, style, _) in STATUS.items():
            n = sum(1 for c in companies if c.get("status") == status)
            if n and status not in FAILED:
                counts += [(f"{glyph} {n} {label}", style), ("   ", "")]
        if failures:
            counts += [(f"✕ {len(failures)} failed", "red"), ("   ", "")]
        header.append(line(*counts[:-1]))

    def details(c: dict) -> list[str]:
        d = c.get("detail") or {}
        status = str(c.get("status"))
        out = []
        if status == "queued":
            jobs = _num(view, "jobs")
            when = f"one of the {jobs} workers is free" if jobs > 1 else "the current company is finished"
            return [line((f"Starts when {when}.", "dim"))]
        state = {p.get("id"): p.get("status") for p in d.get("phases") or []}
        if status == "running":
            at = next((i for i, p in enumerate(PHASES) if state.get(p) == "active"), 0)
            steps: list[tuple[str, str]] = [(f"Step {at + 1} of {len(PHASES)}: {PHASE_LABEL[PHASES[at]]}", "cyan")]
            if at + 1 < len(PHASES):
                steps.append((f"  then {PHASE_LABEL[PHASES[at + 1]]}", "dim"))
            out.append(line(*steps))
        funnel = []
        if _num(d, "harvest_raw"):
            funnel.append(f"{_num(d, 'harvest_raw')} from company site")
        if _num(d, "serp_added"):
            funnel.append(f"{_num(d, 'serp_added')} from search")
        if _num(d, "filter_kept"):
            funnel.append(f"{_num(d, 'filter_kept')} fit the roles")
        if funnel:
            out.append(line(("People  ", "dim"), (" · ".join(funnel), "")))
        if d.get("pattern"):
            fmt = _clean(d["pattern"]).rstrip("@")
            if d.get("mail_domain"):
                fmt += "@" + _clean(d["mail_domain"])
            bits = [fmt]
            if d.get("pattern_confidence"):
                bits.append(f"{_clean(d['pattern_confidence'])} confidence")
            if _num(d, "verified_emails"):
                bits.append(f"{_num(d, 'verified_emails')} verified")
            if str(d.get("catch_all")).lower() in {"yes", "true"}:
                bits.append("server accepts any address")
            out.append(line(("Emails  ", "dim"), (" · ".join(bits), "")))
        reason = _failure_reason(c)
        if reason:
            out.append(line(("Reason  ", "dim"), (reason, STATUS.get(status, ("", "", "red"))[2])))
        quiet = _quiet_for(c, now)
        if quiet >= QUIET_AFTER:
            out.append(line((f"No update for {_age(quiet).split()[0]}. Long research can be quiet, or it may be stuck.", "yellow")))
        return out

    if not is_table:
        c = companies[0] if companies else {}
        glyph, label, style, _ = STATUS.get(str(c.get("status")), ("?", "", "", 9))
        body = header + ["", line((f"{glyph} ", style), (_clean(c.get("name")), "bold"), (f"  {label}", style))]
        for item in details(c):
            body.append("  " + item if _cells(item) + 2 <= width else item)
        log = _failure_log(view, c)
        if log:
            body.append(line((f"  See {log}", "dim")))
        footer = [line(("q  close this view (the agent keeps going)", "dim"))] if interactive else []
        return _clip(body, [""] + footer if footer else [], height)

    # Campaign: table, then the selected company, then what needs attention
    if interactive and companies:
        slugs = [c.get("slug") for c in companies]
        at = slugs.index(selected) if selected in slugs else 0
    else:
        at = -1

    name_w = min(max([7] + [_cells(_clean(c.get("name") or c.get("slug"))) for c in companies]), 24, max(8, width // 3))
    count_w = max([len("Contacts")] + [len(f"{_num(c, 'rows')}/{target}") for c in companies])
    stage_w = max(map(len, [v[1] for v in STATUS.values()] + list(PHASE_LABEL.values())))
    gutter = 2 if at >= 0 else 0  # room for the selection marker
    show_bar = width >= gutter + 2 + name_w + stage_w + count_w + 12 + 10 + 8
    show_age = not complete and width >= gutter + 2 + name_w + stage_w + count_w + 10 + 7
    bar_w = 12

    def row(c: dict, chosen: bool) -> str:
        glyph, label, style, _ = STATUS.get(str(c.get("status")), ("?", _clean(c.get("status")), "", 9))
        running = c.get("status") == "running"
        stage = PHASE_LABEL.get(str(c.get("phase")), label) if running else label
        rows_n = _num(c, "rows")
        idle = c.get("status") == "queued"
        cells = [
            (("▸ " if chosen else "  ")[:gutter], "bold"),
            (f"{glyph} ", style),
            (_fit(_clean(c.get("name") or c.get("slug")), name_w) + "  ",
             "bold" if chosen else "dim" if idle else ""),
            (_fit(stage, stage_w) + "  ", style),
            (("" if idle else f"{rows_n}/{target}").rjust(count_w), "dim" if idle else ""),
        ]
        if show_bar:
            cells.append(("  " + (" " * bar_w if idle else _bar(rows_n, target, bar_w)), style))
        if show_age:
            quiet = _quiet_for(c, now)
            text = f"{_age(quiet).split()[0]} ago" if running and (c.get("detail") or {}).get("updated_at") else ""
            cells.append(("  " + text.rjust(11), "yellow" if quiet >= QUIET_AFTER else "dim"))
        return line(*cells)

    heading = " " * (gutter + 2) + _fit("Company", name_w) + "  " + _fit("Stage", stage_w) + "  " + "Contacts".rjust(count_w)
    if show_bar:
        heading += " " * (bar_w + 2)
    if show_age:
        heading += "  " + "Last update".rjust(11)
    table = [line((heading, "dim"))] + [row(c, i == at) for i, c in enumerate(companies)]

    detail: list[str] = []
    if at >= 0:
        c = companies[at]
        extra = details(c)
        log = _failure_log(view, c)
        if log:
            extra.append(line(("See     ", "dim"), (log, "")))
        if extra:
            detail = ["", line((_clean(c.get("name") or c.get("slug")), "bold"))] + extra

    attention: list[str] = []
    if at < 0:
        problems = failures + [c for c in companies if c.get("status") == "under-target"]
        if problems:
            attention = ["", line(("Needs attention", "bold"))]
        for c in problems:
            glyph, label, style, _ = STATUS[str(c["status"])]
            text = _failure_reason(c) or (
                f"{label}: {_num(c, 'rows')} of {target}" if c["status"] == "under-target" else label
            )
            log = _failure_log(view, c)
            attention.append(
                line((f"{glyph} ", style), (_fit(_clean(c.get("name")), name_w) + "  ", ""), (text, ""),
                     (f"  {log}" if log else "", "dim"))
            )

    footer = []
    if interactive:
        footer = ["", line(("↑↓ select   q close this view (agents keep going)", "dim"))]

    if height is None:
        return header + [""] + table + detail + attention + footer

    # Short window: give up spacing, then details, before hiding table rows
    need = lambda: len(header) + 1 + len(table) + len(detail) + len(footer)  # noqa: E731
    min_table = min(len(table), 6)
    if need() > height and footer:
        footer = footer[1:]
    if len(header) + 1 + min_table + len(detail) + len(footer) > height:
        detail = []
    room = height - len(header) - 1 - len(detail) - len(footer)
    if room < len(table):
        table = _window(table, at, max(2, room), lambda text: line((text, "dim")))
    return _clip(header + [""] + table + detail, footer, height)


def _window(table: list[str], at: int, room: int, dim: Any) -> list[str]:
    """Keep the heading, scroll the rows around the selection, and say what is hidden."""
    heading, rows = table[0], table[1:]
    space = room - 1
    if space < 4:  # no room to spare for "more" markers
        start = min(max(0, at - space + 1), max(0, len(rows) - space))
        return [heading] + rows[start : start + max(0, space)]
    inner = space - 2
    start = min(max(0, at - inner // 2), len(rows) - inner)
    above, below = start, len(rows) - start - inner
    top = dim(f"  ↑ {above} more") if above else None
    bottom = dim(f"  ↓ {below} more") if below else None
    if top is None:  # the unused marker line shows a row instead
        inner += 1
        below = len(rows) - inner
        bottom = dim(f"  ↓ {below} more") if below else None
    elif bottom is None:
        start -= 1
        top = dim(f"  ↑ {start} more") if start else None
        inner += 1
    return [heading] + ([top] if top else []) + rows[start : start + inner] + ([bottom] if bottom else [])


def _clip(body: list[str], footer: list[str], height: int | None) -> list[str]:
    if height is None:
        return body + footer
    return (body[: max(0, height - len(footer))] + footer)[:height]


# --- live view ---------------------------------------------------------------


def use_color(stream: Any) -> bool:
    return stream.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


@contextlib.contextmanager
def _keyboard() -> Iterator[int | None]:
    """Single-key input on stdin, or None when stdin is not a terminal."""
    try:
        import termios
        import tty

        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
    except (ImportError, OSError, ValueError, AttributeError):
        yield None
        return
    try:
        tty.setcbreak(fd)
        # Take Ctrl+C as a key. As a signal it would also reach the agents that
        # the orchestrator started from this same terminal.
        mode = termios.tcgetattr(fd)
        mode[3] &= ~termios.ISIG
        termios.tcsetattr(fd, termios.TCSADRAIN, mode)
        yield fd
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def _read_keys(fd: int | None, timeout: float) -> list[str]:
    if fd is None:
        time.sleep(timeout)
        return []
    if not select.select([fd], [], [], timeout)[0]:
        return []
    data = os.read(fd, 256)
    if not data:  # terminal went away
        return ["quit"]
    names = {b"\x1b[A": "up", b"\x1bOA": "up", b"k": "up", b"\x1b[B": "down", b"\x1bOB": "down",
             b"j": "down", b"q": "quit", b"Q": "quit", b"\x03": "quit"}
    return [names[k] for k in re.findall(rb"\x1b[\[O][A-Z]|.", data, re.S) if k in names]


def watch(run_dir: Path) -> tuple[dict, bool]:
    """Show the run until it finishes or the user closes the view.

    Returns (last view, closed_early).
    """
    view = enrich_for_display(run_dir) or {}
    color = use_color(sys.stdout)
    selected: str | None = None
    fingerprint: Any = None
    shown: list[str] = []
    size = None
    closed = False
    out = sys.stdout
    with _keyboard() as fd:
        # Alternate screen, hidden cursor, no line wrap
        out.write("\x1b[?1049h\x1b[?25l\x1b[?7l")
        try:
            while True:
                latest = run_dir_fingerprint(run_dir)
                if latest != fingerprint:
                    fingerprint = latest
                    view = enrich_for_display(run_dir) or view
                if is_run_terminal(view):
                    break
                new_size = shutil.get_terminal_size((100, 24))
                lines = render(view, width=new_size.columns, height=new_size.lines, color=color,
                               selected=selected, interactive=True)
                if new_size != size:
                    size, shown = new_size, []
                    out.write("\x1b[2J")
                if lines != shown:
                    shown = lines
                    # Overwrite in place: clearing the whole screen first flickers
                    out.write("\x1b[H" + "\x1b[K\r\n".join(lines) + "\x1b[K\x1b[J")
                    out.flush()
                for key in _read_keys(fd, 0.25):
                    if key == "quit":
                        closed = True
                        break
                    slugs = [str(c.get("slug")) for c in sorted_companies(view)]
                    if slugs:
                        at = slugs.index(selected) if selected in slugs else 0
                        at += 1 if key == "down" else -1
                        selected = slugs[min(max(at, 0), len(slugs) - 1)]
                if closed:
                    break
        except KeyboardInterrupt:
            closed = True
        finally:
            out.write("\x1b[?7h\x1b[?25h\x1b[?1049l")
            out.flush()
    return view, closed
