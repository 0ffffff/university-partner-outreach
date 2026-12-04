#!/usr/bin/env python3
"""Filter harvested candidates by title packs, geography cues, and dedupe."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


NON_US_TITLE = re.compile(
    r"\b(EMEA|APAC|APJ|ANZ|UKI|Benelux|LATAM|LatAm|Europe|Asia|India|Canada|UK|United Kingdom|"
    r"Germany|France|Singapore|Australia|Japan|China|Brazil|Mexico)\b",
    re.I,
)
USA_CUE = re.compile(
    r"\b(United States|USA|U\.S\.A\.|U\.S\.|US-based|"
    r"San Francisco|New York|NYC|Austin|Seattle|Chicago|Denver|Atlanta|Boston|"
    r"Los Angeles|Bay Area|Washington,? DC|Remote \(US\)|US Remote)\b",
    re.I,
)
BOARD_ONLY = re.compile(r"\b(Board|Advisor|Advisory|Investor|Observer)\b", re.I)

SENIORITY = {
    "startup": re.compile(r".", re.I),  # almost anyone
    "mid": re.compile(
        r"\b(Director|Senior Manager|Manager|Head|VP|Vice President|Partner|Principal|Lead)\b",
        re.I,
    ),
    "large": re.compile(
        r"\b(Manager|Senior Manager|Director|Senior Director|Head)\b",
        re.I,
    ),
    "hyperscale": re.compile(
        r"\b(Manager|Senior Manager|Director|Campus|University|Partner|Alliance|Recruit)\b",
        re.I,
    ),
}


def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")


def compile_title_pack(raw: str) -> re.Pattern[str] | None:
    parts = [p.strip() for p in re.split(r"[|,]", raw) if p.strip()]
    if not parts:
        return None
    escaped = [re.escape(p) for p in parts]
    return re.compile("|".join(escaped), re.I)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--in", dest="inp", type=Path, required=True)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument(
        "--title-pack",
        action="append",
        default=[],
        help="Comma/pipe-separated title keywords (repeatable packs)",
    )
    p.add_argument("--usa-only", action="store_true", help="Drop clear non-US title cues; prefer USA location when present")
    p.add_argument(
        "--require-usa-cue",
        action="store_true",
        help="Keep only rows with an explicit USA location cue in title/location/snippet fields",
    )
    p.add_argument(
        "--size-band",
        choices=("startup", "mid", "large", "hyperscale", "any"),
        default="any",
    )
    p.add_argument("--drop-board", action="store_true", default=True)
    p.add_argument("--keep-board", action="store_true")
    args = p.parse_args()
    if args.keep_board:
        args.drop_board = False

    rows = load_jsonl(args.inp)
    packs = [compile_title_pack(t) for t in args.title_pack]
    packs = [x for x in packs if x is not None]
    seniority = SENIORITY.get(args.size_band)

    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    stats = {"in": len(rows), "kept": 0, "drop_title": 0, "drop_geo": 0, "drop_seniority": 0, "drop_board": 0, "drop_dup": 0}

    for row in rows:
        first = (row.get("first_name") or "").strip()
        last = (row.get("last_name") or "").strip()
        if not first or not last:
            # try split name
            name = (row.get("name") or "").strip()
            parts = name.split()
            if len(parts) >= 2:
                first, last = parts[0], parts[-1]
                row["first_name"], row["last_name"] = first, last
            else:
                continue
        key = (first.lower(), last.lower())
        if key in seen:
            stats["drop_dup"] += 1
            continue

        title = (row.get("title") or "").strip()
        blob = " ".join(
            str(row.get(k) or "")
            for k in ("title", "location", "snippet", "geo", "source_url")
        )

        if args.drop_board and BOARD_ONLY.search(title) and not re.search(
            r"\b(Manager|Director|VP|Head|Partner|Recruiter)\b", title, re.I
        ):
            stats["drop_board"] += 1
            continue

        if packs and not any(rx.search(title) for rx in packs):
            stats["drop_title"] += 1
            continue

        if args.size_band != "any" and seniority and not seniority.search(title):
            stats["drop_seniority"] += 1
            continue

        if args.usa_only and NON_US_TITLE.search(title):
            stats["drop_geo"] += 1
            continue
        if args.require_usa_cue and not USA_CUE.search(blob):
            stats["drop_geo"] += 1
            continue

        seen.add(key)
        out.append(row)

    stats["kept"] = len(out)
    write_jsonl(args.output, out)
    sys.stdout.write(json.dumps({"stats": stats, "output": str(args.output)}, indent=2) + "\n")
    try:
        from progress_lib import best_effort_script_patch

        best_effort_script_patch(
            phase="filter",
            filter_kept=len(out),
            status="running",
        )
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
