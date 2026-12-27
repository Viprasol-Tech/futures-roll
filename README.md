<div align="center">

<img src="docs/assets/logo.png" alt="Viprasol Tech logo" width="120" />

# futures-roll

**Turn single futures contracts into one continuous, back-adjusted price series, and see every roll.**

_Built and maintained by [Viprasol Tech](https://viprasol.com) — Fintech Experts. Full-Stack Builders._

[![CI](https://img.shields.io/github/actions/workflow/status/Viprasol-Tech/futures-roll/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/Viprasol-Tech/futures-roll/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-black?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen?style=flat-square)](pyproject.toml)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-261230?style=flat-square)](https://github.com/astral-sh/ruff)
[![Telegram](https://img.shields.io/badge/Telegram-help-26A5E4?style=flat-square)](https://t.me/viprasol_help)

</div>

---

Futures contracts expire, so a long backtest needs several of them joined together. Join them as they are and every switch leaves a price jump that nobody ever earned or lost. In the example below, the joined prices rise by 4.70 while someone holding the contracts made 0.03.

`futures-roll` picks the contract to hold on each day, removes the jumps, and **prints a log of every roll** so you can check them.

It is a `futures-roll` CLI and a typed Python library with **zero dependencies**.

> ## ⚠️ Disclaimer
> This software is for **educational and research purposes only** and is **not financial advice**. Use at your own risk.

## ✨ Features

- 🔁 **Three roll rules:** volume, open interest, or a fixed number of days before the delivery month.
- 🧷 **Difference or ratio back-adjustment,** or none. The newest contract always keeps its real prices.
- 🚫 **No look-ahead:** today's volume decides tomorrow's contract. The tests rebuild the example series day by day to check it.
- 📏 **Gaps measured properly:** both closes come from the same day.
- ⏭️ **Skips thin months:** the volume rule goes to the busiest later contract, not just the next one.
- 🔔 **Tells you when a roll is due** on the next trading day.
- 🔎 **Points out data problems:** contracts that end early, missing bars, data that starts too early, adjusted prices below zero.
- 📥 **Flexible CSV reader:** one file per contract or one file for all. A bad row stops the run with its line number.

## 🚀 Quickstart

```bash
git clone https://github.com/Viprasol-Tech/futures-roll.git
cd futures-roll
python -m pip install .
futures-roll "examples/CL*.csv" -o continuous.csv
```

```text
128 days, 2026-01-05 to 2026-07-01, 4 roll(s)

  Roll date   From   To        Old close     New close         Gap
  2026-03-17  CLJ26  CLK26          70.2         71.38       +1.18
  2026-04-16  CLK26  CLM26         71.21         72.36       +1.15
  2026-05-15  CLM26  CLN26         75.72         76.87       +1.15
  2026-06-16  CLN26  CLQ26         72.98         74.17       +1.19

Close, first day to last day
  Contracts joined as they are          +4.7
  Adjusted (difference)                +0.03
```

`continuous.csv` has one row per day:

```text
date,contract,open,high,low,close,volume,open_interest,raw_close
2026-01-05,CLJ26,74.77,75.27,74.4,74.63,1431,5475,69.96
2026-01-06,CLJ26,74.69,75.17,74.5,74.96,1010,5580,70.29
```

`raw_close` is the price that really traded. Use it for position sizing and margin, and the adjusted prices for signals and P&L. The example data is made up.

More options:

```bash
futures-roll "examples/CL*.csv" --rule days --days 15 --adjust ratio
futures-roll "examples/CL*.csv" --rule oi --confirm 2 --json
python -m futures_roll examples/CLJ26.csv examples/CLK26.csv --adjust none
```

| Option | Meaning |
|---|---|
| `-o`, `--output FILE` | Write the continuous series to a CSV. |
| `--rule volume` | Roll the day after a later contract traded more than the one held (default). `oi` does the same with open interest. |
| `--confirm 2` | The later contract must lead this many days in a row. |
| `--rule days --days 5` | Roll 5 calendar days before the delivery month starts. `--days=-7` rolls on the 8th of the delivery month, which suits index futures. |
| `--adjust difference` | Add each gap to all earlier prices (default). `ratio` multiplies instead, `none` keeps the jumps. |
| `--months HMUZ` | Only use these delivery months. |
| `--start 2026-01-05` | Ignore bars before this day. |
| `--json` | Print the report as JSON. |

Exit codes: `0` fine, `2` bad input.

### Difference or ratio?

- **Difference** keeps point moves right, so P&L in points or money is right. Percentage returns are not, and old prices can fall below zero.
- **Ratio** keeps percentage returns right. It needs positive prices on roll days, so it refuses data such as WTI crude in April 2020.

## 📥 Input

Daily bars with a header. Column names are not case-sensitive.

| Field | Accepted names |
|---|---|
| date | `date`, `datetime`, `time`, `timestamp`, `ts_event`, holding `2026-01-31`, `2026.01.31`, `2026/01/31` or `20260131` |
| prices | `open`, `high`, `low`, and `close`, `settle`, `settlement` or `last` |
| volume (for `--rule volume`) | `volume`, `vol` |
| open interest (for `--rule oi`) | `open_interest`, `openinterest`, `oi` |
| contract (optional) | `contract`, `symbol`, `ticker`, `instrument`. Without it, the file name is the contract. |

Contract names must show the delivery month: `ESH26`, `ESH2026`, `ESH6`, `CLF26.NYM`, `ES_202603` or `ES 03-26`. Use one product per run.

## 🐍 Library use

```python
from glob import glob

from futures_roll import build, load_bars

series = build(load_bars(glob("examples/CL*.csv")), rule="volume", adjust="ratio")
print(len(series.rows), len(series.rolls))  # 128 4

roll = series.rolls[0]
print(roll.date, roll.old, roll.new, round(roll.gap, 2))  # 2026-03-17 CLJ26 CLK26 1.18
```

`build()` accepts any mapping of contract name to `Bar` objects, so you can skip the CSV.

## 📐 How it works

1. Contracts are sorted by delivery month. The series starts on the first day the nearest contract trades, with the busiest contract that day, or with the first one not yet due to roll for `--rule days`.
2. After each close, the rule compares the held contract with all later ones. A signal takes effect on the next day the new contract trades. If the held contract's volume or open interest is blank, that day gives no signal. The series never goes back to an earlier contract.
3. The gap is new close minus old close on the last day before the roll. If the two did not both trade that day, the latest shared day before it is used, and a note says so.
4. Working backwards from the newest contract, each gap is applied to all earlier prices.

## 🚧 Limits

- **Daily bars only.** A time of day in the date column is an error.
- **History changes with every roll.** That is how back-adjustment works: store the raw contracts and rebuild.
- **Open interest is published late.** Many exchanges release the final figure the next morning, so check that you would have had it before the open.
- **Trading costs of the roll are not included.** Subtract the spread and fees in your backtest.
- **Missing bars are the one place where later data is used.** If the held contract has no bar on a day but trades again later, the day is left out. If it never trades again, the roll is forced and noted. A rebuild on a day with late data can therefore differ from a later one.
- **Start with a front contract.** If your files begin years before the first contract became the busiest one, the series can jump to a far contract and stay there. A note warns you; use `--start`.

## 🗺️ Roadmap

- [ ] Forward adjustment, which keeps old prices fixed
- [ ] Intraday bars that follow the daily roll dates
- [ ] Second and third contract series for spread research

## 🤝 Contributing

Issues and PRs are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## 📬 Contact — Viprasol Tech Private Limited

- 🌐 Website: [viprasol.com](https://viprasol.com)
- ✉️ Email: [support@viprasol.com](mailto:support@viprasol.com)
- 💬 Telegram: [t.me/viprasol_help](https://t.me/viprasol_help) · 📱 WhatsApp: +91 96336 52112
- 🐙 GitHub: [@Viprasol-Tech](https://github.com/Viprasol-Tech) · 💼 [LinkedIn](https://www.linkedin.com/in/viprasol/) · 𝕏 [@viprasol](https://twitter.com/viprasol)

> *Viprasol Tech — fintech software, algorithmic trading systems, MT4/MT5 bots,
> AI voice agents, and B2B SaaS. Need a custom build? [Get in touch](mailto:support@viprasol.com).*

## 📄 License

[MIT](LICENSE) © 2025 Viprasol Tech Private Limited
