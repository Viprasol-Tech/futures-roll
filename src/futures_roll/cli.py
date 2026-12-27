"""Command line interface.

Part of futures-roll by Viprasol Tech Private Limited (https://viprasol.com).
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import sys
from collections.abc import Sequence
from datetime import date
from itertools import pairwise
from pathlib import Path

from .bars import load_bars
from .core import Adjust, Continuous, build

FIELDS = (
    "date",
    "contract",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "open_interest",
    "raw_close",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="futures-roll",
        description="Stitch single futures contracts into one continuous price series.",
        epilog="Exit codes: 0 fine, 2 bad input.",
    )
    parser.add_argument("files", nargs="+", help="CSV files with daily bars (wildcards allowed)")
    parser.add_argument("-o", "--output", type=Path, help="write the continuous series to this CSV")
    parser.add_argument(
        "--rule",
        choices=("volume", "oi", "days"),
        default="volume",
        help="roll on volume, open interest or days before the delivery month (default volume)",
    )
    parser.add_argument(
        "--adjust",
        choices=("difference", "ratio", "none"),
        default="difference",
        help="how to remove the price gaps (default difference)",
    )
    parser.add_argument(
        "--confirm",
        type=int,
        default=1,
        metavar="N",
        help="days in a row a later contract must lead before a roll (default 1)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=5,
        metavar="N",
        help="with --rule days: calendar days before the delivery month starts (default 5); "
        "negative rolls inside the month, e.g. --days=-7",
    )
    parser.add_argument("--months", metavar="CODES", help="only use these months, e.g. HMUZ")
    parser.add_argument(
        "--start", type=date.fromisoformat, metavar="DATE", help="ignore bars before this day"
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser


def _expand(patterns: Sequence[str]) -> list[str]:
    """Expand wildcards, which Windows shells leave to the program."""
    paths: list[str] = []
    for pattern in patterns:
        found = [pattern] if Path(pattern).exists() else sorted(glob.glob(pattern))
        if not found:
            raise ValueError(f"no such file: {pattern}")
        paths.extend(found)
    return paths


def _notes(series: Continuous, adjust: Adjust) -> list[str]:
    """Things in the data that deserve a look before the series is used."""
    notes = [
        f"{roll.old} has no bars from {roll.date} on, so the roll to {roll.new} was forced. "
        "Check that its data is complete."
        for roll in series.rolls
        if roll.forced
    ]
    if series.skipped:
        notes.append(
            f"{len(series.skipped)} day(s) left out because the contract to hold had no bar, "
            f"first on {series.skipped[0]}."
        )
    held = {row.bar.date: before for before, row in pairwise(series.rows)}
    notes += [
        f"The {roll.old} to {roll.new} gap is from {roll.gap_date}: they did not both trade "
        f"on {held[roll.date].bar.date}, the last day before the roll."
        for roll in series.rolls
        if roll.gap_date != held[roll.date].bar.date
    ]
    if adjust == "difference" and any(row.bar.low <= 0 < row.raw_close for row in series.rows):
        notes.append(
            "Adjusted prices reach zero or below, so percentage returns are meaningless. "
            "Use --adjust ratio for those."
        )
    if series.overlooked:
        notes.append(
            f"Never held, although busier than a later contract that was: "
            f"{', '.join(series.overlooked)}. The data probably starts before its first "
            "front contract; use --start with a later date."
        )
    if series.due:
        notes.append(f"A roll to {series.due} is due on the next trading day.")
    return notes


def render(series: Continuous, adjust: Adjust, notes: Sequence[str] = ()) -> str:
    """Format the roll log and summary as plain text."""
    rows = series.rows
    lines = [
        f"{len(rows)} days, {rows[0].bar.date} to {rows[-1].bar.date}, {len(series.rolls)} roll(s)"
    ]
    if series.rolls:
        width = max(len(name) for roll in series.rolls for name in (roll.old, roll.new))
        lines += [
            "",
            f"  {'Roll date':<10}  {'From':<{width}}  {'To':<{width}}"
            f"  {'Old close':>12}  {'New close':>12}  {'Gap':>10}",
        ]
        lines += [
            f"  {roll.date}  {roll.old:<{width}}  {roll.new:<{width}}"
            f"  {roll.old_close:>12,.10g}  {roll.new_close:>12,.10g}  {roll.gap:>+10,.10g}"
            for roll in series.rolls
        ]
    first, last = rows[0], rows[-1]
    changes = [("Contracts joined as they are", first.raw_close, last.raw_close)]
    if adjust != "none":
        changes.append((f"Adjusted ({adjust})", first.bar.close, last.bar.close))
    lines += ["", "Close, first day to last day"]
    for label, start, end in changes:
        if adjust != "ratio":
            change = f"{round(end - start, 8):+,.10g}"
        else:
            change = f"{end / start - 1:+.2%}" if start > 0 else "n/a"
        lines.append(f"  {label:<28}  {change:>12}")
    if notes:
        lines += ["", *(f"Note: {note}" for note in notes)]
    return "\n".join(lines)


def to_dict(series: Continuous, notes: Sequence[str] = ()) -> dict[str, object]:
    """The report as JSON-ready data."""
    first, last = series.rows[0], series.rows[-1]
    return {
        "days": len(series.rows),
        "start": str(first.bar.date),
        "end": str(last.bar.date),
        "contract": last.contract,
        "due": series.due,
        "raw_change": round(last.raw_close - first.raw_close, 8),
        "adjusted_change": round(last.bar.close - first.bar.close, 8),
        "rolls": [
            {
                "date": str(roll.date),
                "from": roll.old,
                "to": roll.new,
                "gap_date": str(roll.gap_date),
                "old_close": roll.old_close,
                "new_close": roll.new_close,
                "gap": roll.gap,
                "forced": roll.forced,
            }
            for roll in series.rolls
        ],
        "skipped": [str(day) for day in series.skipped],
        "notes": list(notes),
    }


def _plain(value: float | None) -> str:
    """A number without float noise, so 0.1 + 0.2 is written as 0.3."""
    return "" if value is None else format(round(value, 8), ".15g")


def write_csv(series: Continuous, path: Path) -> None:
    """Write the continuous series, one row per day."""
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(FIELDS)
        for row in series.rows:
            bar = row.bar
            numbers = (bar.open, bar.high, bar.low, bar.close, bar.volume, bar.open_interest)
            writer.writerow([bar.date, row.contract, *map(_plain, (*numbers, row.raw_close))])


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the exit code."""
    args = build_parser().parse_args(argv)
    try:
        paths = _expand(args.files)
        if args.output and args.output.resolve() in {Path(path).resolve() for path in paths}:
            raise ValueError(f"{args.output} is an input file; choose another output")
        series = build(
            load_bars(paths),
            args.rule,
            args.adjust,
            confirm=args.confirm,
            days=args.days,
            months=args.months,
            start=args.start,
        )
        if args.output:
            write_csv(series, args.output)
    except (OSError, ValueError, OverflowError, csv.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    notes = _notes(series, args.adjust)
    if args.json:
        print(json.dumps(to_dict(series, notes), indent=2))
    else:
        print(render(series, args.adjust, notes))
        if args.output:
            print(f"\nWrote {args.output}")
    return 0
