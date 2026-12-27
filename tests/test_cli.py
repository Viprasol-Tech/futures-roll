import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from futures_roll.cli import main

EXAMPLES = str(Path(__file__).parents[1] / "examples" / "CL*.csv")
HEADER = "contract,date,open,high,low,close,volume\n"


def test_report_and_csv(tmp_path, capsys):
    target = tmp_path / "out.csv"
    assert main([EXAMPLES, "-o", str(target)]) == 0
    out = capsys.readouterr().out
    assert "128 days, 2026-01-05 to 2026-07-01, 4 roll(s)" in out
    assert "2026-03-17  CLJ26  CLK26" in out
    assert "Note:" not in out
    with target.open(newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 128
    assert (rows[0]["contract"], rows[-1]["contract"]) == ("CLJ26", "CLQ26")
    assert float(rows[0]["close"]) - float(rows[0]["raw_close"]) == pytest.approx(4.67)
    assert rows[-1]["close"] == rows[-1]["raw_close"]
    assert max(len(row["close"]) for row in rows) <= 5  # no float noise


def test_json(capsys):
    assert main([EXAMPLES, "--json", "--rule", "oi"]) == 0
    data = json.loads(capsys.readouterr().out)
    gaps = sum(roll["gap"] for roll in data["rolls"])
    assert data["raw_change"] - data["adjusted_change"] == pytest.approx(gaps)
    assert data["contract"] == "CLQ26"


def test_ratio_report_is_in_percent(capsys):
    assert main([EXAMPLES, "--adjust", "ratio"]) == 0
    assert "%" in capsys.readouterr().out.split("Adjusted (ratio)")[1]


def test_notes(tmp_path, capsys):
    path = tmp_path / "all.csv"
    path.write_text(
        HEADER + "NGH26,2026-01-05,3,3,3,3,9\nNGH26,2026-01-07,3,3,3,3,9\n"
        "NGJ26,2026-01-05,1,1,1,1,1\nNGJ26,2026-01-06,1,1,1,1,1\nNGJ26,2026-01-08,1,1,1,1,1\n"
        "NGK26,2026-01-08,9,9,9,9,5\n"
    )
    assert main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "1 day(s) left out" in out
    assert "NGH26 has no bars from 2026-01-08 on" in out
    assert "gap is from 2026-01-05" in out
    assert "A roll to NGK26 is due" in out


def test_note_when_adjusted_prices_go_negative(tmp_path, capsys):
    path = tmp_path / "all.csv"
    path.write_text(
        HEADER + "NGH26,2026-01-05,5,5,5,5,9\nNGH26,2026-01-06,9,9,9,9,1\n"
        "NGJ26,2026-01-06,2,2,2,2,5\nNGJ26,2026-01-07,2,2,2,2,5\n"
    )
    assert main([str(path)]) == 0
    assert "Use --adjust ratio" in capsys.readouterr().out


def test_errors_exit_2(tmp_path, capsys):
    path = tmp_path / "ESH26.csv"
    path.write_text("date,open,high,low,close,volume\n2026-01-05,1,1,1,1,1\n")
    before = path.read_text()
    assert main([str(tmp_path / "none*.csv")]) == 2
    assert main([str(path), "-o", str(path)]) == 2
    assert main([str(path), "--rule", "oi"]) == 2
    assert main([str(path), "-o", str(tmp_path / "missing" / "x.csv")]) == 2
    assert path.read_text() == before
    err = capsys.readouterr().err
    assert "no such file" in err and "is an input file" in err and "no open interest" in err


def test_module_entry_point():
    run = subprocess.run(
        [sys.executable, "-m", "futures_roll", "--help"], capture_output=True, text=True
    )
    assert run.returncode == 0 and "continuous price series" in run.stdout


@pytest.mark.parametrize("first", ["0", "-37"])
def test_ratio_report_without_a_positive_first_price(tmp_path, capsys, first):
    path = tmp_path / "all.csv"
    path.write_text(HEADER + f"CLK26,2020-04-20,1,1,1,{first},9\nCLK26,2020-04-21,1,1,1,1,9\n")
    assert main([str(path), "--adjust", "ratio"]) == 0
    assert capsys.readouterr().out.count("n/a") == 2


def test_prices_in_the_roll_log_are_not_rounded(tmp_path, capsys):
    path = tmp_path / "all.csv"
    path.write_text(
        HEADER + "NQH26,2026-03-12,1,1,1,21000.25,1\nNQM26,2026-03-12,1,1,1,21234.75,1\n"
        "NQH26,2026-03-13,1,1,1,21000.25,1\nNQM26,2026-03-13,1,1,1,21234.75,5\n"
        "NQM26,2026-03-16,1,1,1,21240,5\n"
    )
    assert main([str(path), "--rule", "volume"]) == 0
    out = capsys.readouterr().out
    assert "21,000.25" in out and "21,234.75" in out and "+234.5" in out


def test_start_option_and_overlooked_note(tmp_path, capsys):
    path = tmp_path / "all.csv"
    path.write_text(
        HEADER + "NQH26,2026-01-05,1,1,1,1,1\nNQZ26,2026-01-05,1,1,1,1,3\n"
        "NQH26,2026-01-06,1,1,1,1,900\nNQZ26,2026-01-06,1,1,1,1,3\n"
    )
    assert main([str(path)]) == 0
    assert "use --start" in capsys.readouterr().out
    assert main([str(path), "--start", "2026-01-06"]) == 0
    assert "Note:" not in capsys.readouterr().out
