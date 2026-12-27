from dataclasses import replace
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

import pytest

from futures_roll import Bar, build, load_bars

EXAMPLES = sorted((Path(__file__).parents[1] / "examples").glob("CL*.csv"))
START = date(2026, 3, 2)


def bars(closes, volumes, start=0):
    """Bars on consecutive days. A close of None leaves the day out."""
    return [
        Bar(START + timedelta(start + i), c, c + 1, c - 1, c, volume=v, open_interest=v * 2)
        for i, (c, v) in enumerate(zip(closes, volumes, strict=True))
        if c is not None
    ]


def held(series):
    return [row.contract for row in series.rows]


@pytest.fixture
def two():
    return {
        "ESH26": bars([100, 101, 102, 103, 104], [9, 9, 4, 1, 1]),
        "ESM26": bars([110, 111, 112, 114, 115], [1, 2, 8, 9, 9]),
    }


def test_rolls_on_the_day_after_the_volume_crossover(two):
    series = build(two)
    assert held(series) == ["ESH26"] * 3 + ["ESM26"] * 2
    (roll,) = series.rolls
    assert (roll.date, roll.gap_date) == (date(2026, 3, 5), date(2026, 3, 4))
    assert (roll.old_close, roll.new_close, roll.gap, roll.forced) == (102, 112, 10, False)


def test_difference_shifts_all_earlier_prices_and_keeps_the_newest_real(two):
    series = build(two)
    assert [row.bar.close for row in series.rows] == [110, 111, 112, 114, 115]
    assert [row.raw_close for row in series.rows] == [100, 101, 102, 114, 115]
    assert (series.rows[0].bar.high, series.rows[0].bar.low) == (111, 109)
    assert series.rows[0].bar.volume == 9


def test_ratio_and_none(two):
    ratio = [row.bar.close for row in build(two, adjust="ratio").rows]
    assert ratio == pytest.approx([100 * 112 / 102, 101 * 112 / 102, 112, 114, 115])
    assert [row.bar.close for row in build(two, adjust="none").rows] == [100, 101, 102, 114, 115]


def test_confirm_needs_consecutive_days():
    data = {
        "ESH26": bars([100] * 6, [5, 1, 5, 1, 1, 1]),
        "ESM26": bars([110] * 6, [1, 5, 1, 5, 5, 5]),
    }
    assert held(build(data)).count("ESH26") == 2
    assert held(build(data, confirm=2)).count("ESH26") == 5


def test_never_rolls_back(two):
    two["ESH26"] = bars([100, 101, 102, 103, 104], [9, 9, 4, 99, 99])
    assert held(build(two))[-2:] == ["ESM26", "ESM26"]


def test_a_tie_keeps_the_held_contract():
    data = {"ESH26": bars([100] * 3, [5] * 3), "ESM26": bars([110] * 3, [5] * 3)}
    series = build(data)
    assert not series.rolls and series.due is None


def test_skips_a_thin_month(two):
    two["ESJ26"] = bars([105, 106, 107, 108, 109], [0, 1, 1, 0, 0])
    assert set(held(build(two))) == {"ESH26", "ESM26"}


def test_open_interest_rule(two):
    two["ESH26"] = [replace(b, volume=0.0) for b in two["ESH26"]]
    assert build(two, "oi").rolls[0].date == date(2026, 3, 5)


def test_signal_on_the_last_day_is_reported_as_due(two):
    series = build({name: b[:3] for name, b in two.items()})
    assert (series.due, series.rolls) == ("ESM26", ())
    assert build(two).due is None


def test_calendar_rule_before_and_inside_the_delivery_month():
    data = {
        "CLH26": bars(range(50, 70), [1] * 20, start=-20),
        "CLJ26": bars(range(60, 100), [1] * 40, start=-20),
    }
    (roll,) = build(data, "days", days=3).rolls
    assert roll.date == date(2026, 2, 26)
    data["CLH26"] = bars(range(50, 80), [1] * 30, start=-20)
    (roll,) = build(data, "days", days=-7).rolls
    assert roll.date == date(2026, 3, 8)


def test_calendar_rule_waits_for_the_next_contract_instead_of_jumping_over_it():
    data = {
        "CLH26": bars([50] * 6, [1] * 6, start=-6),
        "CLJ26": bars([60, 60, None, None, 60, 60], [1] * 6, start=-6),
        "CLK26": bars([70] * 6, [1] * 6, start=-6),
    }
    series = build(data, "days", days=3)
    assert set(held(series)) == {"CLH26", "CLJ26"}
    assert series.rolls[0].date == date(2026, 2, 28)
    assert series.rolls[0].gap_date == date(2026, 2, 25)


def test_calendar_rule_starts_with_the_last_contract_when_all_are_past():
    data = {"CLF26": bars([50] * 3, [1] * 3), "CLG26": bars([60] * 3, [1] * 3)}
    assert set(held(build(data, "days"))) == {"CLG26"}


