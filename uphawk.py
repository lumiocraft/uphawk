#!/usr/bin/env python3
"""uphawk: a tiny, zero-dependency uptime and latency monitor.

Checks HTTP(S) endpoints and TCP ports, appends every result to a JSONL
history file, and prints SLA reports with uptime percentages and latency
percentiles. Runs anywhere Python 3.9+ runs; friendly to cron and CI.
"""
import argparse
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

VERSION = "1.1.0"
USER_AGENT = "uphawk/" + VERSION
SPARK = "▁▂▃▄▅▆▇█"

DEFAULT_DIR = os.path.join(os.path.expanduser("~"), ".uphawk")


class UphawkError(Exception):
    pass


def utcnow():
    return datetime.now(timezone.utc)


def iso(ts):
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- targets

def parse_target(line, lineno):
    """Parse one targets-file line into a target dict.

    Formats:
        https://example.com
        db.internal:5432
        friendly name = https://example.com/health
    """
    raw = line.strip()
    if not raw or raw.startswith("#"):
        return None
    if "=" in raw:
        name, addr = (p.strip() for p in raw.split("=", 1))
    else:
        name = addr = raw
    if addr.startswith("tcp://"):
        addr = addr[len("tcp://"):]
    if addr.startswith("http://") or addr.startswith("https://"):
        kind = "http"
    elif ":" in addr and addr.rsplit(":", 1)[1].isdigit():
        kind = "tcp"
    else:
        raise UphawkError("line %d: cannot understand target %r "
                           "(want an http(s):// URL or host:port)" % (lineno, raw))
    return {"name": name, "addr": addr, "kind": kind}


