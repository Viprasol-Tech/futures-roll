from datetime import date

import pytest

from futures_roll import load_bars
from futures_roll.bars import parse_contract

LAST = date(2026, 3, 20)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ESH26", ("ES", 2026, 3)),
        ("esh2026", ("ES", 2026, 3)),
        ("ESH6", ("ES", 2026, 3)),
        ("CLZ5", ("CL", 2035, 12)),
        ("CLF26.NYM", ("CL", 2026, 1)),
        ("M2KU26", ("M2K", 2026, 9)),
        ("CLZ99", ("CL", 1999, 12)),
        ("ES_202603", ("ES", 2026, 3)),
        ("ES-20260320", ("ES", 2026, 3)),
        ("ES 2026-03", ("ES", 2026, 3)),
        ("ES 03-26", ("ES", 2026, 3)),
    ],
)
def test_contract_names(name, expected):
    assert parse_contract(name, LAST) == expected


@pytest.mark.parametrize("name", ["ES", "ES1!", "ES 13-26", "ES_202613", "ESA26", ""])
def test_unreadable_contract_names(name):
    with pytest.raises(ValueError, match="delivery month"):
        parse_contract(name, LAST)


@pytest.fixture
def write(tmp_path):
    def _write(text, name="ESH26.csv", encoding="utf-8"):
        path = tmp_path / name
        path.write_text(text, encoding=encoding)
        return path

    return _write


def test_one_file_per_contract_with_blank_volume(write):
    path = write(
        "Date,Open,High,Low,Close,Volume\n2026-01-02,1,2,0.5,1.5,\n\n2026-01-05,1,2,1,2,7\n"
    )
    data = load_bars([path])
    assert [(b.date.day, b.close, b.volume) for b in data["ESH26"]] == [(2, 1.5, None), (5, 2, 7)]


def test_contract_column_semicolons_bom_and_other_dates(write):
    text = (
        "Symbol;Time;Open;High;Low;Settle;OI\n"
        "ESH26;20260102;1;2;1;2;5\n"
        "ESM26;2026.01.02;1;2;1;3;6\n"
        "ESM26;2026-01-05 00:00:00-05:00;1;2;1;4;7\n"
    )
    data = load_bars([write(text, "all.csv", "utf-8-sig")])
    assert {name: [b.close for b in rows] for name, rows in data.items()} == {
        "ESH26": [2],
        "ESM26": [3, 4],
    }
    assert data["ESH26"][0].open_interest == 5


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("2026-01-02,1,2,1,nan,1", "line 2: close 'nan' is not a number"),
        ("2026-01-02,1,2,1,,1", "line 2: close '' is not a number"),
        ("2026-01-02,1,2,1,1,-1", "volume '-1' is negative"),
        ("2026-01-02 09:30,1,2,1,1,1", "only daily bars"),
        ("01/02/2026,1,2,1,1,1", "line 2: Invalid isoformat"),
        ("2026-01-02,1,2,1", "too few columns"),
        ("2026-01-02,1,2,1,1,1\n2026-01-02,1,2,1,1,1", "line 3: second bar for ESH26"),
    ],
)
def test_bad_rows_name_the_line(write, row, message):
    with pytest.raises(ValueError, match=message):
        load_bars([write("date,open,high,low,close,volume\n" + row + "\n")])


def test_bad_headers(write):
    with pytest.raises(ValueError, match=r"missing column\(s\): high, low"):
        load_bars([write("date,open,close\n")])
    with pytest.raises(ValueError, match="missing column"):
        load_bars([write("")])
    with pytest.raises(ValueError, match="contract is empty"):
        load_bars([write("date,contract,open,high,low,close\n2026-01-02,,1,1,1,1\n")])
