# Changelog

All notable changes to this project are documented here. Format based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning follows
[SemVer](https://semver.org/).

## [0.1.0] - 2026-12-27

### Added
- `build()`: joins single futures contracts into one continuous daily series, with
  volume, open interest or calendar rolls and difference, ratio or no adjustment.
- `load_bars()`: CSV loader for one file per contract or one file for all, with
  errors that name the line.
- `futures-roll` CLI with a roll log, CSV and JSON output, and notes about forced
  rolls, missing bars and rolls that are due.
- Example contracts in `examples/`.
