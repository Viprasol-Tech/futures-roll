"""Choose the contract to hold on each day and remove the price jumps between contracts.

Part of futures-roll by Viprasol Tech Private Limited (https://viprasol.com).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import pairwise
from typing import Literal, get_args

from .bars import MONTH_CODES, Bar, parse_contract

Rule = Literal["volume", "oi", "days"]
Adjust = Literal["difference", "ratio", "none"]


@dataclass(frozen=True, slots=True)
class Roll:
    """A switch from one contract to the next.

    `date` is the first day on the new contract. Both closes are from `gap_date`,
    the last day up to then on which the two contracts traded together.
    """

    date: dt.date
    old: str
    new: str
    gap_date: dt.date
    old_close: float
    new_close: float
    forced: bool

    @property
    def gap(self) -> float:
        return round(self.new_close - self.old_close, 8)


@dataclass(frozen=True, slots=True)
class Row:
    """One day of the continuous series. `bar` is adjusted, `raw_close` is not."""

    contract: str
    bar: Bar
    raw_close: float


@dataclass(frozen=True, slots=True)
class Continuous:
    """The continuous series and how it was made.

    `skipped` lists days left out because the contract to hold had no bar. `due` is the
    contract to roll into on the next trading day, when the data ends on a roll signal.
    `overlooked` lists contracts that were never held although they were busier than a
    later contract that was: the data then starts too early for the rule to work.
    """

    rows: tuple[Row, ...]
    rolls: tuple[Roll, ...]
    skipped: tuple[date, ...]
    due: str | None
    overlooked: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Contract:
    name: str
    delivery: date
    bars: dict[date, Bar]


@dataclass(frozen=True, slots=True)
class _Path:
    """The contract held on each day, before any price adjustment."""

    held: list[tuple[date, _Contract]]
    forced: set[date]
    skipped: list[date]
    due: str | None


def _prepare(
    data: Mapping[str, Iterable[Bar]], months: str | None, start: date | None
) -> list[_Contract]:
    """Sort contracts by delivery month and check that they belong together."""
    contracts: list[_Contract] = []
    products: set[str] = set()
    for name, bars in data.items():
        by_date: dict[date, Bar] = {}
        for bar in bars:
            if bar.date in by_date:
                raise ValueError(f"second bar for {name} on {bar.date}")
            if start is None or bar.date >= start:
                by_date[bar.date] = bar
        if not by_date:
            continue
        product, year, month = parse_contract(name, max(by_date))
        products.add(product)
        if months is None or MONTH_CODES[month - 1] in months.upper():
            contracts.append(_Contract(name, date(year, month, 1), by_date))
    if len(products) > 1:
        raise ValueError(f"more than one product: {', '.join(sorted(products))}")
    if not contracts:
        raise ValueError("no bars to use")
    contracts.sort(key=lambda c: c.delivery)
    for first, second in pairwise(contracts):
        if first.delivery == second.delivery:
            raise ValueError(f"{first.name} and {second.name} have the same delivery month")
    return contracts


def _activity(contract: _Contract, day: date, rule: Rule) -> float:
    """Volume or open interest on a day, or zero when unknown or not used by the rule."""
    bar = contract.bars.get(day)
    if bar is None or rule == "days":
        return 0.0
    return (bar.open_interest if rule == "oi" else bar.volume) or 0.0


def _is_unknown(bar: Bar, rule: Rule) -> bool:
    return (bar.open_interest if rule == "oi" else bar.volume) is None


def _overlooked(contracts: list[_Contract], path: _Path, rule: Rule) -> tuple[str, ...]:
    used = {contract.name for _, contract in path.held}
    return tuple(
        c.name
        for c in contracts
        if c.name not in used
        and any(
            c.delivery < held.delivery and _activity(c, day, rule) > _activity(held, day, rule)
            for day, held in path.held
        )
    )


def _start(contracts: list[_Contract], trading: list[int], day: date, rule: Rule, days: int) -> int:
    if rule != "days":
        return max(trading, key=lambda i: _activity(contracts[i], day, rule))
    return next((i for i in trading if day < _roll_date(contracts[i], days)), trading[-1])


def _roll_date(contract: _Contract, days: int) -> date:
    return contract.delivery - timedelta(days=days)


def _choose(contracts: list[_Contract], rule: Rule, confirm: int, days: int) -> _Path:
    """Pick the contract for each day from what was known the day before.

    One exception: when the held contract has no bar, later data tells a missing bar
    (skip the day) from a contract that has ended (forced roll).

    The series starts when the nearest contract does. Days before that only have contracts
    that were not yet the front of the curve. `due` is the contract to move into as soon as
    it has a bar. The series never goes back to an earlier contract.
    """
    held: list[tuple[date, _Contract]] = []
    forced: set[date] = set()
    skipped: list[date] = []
    current = -1
    leader: int | None = None
    due: int | None = None
    streak = 0
    for day in sorted({day for c in contracts for day in c.bars}):
        trading = [i for i, c in enumerate(contracts) if i >= current and day in c.bars]
        if current < 0 and 0 not in trading:
            skipped.append(day)
            continue
        if rule == "days":
            ahead = range(max(current, 0), len(contracts))
            due = next((i for i in ahead if day < _roll_date(contracts[i], days)), None)
        target = current
        if current < 0:
            target = _start(contracts, trading, day, rule, days)
        elif due is not None and due in trading:
            target = due
        elif current not in trading:
            if not trading or max(contracts[current].bars) > day:
                skipped.append(day)
                continue
            before = held[-1][0]
            target = max(trading, key=lambda i: _activity(contracts[i], before, rule))
            forced.add(day)
        if target != current:
            current, leader, due, streak = target, None, None, 0
        held.append((day, contracts[current]))
        if rule == "days" or _is_unknown(contracts[current].bars[day], rule):
            continue
        best = max(
            (i for i in trading if i >= current),
            key=lambda i: _activity(contracts[i], day, rule),
        )
        streak = streak + 1 if best == leader else 1
        leader = best
        if best != current and streak >= confirm:
            due = best
    signal = None if rule == "days" or due is None else contracts[due].name
    return _Path(held, forced, skipped, signal)


def _find_rolls(path: _Path) -> list[Roll]:
    rolls = []
    for (before, old), (day, new) in pairwise(path.held):
        if old is new:
            continue
        shared = max((d for d in old.bars if d <= before and d in new.bars), default=None)
        if shared is None:
            raise ValueError(
                f"{old.name} and {new.name} share no trading day up to {before}, "
                "so the price gap between them is unknown; load more history"
            )
        closes = old.bars[shared].close, new.bars[shared].close
        rolls.append(Roll(day, old.name, new.name, shared, *closes, day in path.forced))
    return rolls


def _shift(bar: Bar, offset: float, factor: float) -> Bar:
    return replace(
        bar,
        open=bar.open * factor + offset,
        high=bar.high * factor + offset,
        low=bar.low * factor + offset,
        close=bar.close * factor + offset,
    )


def _adjusted(path: _Path, rolls: list[Roll], adjust: Adjust) -> list[Row]:
    """Walk backwards from the newest contract, which keeps its real prices."""
    earlier = {roll.date: roll for roll in rolls}
    offset, factor = 0.0, 1.0
    rows = []
    for day, contract in reversed(path.held):
        bar = contract.bars[day]
        rows.append(Row(contract.name, _shift(bar, offset, factor), bar.close))
        roll = earlier.get(day)
        if roll is None or adjust == "none":
            continue
        if adjust == "difference":
            offset += roll.gap
        elif min(roll.old_close, roll.new_close) <= 0:
            raise ValueError(
                f"ratio adjustment needs positive prices, but the {roll.old} to {roll.new} roll "
                f"has closes {roll.old_close:g} and {roll.new_close:g}; use difference"
            )
        else:
            factor *= roll.new_close / roll.old_close
    return rows[::-1]


def build(
    data: Mapping[str, Iterable[Bar]],
    rule: Rule = "volume",
    adjust: Adjust = "difference",
    *,
    confirm: int = 1,
    days: int = 5,
    months: str | None = None,
    start: date | None = None,
) -> Continuous:
    """Build one continuous series from the daily bars of single contracts.

    rule: `volume` or `oi` roll on the day after a later contract has had more volume or
        open interest for `confirm` days in a row; `days` rolls on the first trading day
        that is `days` calendar days (or fewer) before the delivery month starts. A
        negative number rolls inside the delivery month.
    adjust: `difference` adds each price gap to all earlier prices, `ratio` multiplies
        them by new/old, `none` keeps the jumps.
    months: delivery month codes to use, such as `HMUZ`. The default is all of them.
    start: ignore bars before this day.
    """
    if rule not in get_args(Rule):
        raise ValueError(f"unknown rule {rule!r}")
    if adjust not in get_args(Adjust):
        raise ValueError(f"unknown adjustment {adjust!r}")
    if confirm < 1:
        raise ValueError("confirm must be at least 1")
    if months is not None and (not months or set(months.upper()) - set(MONTH_CODES)):
        raise ValueError(f"months {months!r} must be made of the month codes {MONTH_CODES}")
    contracts = _prepare(data, months, start)
    if rule != "days" and not any(_activity(c, day, rule) for c in contracts for day in c.bars):
        name = "open interest" if rule == "oi" else "volume"
        raise ValueError(f"the data has no {name}, which the {rule!r} rule needs")
    path = _choose(contracts, rule, confirm, days)
    rolls = _find_rolls(path)
    rows = _adjusted(path, rolls, adjust)
    overlooked = _overlooked(contracts, path, rule)
    return Continuous(tuple(rows), tuple(rolls), tuple(path.skipped), path.due, overlooked)