def load_targets(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    targets = []
    for lineno, line in enumerate(text.splitlines(), 1):
        t = parse_target(line, lineno)
        if t:
            targets.append(t)
    if not targets:
        raise UphawkError("no targets found in %s" % path)
    return targets


# ---------------------------------------------------------------- checks

def friendly_error(exc):
    """Plain words for what went wrong, instead of a Python class name."""
    text = str(exc)
    low = text.lower()
    if isinstance(exc, socket.timeout) or "timed out" in low:
        return "timed out"
    if isinstance(exc, ConnectionRefusedError) or "connection refused" in low:
        return "connection refused"
    if isinstance(exc, socket.gaierror) or "name or service not known" in low or "nodename" in low:
        return "host not found"
    if "certificate" in low:
        return "TLS certificate problem"
    if isinstance(exc, urllib.error.URLError):
        return "unreachable: %s" % (str(getattr(exc, "reason", "")) or text)[:80]
    return text[:80] if text else type(exc).__name__


def short(text, limit):
    """Cut long text at a word boundary so a report column never ends mid-word."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space >= limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "\u2026"


def check_http(addr, timeout):
    start = time.monotonic()
    status = None
    err = None
    ctx = ssl.create_default_context()
    req = urllib.request.Request(addr, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = resp.status
            resp.read(512)
        ok = 200 <= status < 400
        if not ok:
            err = "HTTP %d" % status
    except urllib.error.HTTPError as exc:
        status = exc.code
        ok = False
        err = "HTTP %d" % exc.code
    except Exception as exc:  # URLError, ssl errors, timeouts
        ok = False
        err = friendly_error(exc)
    ms = (time.monotonic() - start) * 1000.0
    return ok, ms, status, err


def check_tcp(addr, timeout):
    host, port_s = addr.rsplit(":", 1)
    start = time.monotonic()
    try:
        with socket.create_connection((host, int(port_s)), timeout=timeout):
            pass
        return True, (time.monotonic() - start) * 1000.0, None, None
    except Exception as exc:
        return False, (time.monotonic() - start) * 1000.0, None, friendly_error(exc)


def run_checks(targets, timeout):
    records = []
    for t in targets:
        if t["kind"] == "http":
            ok, ms, status, err = check_http(t["addr"], timeout)
        else:
            ok, ms, status, err = check_tcp(t["addr"], timeout)
            status = None
        records.append({
            "ts": iso(utcnow()),
            "name": t["name"],
            "addr": t["addr"],
            "kind": t["kind"],
            "up": bool(ok),
            "ms": round(ms, 1),
            "err": err,
        })
    return records


# ---------------------------------------------------------------- history

def append_history(path, records):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, separators=(",", ":")) + "\n")


def read_history(path, since=None):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if since is not None and parse_iso(r["ts"]) < since:
                continue
            out.append(r)
    return out


# ---------------------------------------------------------------- stats

def percentile(sorted_vals, pct):
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (len(sorted_vals) - 1) * pct / 100.0
    low = int(rank)
    high = min(low + 1, len(sorted_vals) - 1)
    frac = rank - low
    return sorted_vals[low] * (1 - frac) + sorted_vals[high] * frac


def stats_for(records):
    """Aggregate stats for the records of one target."""
    total = len(records)
    if total == 0:
        return None
    ups = sum(1 for r in records if r["up"])
    lat = sorted(r["ms"] for r in records if r["up"])
    last = records[-1]
    return {
        "checks": total,
        "up_checks": ups,
        "uptime": 100.0 * ups / total,
        "avg_ms": (sum(lat) / len(lat)) if lat else None,
        "p50_ms": percentile(lat, 50),
        "p95_ms": percentile(lat, 95),
        "last_up": last["up"],
        "last_ts": last["ts"],
        "last_err": last["err"],
    }


def sparkline(records, width=16):
    """Sparkline of recent latency: dim ▁ for down checks, height ~ latency."""
    recent = records[-width:]
    if not recent:
        return ""
    vals = [r["ms"] for r in recent if r["up"]]
    top = max(vals) if vals else 1.0
    top = top or 1.0
    chars = []
    for r in recent:
        if not r["up"]:
            chars.append("✕")
        else:
            idx = int(round((r["ms"] / top) * (len(SPARK) - 1)))
            chars.append(SPARK[max(0, min(idx, len(SPARK) - 1))])
    return "".join(chars)


# ---------------------------------------------------------------- output

class Palette:
    def __init__(self, enabled):
        self.enabled = enabled

    def _wrap(self, code, text):
        if not self.enabled:
            return text
        return "\x1b[%sm%s\x1b[0m" % (code, text)

    def green(self, t): return self._wrap("32", t)
    def red(self, t): return self._wrap("31", t)
    def yellow(self, t): return self._wrap("33", t)
    def dim(self, t): return self._wrap("90", t)
    def bold(self, t): return self._wrap("1", t)
    def accent(self, t): return self._wrap("1;33", t)


def fmt_ms(v):
    if v is None:
        return "-"
    if v >= 1000:
        return "%.2fs" % (v / 1000.0)
    return "%.0fms" % v


def fmt_pct(v):
    if v is None:
        return "-"
    if v >= 100:
        return "100%"
    if v > 99.99:
        return "99.99%"
    return "%.2f%%" % v


def ago(ts_text, now):
    delta = now - parse_iso(ts_text)
    secs = int(delta.total_seconds())
    if secs < 60:
        return "%ds ago" % secs
    if secs < 3600:
        return "%dm ago" % (secs // 60)
    if secs < 86400:
        return "%dh ago" % (secs // 3600)
    return "%dd ago" % (secs // 86400)


def render_report(names, history, window, now, pal):
    """Render the SLA report table. Returns (text, all_up)."""
    since = now - window if window else None
    rows = []
    all_up = True
    for name in names:
        mine_all = [r for r in history if r["name"] == name]
        mine_win = [r for r in mine_all if since is None or parse_iso(r["ts"]) >= since]
        st_all = stats_for(mine_all)
        st_win = stats_for(mine_win)
        if st_all is None:
            rows.append((name, "NO DATA", None, None, None, None, None, "", None))
            all_up = False
            continue
        if not st_all["last_up"]:
            all_up = False
        rows.append((
            name,
            "UP" if st_all["last_up"] else "DOWN",
            st_win["uptime"] if st_win else None,
            st_all["uptime"],
            st_all["avg_ms"],
            st_all["p95_ms"],
            st_all["checks"],
            sparkline(mine_all),
            st_all,
        ))

    win_label = "24h" if window == timedelta(hours=24) else (
        "7d" if window == timedelta(days=7) else "win")
    header = ("TARGET", "STATUS", "UP %s" % win_label, "UP ALL",
              "AVG", "P95", "CHECKS", "RECENT", "LAST CHECK")
    lines = []
    lines.append(pal.bold("uphawk report") + pal.dim("  ·  %s" %
                 now.strftime("%Y-%m-%d %H:%M UTC")))
    lines.append("")
    tbl = []
    for (name, status, up_win, up_all, avg, p95, checks, spark, st_all) in rows:
        if status == "UP":
            status_s = pal.green("● UP")
        elif status == "DOWN":
            status_s = pal.red("● DOWN")
        else:
            status_s = pal.yellow("● NO DATA")
        last = pal.dim(ago(st_all["last_ts"], now)) if st_all else "-"
        if st_all and not st_all["last_up"] and st_all["last_err"]:
            last = pal.red(short(st_all["last_err"], 28))
        tbl.append((name, status_s, fmt_pct(up_win), fmt_pct(up_all),
                    fmt_ms(avg), fmt_ms(p95), "0" if checks is None else str(checks),
                    pal.accent(spark), last))

    ansi = re.compile("\x1b\\[[0-9;]*m")
    widths = [len(h) for h in header]
    plain = [[ansi.sub("", cell) for cell in r] for r in tbl]
    for r in plain:
        for i, cell in enumerate(r):
            widths[i] = max(widths[i], len(cell))
    lines.append("  ".join(h.ljust(widths[i]) for i, h in enumerate(header)))
    lines.append("  ".join("-" * widths[i] for i in range(len(header))))
    for i, r in enumerate(tbl):
        pad_cells = []
        for j, cell in enumerate(r):
            pad_cells.append(cell + " " * (widths[j] - len(plain[i][j])))
        lines.append("  ".join(pad_cells))
    ups = sum(1 for r in rows if r[1] == "UP")
    lines.append("")
    summary = "%d/%d targets up" % (ups, len(rows))
    lines.append(pal.green(summary) if ups == len(rows) else pal.red(summary))
    return "\n".join(lines), all_up


# ---------------------------------------------------------------- commands

def cmd_check(args):
    try:
        targets = load_targets(args.targets)
    except (UphawkError, OSError) as exc:
        print("uphawk: %s" % exc, file=sys.stderr)
        return 2
    records = run_checks(targets, args.timeout)
    append_history(args.history, records)
    pal = Palette(args.color)
    if args.json:
        print(json.dumps(records, indent=2))
    else:
        for r in records:
            mark = pal.green("✓ UP  ") if r["up"] else pal.red("✗ DOWN")
            detail = r["err"] if r["err"] else fmt_ms(r["ms"])
            print("%s %-28s %-10s %s" % (mark, r["name"], r["kind"], detail))
    return 0 if all(r["up"] for r in records) else 1


def cmd_report(args):
    history = read_history(args.history)
    names = []
    if args.targets and os.path.exists(args.targets):
        try:
            names = [t["name"] for t in load_targets(args.targets)]
        except UphawkError:
            names = []
    if not names:
        seen = {}
        for r in history:
            seen.setdefault(r["name"], None)
        names = list(seen)
    pal = Palette(args.color)
    now = utcnow()
    window = timedelta(hours=args.window) if args.window else None
    if args.json:
        out = {}
        for name in names:
            mine = [r for r in history if r["name"] == name]
            st = stats_for(mine)
            if st:
                out[name] = st
        print(json.dumps(out, indent=2))
        return 0
    text, all_up = render_report(names, history, window, now, pal)
    print(text)
    return 0 if all_up else 1


def cmd_init(args):
    sample = ("# uphawk targets: one per line\n"
              "# name = https://example.com/health   or just the address\n"
              "# The next line is a real target: 'uphawk check' will send a request to\n"
              "# https://example.com. Replace it with your own service or delete it.\n"
              "example = https://example.com\n"
              "# database = localhost:5432   # uncomment for your own service\n")
    path = args.targets
    if os.path.exists(path):
        print("uphawk: %s already exists" % path, file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(sample)
    print("wrote %s - edit it first: the sample target example.com is a real request, "
          "replace it with your own service. Then run: uphawk check" % path)
    return 0


def build_parser():
    p = argparse.ArgumentParser(
        prog="uphawk",
        description="Tiny zero-dependency uptime and latency monitor for "
                    "HTTP(S) endpoints and TCP ports.")
    p.add_argument("--version", action="version", version="uphawk " + VERSION)
    p.add_argument("--targets", default=os.path.join(DEFAULT_DIR, "targets"),
                   help="targets file (default: ~/.uphawk/targets)")
    p.add_argument("--history", default=os.path.join(DEFAULT_DIR, "history.jsonl"),
                   help="history file (default: ~/.uphawk/history.jsonl)")
    p.add_argument("--timeout", type=float, default=5.0,
                   help="per-target timeout in seconds (default: 5)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--no-color", dest="color", action="store_false",
                   help="disable ANSI colors")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="write a sample targets file")
    ck = sub.add_parser("check", help="check every target once, append to history")
    # --json also lives on the parser above; repeat it here so both
    # "uphawk --json check" and "uphawk check --json" parse.
    ck.add_argument("--json", action="store_true", help="machine-readable output")
    rp = sub.add_parser("report", help="print the SLA report from history")
    rp.add_argument("--json", action="store_true", help="machine-readable output")
    rp.add_argument("--window", type=float, default=24,
                    help="sliding window in hours for the UP column "
                         "(default: 24; 0 = all time)")
    return p


def _safe_streams():
    """Legacy Windows code pages (cp1252, cp437) cannot print the check marks and bars.
    Print '?' instead of crashing with UnicodeEncodeError."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None):
    _safe_streams()
    args = build_parser().parse_args(argv)
    tty = sys.stdout.isatty() if hasattr(sys.stdout, "isatty") else False
    args.color = args.color and (tty or os.environ.get("UPHAWK_FORCE_COLOR") == "1")
    if args.command == "init":
        return cmd_init(args)
    if args.command == "check":
        return cmd_check(args)
    if args.command == "report":
        return cmd_report(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
