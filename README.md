# lumio-uphawk

**A tiny, zero-dependency uptime and latency monitor for HTTP(S) endpoints and TCP ports.**

One Python file. No packages to install, no database, no GitHub Actions plumbing, no account.
Point it at your targets, let cron run it, and ask it for an SLA report whenever you want.

```sh
curl -LO https://github.com/lumiocraft/lumio-uphawk/releases/latest/download/lumio-uphawk.pyz && chmod +x lumio-uphawk.pyz
./lumio-uphawk.pyz init && ./lumio-uphawk.pyz check && ./lumio-uphawk.pyz report
```

![uphawk report](docs/report.png)

![uphawk check](docs/demo.gif)

[![CI](https://github.com/lumiocraft/lumio-uphawk/actions/workflows/ci.yml/badge.svg)](https://github.com/lumiocraft/lumio-uphawk/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/lumiocraft/lumio-uphawk?color=d97706)](https://github.com/lumiocraft/lumio-uphawk/releases)
[![license: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![python: 3.9+](https://img.shields.io/badge/python-3.9%2B-d97706.svg)](https://www.python.org)

## Why uphawk

Inspired by [upptime](https://github.com/upptime/upptime) (15k+ stars), which is excellent but
only runs as a GitHub Actions workflow on a GitHub repo. uphawk is the same idea rebuilt as a
self-contained CLI that runs anywhere Python does: your laptop, a $4 VPS, a cron job, a CI gate.

| | upptime | lumio-uphawk |
|---|---|---|
| Where it runs | GitHub Actions only | anywhere (cron, CI, laptop, VPS) |
| Setup | template repo + config + Actions | one file |
| Dependencies | Actions runtime | none (Python 3.9+ stdlib only) |
| Storage | git commits | append-only JSONL you own |
| Reports | generated status site | instant terminal/JSON SLA report |
| Latency percentiles | no | avg / p50 / p95 + sparkline |
| Exit codes for alerting | no | yes (0 all up, 1 any down, 2 usage) |

## Install

One file, no packages to add. Python 3.9 or newer is required on every platform.

macOS and Linux:

```sh
curl -LO https://github.com/lumiocraft/lumio-uphawk/releases/latest/download/lumio-uphawk.pyz
chmod +x lumio-uphawk.pyz
./lumio-uphawk.pyz --help
```

Windows (PowerShell):

```powershell
curl.exe -LO https://github.com/lumiocraft/lumio-uphawk/releases/latest/download/lumio-uphawk.pyz
python lumio-uphawk.pyz --help
```

`curl.exe` ships with Windows 10 and 11. If you prefer PowerShell's own downloader, `Invoke-WebRequest -Uri <url> -OutFile lumio-uphawk.pyz` does the same thing. There is no `chmod` on Windows: run the file with `python`, as shown.

Verify the download against the checksums published with the release:

```sh
curl -LO https://github.com/lumiocraft/lumio-uphawk/releases/latest/download/SHA256SUMS.txt
sha256sum -c SHA256SUMS.txt        # macOS: shasum -a 256 -c SHA256SUMS.txt
```

```powershell
Get-FileHash lumio-uphawk.pyz -Algorithm SHA256
```

Or with pip:

```sh
pip install git+https://github.com/lumiocraft/lumio-uphawk.git
uphawk --help
```

Or just copy `uphawk.py`. It is the whole program.

## Quickstart

```sh
uphawk init                 # writes ~/.uphawk/targets with one sample target (example.com, a real request: replace it)
$EDITOR ~/.uphawk/targets   # list what to monitor
uphawk check                # one check pass, appended to history
uphawk report               # SLA report from history
```

Targets file:

```text
# name = address        (or just the address)
shop-web = https://shop.example.com
shop-api = https://shop.example.com/health
postgres = db.internal:5432
```

Cron every minute:

```cron
* * * * * uphawk check >> ~/.uphawk/cron.log 2>&1
```

CI gate / alert hook (exit code 1 when anything is down):

```sh
uphawk check || ./page-the-oncall.sh
```

## What you get

- **Uptime %** over a sliding window (default 24h, `--window 168` for 7 days) and all time.
- **Latency stats**: average, p50, p95, plus a recent-latency sparkline per target.
- **History you can grep**: every check is one JSON object per line in
  `~/.uphawk/history.jsonl`. Rotate it, ship it, query it with `jq`.
- **JSON output** (`--json`) on both `check` and `report` for dashboards and scripts.
- **Sane exit codes**: `0` everything up, `1` something down, `2` bad usage. Built for cron and CI.

## Development

```sh
python3 -m unittest discover -s tests   # 18 tests, no network needed
python3 scripts/make_demo.py            # regenerate docs/ captures
```

`scripts/make_demo.py` runs real `uphawk` checks against throwaway local servers and saves the
ANSI output to `docs/*.txt`. The screenshots and GIF in `docs/` are renders of those captures.

Contributions are welcome: open an issue first for anything bigger than a bug fix, keep the
tool dependency-free, and add a test with each change.

## License

MIT - see [LICENSE](LICENSE).