@pytest.mark.parametrize("rule", ["volume", "days"])
def test_contract_that_ends_early_forces_a_roll(rule):
    data = {
        "ESM26": bars([100, 101], [9, 9]),
        "ESU26": bars([110, 111, 113], [1, 1, 1]),
        "ESZ26": bars([120, 121, 123], [2, 3, 1]),
    }
    series = build(data, rule)
    (roll,) = series.rolls
    assert roll.forced and roll.date == date(2026, 3, 4)
    assert roll.new == ("ESZ26" if rule == "volume" else "ESU26")


def test_missing_bar_of_the_held_contract_skips_the_day(two):
    two["ESH26"] = bars([100, None, 102, 103, 104], [9, 9, 4, 1, 1])
    series = build(two)
    assert series.skipped == (date(2026, 3, 3),)
    assert len(series.rows) == 4


def test_ratio_refuses_negative_prices(two):
    two["ESH26"] = bars([-37] * 5, [9, 9, 4, 1, 1])
    with pytest.raises(ValueError, match="needs positive prices"):
        build(two, adjust="ratio")
    assert build(two).rolls[0].gap == 149


def test_months_filter(two):
    assert set(held(build(two, months="m"))) == {"ESM26"}
    with pytest.raises(ValueError, match="no bars to use"):
        build(two, months="Z")


@pytest.mark.parametrize(
    ("change", "options", "message"),
    [
        ({"NQU26": bars([1], [1])}, {}, "more than one product: ES, NQ"),
        ({"ESH2026": bars([1], [1])}, {}, "same delivery month"),
        ({"ESM26": bars([1, 1], [1, 1], start=9)}, {}, "share no trading day"),
        ({"ESH26": bars([1], [1]) * 2}, {}, "second bar"),
        ({}, {"months": "A"}, "month codes"),
        ({}, {"months": ""}, "month codes"),
        ({}, {"confirm": 0}, "at least 1"),
        ({}, {"rule": "vol"}, "unknown rule"),
        ({}, {"adjust": "panama"}, "unknown adjustment"),
    ],
)
def test_bad_input(two, change, options, message):
    with pytest.raises(ValueError, match=message):
        build({**two, **change}, **options)


def test_rule_without_its_data_is_an_error(two):
    data = {name: [replace(b, volume=None) for b in rows] for name, rows in two.items()}
    with pytest.raises(ValueError, match="no volume"):
        build(data)
    with pytest.raises(ValueError, match="no bars"):
        build({})


@pytest.mark.parametrize("rule", ["volume", "oi", "days"])
def test_every_daily_change_is_the_change_of_the_contract_held(rule):
    data = load_bars(EXAMPLES)
    closes = {name: {b.date: b.close for b in rows} for name, rows in data.items()}
    points, ratio = build(data, rule, days=15), build(data, rule, "ratio", days=15)
    assert len(points.rolls) == 4
    # On a roll day the position was moved at the previous close, so today's change
    # belongs to the new contract.
    for before, now in pairwise(points.rows):
        own = closes[now.contract]
        expected = own[now.bar.date] - own[before.bar.date]
        assert now.bar.close - before.bar.close == pytest.approx(expected)
    for before, now in pairwise(ratio.rows):
        own = closes[now.contract]
        expected = own[now.bar.date] / own[before.bar.date]
        assert now.bar.close / before.bar.close == pytest.approx(expected)


@pytest.mark.parametrize("rule", ["volume", "oi", "days"])
def test_no_look_ahead_in_the_choice_of_contract(rule):
    data = load_bars(EXAMPLES)
    full = build(data, rule, days=15)
    for count in range(1, len(full.rows)):
        cut = full.rows[count - 1].bar.date
        known = {n: [b for b in rows if b.date <= cut] for n, rows in data.items()}
        part = build(known, rule, days=15)
        assert held(part) == held(full)[:count]
        if part.due:
            assert full.rows[count].contract == part.due


def test_starts_when_the_nearest_contract_does(two):
    # A far contract is often listed first, so it is alone on the first days.
    two["ESZ26"] = bars([120] * 7, [3] * 7, start=-2)
    for rule in ("volume", "days"):
        series = build(two, rule, days=-3)
        assert held(series)[0] == "ESH26"
        assert series.skipped == (date(2026, 2, 28), date(2026, 3, 1))


def test_data_that_starts_too_early_is_reported_and_start_fixes_it():
    data = {
        "ESH26": bars([100] * 4, [1, 1, 900, 900]),
        "ESZ26": bars([120] * 4, [3, 3, 3, 3]),
    }
    series = build(data)
    assert set(held(series)) == {"ESZ26"} and series.overlooked == ("ESH26",)
    fixed = build(data, start=date(2026, 3, 4))
    assert set(held(fixed)) == {"ESH26"} and fixed.overlooked == ()


@pytest.mark.parametrize("rule", ["volume", "oi"])
def test_unknown_activity_of_the_held_contract_is_not_a_signal(rule):
    data = {"ESH26": bars([100] * 4, [500] * 4), "ESM26": bars([110] * 4, [5] * 4)}
    data["ESH26"][1] = replace(data["ESH26"][1], volume=None, open_interest=None)
    assert set(held(build(data, rule))) == {"ESH26"}
