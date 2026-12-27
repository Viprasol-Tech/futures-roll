"""Daily bars, the CSV loader and contract names.

Part of futures-roll by Viprasol Tech Private Limited (https://viprasol.com).
"""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

MONTH_CODES = "FGHJKMNQUVXZ"
COLUMNS = {
    "date": ("date", "datetime", "time", "timestamp", "ts_event"),
    "contract": ("contract", "symbol", "ticker", "instrument"),
    "open": ("open",),
    "high": ("high",),
    "low": ("low",),
    "close": ("close", "settle", "settlement", "last"),
    "volume": ("volume", "vol"),
    "open_interest": ("open_interest", "open interest", "openinterest", "oi"),
}
REQUIRED = ("date", "open", "high", "low", "close")


@dataclass(frozen=True, slots=True)
class Bar:
    """One daily bar of one contract. `None` means the source had no value."""

    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    open_interest: float | None = None


def parse_contract(name: str, last_bar: date) -> tuple[str, int, int]:
    """Split a contract name into product, delivery year and delivery month.

    `last_bar` settles one-digit years: `CLZ5` is the first December contract in a
    year ending in 5 that is not before the contract's last bar.
    """
    text = re.sub(r"\.[A-Z]+$", "", name.strip().upper())  # Yahoo style: CLF26.NYM
    if match := re.search(rf"([{MONTH_CODES}])(\d{{4}}|\d{{1,2}})$", text):
        month = MONTH_CODES.index(match[1]) + 1
        digits = match[2]
        year = int(digits)
        if len(digits) == 2:
            year += 2000 if year < 70 else 1900
        elif len(digits) == 1:
            year = last_bar.year + (year - last_bar.year) % 10
    elif match := re.search(r"(?<!\d)((?:19|20)\d{2})-?(\d{2})(?:-?\d{2})?$", text):
        year, month = int(match[1]), int(match[2])
    elif match := re.search(r"(?<!\d)(\d{2})-(\d{2})$", text):  # NinjaTrader: ES 03-26
        month, year = int(match[1]), int(match[2]) + 2000
    else:
        month = year = 0
    if match is None or not 1 <= month <= 12 or not 1900 <= year <= 2100:
        raise ValueError(
            f"cannot read the delivery month of contract {name!r}; "
            "use a name such as ESH26, ESH2026, ESH6, ES_202603 or 'ES 03-26'"
        )
    return text[: match.start()].strip(" _-"), year, month


def _parse_date(text: str) -> date:
    moment = datetime.fromisoformat(re.sub(r"^(\d{4})[./](\d{2})[./](\d{2})", r"\1-\2-\3", text))
    if moment.time() != time(0):
        raise ValueError(f"{text!r} has a time of day; only daily bars are supported")
    return moment.date()


def _number(text: str, field: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ValueError(f"{field} {text!r} is not a number")
    return value


def _parse_row(cells: dict[str, str]) -> Bar:
    def activity(field: str) -> float | None:
        text = cells.get(field, "")
        if not text:
            return None
        value = _number(text, field)
        if value < 0:
            raise ValueError(f"{field} {text!r} is negative")
        return value

    return Bar(
        _parse_date(cells["date"]),
        open=_number(cells["open"], "open"),
        high=_number(cells["high"], "high"),
        low=_number(cells["low"], "low"),
        close=_number(cells["close"], "close"),
        volume=activity("volume"),
        open_interest=activity("open_interest"),
    )


def _read_header(line: str, path: Path) -> tuple[str, dict[str, int]]:
    delimiter = max(",;\t", key=line.count)
    names = [name.strip().lower() for name in next(csv.reader([line], delimiter=delimiter), [])]
    where = {
        field: names.index(alias)
        for field, aliases in COLUMNS.items()
        if (alias := next((a for a in aliases if a in names), None))
    }
    missing = [field for field in REQUIRED if field not in where]
    if missing:
        raise ValueError(f"{path}: missing column(s): {', '.join(missing)}")
    return delimiter, where


def _load_file(path: Path, bars: dict[str, dict[date, Bar]]) -> None:
    with path.open(encoding="utf-8-sig", newline="") as file:
        delimiter, where = _read_header(file.readline(), path)
        reader = csv.reader(file, delimiter=delimiter)
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            try:
                if len(row) <= max(where.values()):
                    raise ValueError("too few columns")
                cells = {field: row[index].strip() for field, index in where.items()}
                contract = cells.get("contract", path.stem)
                if not contract:
                    raise ValueError("contract is empty")
                bar = _parse_row(cells)
                if bar.date in bars.setdefault(contract, {}):
                    raise ValueError(f"second bar for {contract} on {bar.date}")
            except ValueError as error:
                raise ValueError(f"{path}, line {reader.line_num + 1}: {error}") from None
            bars[contract][bar.date] = bar


def load_bars(paths: Iterable[str | Path]) -> dict[str, list[Bar]]:
    """Read daily bars from CSV files, grouped by contract.

    A file without a contract column holds one contract, named after the file.
    """
    bars: dict[str, dict[date, Bar]] = {}
    for path in paths:
        _load_file(Path(path), bars)
    return {contract: list(by_date.values()) for contract, by_date in bars.items()}
