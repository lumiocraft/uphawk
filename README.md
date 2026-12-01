# lumio-upwatch

**A tiny, zero-dependency uptime and latency monitor for HTTP(S) endpoints and TCP ports.**

One Python file. No packages to install, no database, no GitHub Actions plumbing, no account.
Point it at your targets, let cron run it, and ask it for an SLA report whenever you want.

```sh
curl -LO https://github.com/lumiocraft/lumio-upwatch/releases/latest/download/lumio-upwatch.pyz && chmod +x lumio-upwatch.pyz
./lumio-upwatch.pyz init && ./lumio-upwatch.pyz check && ./lumio-upwatch.pyz report
```

![upwatch report](docs/report.png)

![upwatch check](docs/demo.gif)

[![CI](https://github.com/lumiocraft/lumio-upwatch/actions/workflows/ci.yml/badge.svg)](https://github.com/lumiocraft/lumio-upwatch/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/lumiocraft/lumio-upwatch?color=d97706)](https://github.com/lumiocraft/lumio-upwatch/releases)
[![license: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![python: 3.9+](https://img.shields.io/badge/python-3.9%2B-d97706.svg)](https://www.python.org)

## Why upwatch

Inspired by [upptime](https://github.com/upptime/upptime) (15k+ stars), which is excellent but
only runs as a GitHub Actions workflow on a GitHub repo. upwatch is the same idea rebuilt as a
self-contained CLI that runs anywhere Python does: your laptop, a $4 VPS, a cron job, a CI gate.

| | upptime | lumio-upwatch |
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
curl -LO https://github.com/lumiocraft/lumio-upwatch/releases/latest/download/lumio-upwatch.pyz
chmod +x lumio-upwatch.pyz
./lumio-upwatch.pyz --help
```

Windows (PowerShell):

```powershell
curl.exe -LO https://github.com/lumiocraft/lumio-upwatch/releases/latest/download/lumio-upwatch.pyz
python lumio-upwatch.pyz --help
```

`curl.exe` ships with Windows 10 and 11. If you prefer PowerShell's own downloader, `Invoke-WebRequest -Uri <url> -OutFile lumio-upwatch.pyz` does the same thing. There is no `chmod` on Windows: run the file with `python`, as shown.

Verify the download against the checksums published with the release:

```sh
curl -LO https://github.com/lumiocraft/lumio-upwatch/releases/latest/download/SHA256SUMS.txt
sha256sum -c SHA256SUMS.txt        # macOS: shasum -a 256 -c SHA256SUMS.txt
```

```powershell
Get-FileHash lumio-upwatch.pyz -Algorithm SHA256
```

Or with pip:

```sh
pip install git+https://github.com/lumiocraft/lumio-upwatch.git
upwatch --help
```

Or just copy `upwatch.py`. It is the whole program.

## Quickstart

```sh
upwatch init                 # writes ~/.upwatch/targets with one sample target (example.com, a real request: replace it)
$EDITOR ~/.upwatch/targets   # list what to monitor
upwatch check                # one check pass, appended to history
upwatch report               # SLA report from history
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
* * * * * upwatch check >> ~/.upwatch/cron.log 2>&1
```

CI gate / alert hook (exit code 1 when anything is down):

```sh
upwatch check || ./page-the-oncall.sh
```

## What you get

- **Uptime %** over a sliding window (default 24h, `--window 168` for 7 days) and all time.
- **Latency stats**: average, p50, p95, plus a recent-latency sparkline per target.
- **History you can grep**: every check is one JSON object per line in
  `~/.upwatch/history.jsonl`. Rotate it, ship it, query it with `jq`.
- **JSON output** (`--json`) on both `check` and `report` for dashboards and scripts.
- **Sane exit codes**: `0` everything up, `1` something down, `2` bad usage. Built for cron and CI.

## Development

```sh
python3 -m unittest discover -s tests   # 18 tests, no network needed
python3 scripts/make_demo.py            # regenerate docs/ captures
```

`scripts/make_demo.py` runs real `upwatch` checks against throwaway local servers and saves the
ANSI output to `docs/*.txt`. The screenshots and GIF in `docs/` are renders of those captures.

Contributions are welcome: open an issue first for anything bigger than a bug fix, keep the
tool dependency-free, and add a test with each change.

## License

MIT - see [LICENSE](LICENSE).
