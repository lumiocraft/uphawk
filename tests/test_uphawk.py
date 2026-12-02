import json
import os
import re
import socket
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import uphawk


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ok":
            self.send_response(200)
        elif self.path == "/redirect":
            self.send_response(301)
            self.send_header("Location", "/ok")
        else:
            self.send_response(500)
        self.end_headers()
        self.wfile.write(b"x")

    def log_message(self, *a):
        pass


class Servers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = HTTPServer(("127.0.0.1", 0), Handler)
        cls.http_port = cls.http.server_address[1]
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.tcp = socket.socket()
        cls.tcp.bind(("127.0.0.1", 0))
        cls.tcp.listen(16)
        cls.tcp_port = cls.tcp.getsockname()[1]

        def accept_loop():
            while True:
                try:
                    conn, _ = cls.tcp.accept()
                    conn.close()
                except OSError:
                    return

        threading.Thread(target=accept_loop, daemon=True).start()
        dead = socket.socket()
        dead.bind(("127.0.0.1", 0))
        cls.dead_port = dead.getsockname()[1]
        dead.close()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.tcp.close()


class TestParseTargets(unittest.TestCase):
    def test_http_and_tcp_and_names(self):
        t = uphawk.parse_target("web = https://example.com/x", 1)
        self.assertEqual(t, {"name": "web", "addr": "https://example.com/x", "kind": "http"})
        t = uphawk.parse_target("db.internal:5432", 1)
        self.assertEqual(t["kind"], "tcp")
        self.assertEqual(t["name"], "db.internal:5432")
        self.assertIsNone(uphawk.parse_target("# comment", 1))
        self.assertIsNone(uphawk.parse_target("   ", 1))

    def test_tcp_scheme_prefix_accepted(self):
        t = uphawk.parse_target("tcp://db.internal:5432", 1)
        self.assertEqual(t["kind"], "tcp")
        self.assertEqual(t["addr"], "db.internal:5432")

    def test_bad_target_raises(self):
        with self.assertRaises(uphawk.UphawkError):
            uphawk.parse_target("just-a-word", 1)

    def test_load_targets_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write("# c\n\nhttps://a.example\nb = host:1234\n")
            path = fh.name
        targets = uphawk.load_targets(path)
        os.unlink(path)
        self.assertEqual(len(targets), 2)
        self.assertEqual(targets[1]["name"], "b")
        with self.assertRaises(uphawk.UphawkError):
            with tempfile.NamedTemporaryFile("w", delete=False) as fh:
                fh.write("# nothing here\n")
                p2 = fh.name
            try:
                uphawk.load_targets(p2)
            finally:
                os.unlink(p2)


class TestChecks(Servers):
    def test_http_up(self):
        ok, ms, status, err = uphawk.check_http("http://127.0.0.1:%d/ok" % self.http_port, 2)
        self.assertTrue(ok)
        self.assertEqual(status, 200)
        self.assertIsNone(err)
        self.assertGreaterEqual(ms, 0)

    def test_http_500_is_down(self):
        ok, ms, status, err = uphawk.check_http("http://127.0.0.1:%d/bad" % self.http_port, 2)
        self.assertFalse(ok)
        self.assertEqual(status, 500)
        self.assertEqual(err, "HTTP 500")

    def test_http_redirect_counts_up(self):
        ok, ms, status, err = uphawk.check_http("http://127.0.0.1:%d/redirect" % self.http_port, 2)
        self.assertTrue(ok)

    def test_http_refused(self):
        ok, ms, status, err = uphawk.check_http("http://127.0.0.1:%d/" % self.dead_port, 2)
        self.assertFalse(ok)
        self.assertIsNotNone(err)

    def test_tcp_up_and_down(self):
        ok, ms, _, err = uphawk.check_tcp("127.0.0.1:%d" % self.tcp_port, 2)
        self.assertTrue(ok)
        ok, ms, _, err = uphawk.check_tcp("127.0.0.1:%d" % self.dead_port, 2)
        self.assertFalse(ok)
        self.assertIsNotNone(err)


class TestStats(unittest.TestCase):
    def rec(self, up, ms, ts="2026-11-30T10:00:00Z"):
        return {"ts": ts, "name": "x", "addr": "a", "kind": "http",
                "up": up, "ms": ms, "err": None if up else "boom"}

    def test_percentile(self):
        self.assertEqual(uphawk.percentile([10], 95), 10)
        self.assertEqual(uphawk.percentile([1, 2, 3, 4], 50), 2.5)
        self.assertAlmostEqual(uphawk.percentile([1, 2, 3, 4], 95), 3.85)
        self.assertIsNone(uphawk.percentile([], 50))

    def test_stats_for(self):
        recs = [self.rec(True, 100), self.rec(True, 300), self.rec(False, 0), self.rec(True, 200)]
        st = uphawk.stats_for(recs)
        self.assertEqual(st["checks"], 4)
        self.assertEqual(st["up_checks"], 3)
        self.assertAlmostEqual(st["uptime"], 75.0)
        self.assertAlmostEqual(st["avg_ms"], 200.0)
        self.assertTrue(st["last_up"])
        self.assertIsNone(st["last_err"])
        st2 = uphawk.stats_for([self.rec(False, 0)])
        self.assertFalse(st2["last_up"])
        self.assertEqual(st2["last_err"], "boom")
        self.assertIsNone(uphawk.stats_for([]))

    def test_sparkline_marks_down(self):
        recs = [self.rec(True, 100), self.rec(False, 0), self.rec(True, 200)]
        s = uphawk.sparkline(recs, width=3)
        self.assertEqual(len(s), 3)
        self.assertEqual(s[1], "✕")

    def test_friendly_error_uses_plain_words(self):
        self.assertEqual(uphawk.friendly_error(ConnectionRefusedError(111, "Connection refused")),
                         "connection refused")
        self.assertEqual(uphawk.friendly_error(socket.timeout("timed out")), "timed out")
        self.assertEqual(uphawk.friendly_error(socket.gaierror(-2, "Name or service not known")),
                         "host not found")
        self.assertNotIn("Error", uphawk.friendly_error(ConnectionRefusedError(111, "Connection refused")))

    def test_short_cuts_at_a_word_boundary(self):
        self.assertEqual(uphawk.short("connection refused", 28), "connection refused")
        out = uphawk.short("unreachable: certificate verify failed badly here", 20)
        self.assertTrue(out.endswith("\u2026"))
        self.assertFalse(out.rstrip("\u2026").endswith(" "))

    def test_init_sample_has_no_target_that_fails_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "targets")
            self.assertEqual(uphawk.main(["--targets", path, "init"]), 0)
            with open(path) as fh:
                lines = [ln.strip() for ln in fh if ln.strip()]
            live = [ln for ln in lines if not ln.startswith("#")]
            self.assertEqual(live, ["example = https://example.com"],
                             "init must not create a target that is down on a fresh machine")

    def test_fmt_helpers(self):
        self.assertEqual(uphawk.fmt_ms(950), "950ms")
        self.assertEqual(uphawk.fmt_ms(1500), "1.50s")
        self.assertEqual(uphawk.fmt_ms(None), "-")
        self.assertEqual(uphawk.fmt_pct(100.0), "100%")
        self.assertEqual(uphawk.fmt_pct(99.996), "99.99%")


class TestHistoryAndCli(Servers):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.targets = os.path.join(self.dir, "targets")
        self.history = os.path.join(self.dir, "history.jsonl")
        with open(self.targets, "w") as fh:
            fh.write("web = http://127.0.0.1:%d/ok\n" % self.http_port)
            fh.write("broken = http://127.0.0.1:%d/bad\n" % self.http_port)
            fh.write("db = 127.0.0.1:%d\n" % self.tcp_port)

    def run_cli(self, *argv):
        return uphawk.main(list(argv))

    def test_check_writes_history_and_exit_code(self):
        rc = self.run_cli("--targets", self.targets, "--history", self.history,
                          "--no-color", "--json", "check")
        self.assertEqual(rc, 1)  # one target is down
        recs = uphawk.read_history(self.history)
        self.assertEqual(len(recs), 3)
        self.assertEqual({r["name"] for r in recs}, {"web", "broken", "db"})
        rc = self.run_cli("--targets", self.targets, "--history", self.history,
                          "--no-color", "check")
        self.assertEqual(rc, 1)
        self.assertEqual(len(uphawk.read_history(self.history)), 6)

    def test_report_all_up_exit_zero(self):
        with open(self.targets, "w") as fh:
            fh.write("web = http://127.0.0.1:%d/ok\n" % self.http_port)
            fh.write("db = 127.0.0.1:%d\n" % self.tcp_port)
        self.assertEqual(self.run_cli("--targets", self.targets, "--history",
                                      self.history, "check"), 0)
        self.assertEqual(self.run_cli("--targets", self.targets, "--history",
                                      self.history, "--no-color", "report"), 0)
        self.assertEqual(self.run_cli("--history", self.history, "--json", "report"), 0)

    def test_json_flag_after_the_subcommand(self):
        # Regression: --json used to be global-only, so "uphawk check --json"
        # died with "unrecognized arguments" even though the README shows it.
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self.run_cli("--targets", self.targets, "--history",
                              self.history, "--no-color", "check", "--json")
        self.assertEqual(rc, 1)  # one target is down
        recs = json.loads(buf.getvalue())
        self.assertEqual({r["name"] for r in recs}, {"web", "broken", "db"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self.run_cli("--history", self.history, "report", "--json")
        self.assertEqual(rc, 0)  # JSON report mode always exits 0
        out = json.loads(buf.getvalue())
        self.assertIn("broken", out)

    def test_report_down_exit_one(self):
        self.run_cli("--targets", self.targets, "--history", self.history, "check")
        self.assertEqual(self.run_cli("--targets", self.targets, "--history",
                                      self.history, "--no-color", "report"), 1)

    def test_init_and_missing_targets(self):
        path = os.path.join(self.dir, "new-targets")
        self.assertEqual(self.run_cli("--targets", path, "init"), 0)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.run_cli("--targets", path, "init"), 2)
        self.assertEqual(self.run_cli("--targets", os.path.join(self.dir, "nope"),
                                      "check"), 2)

    def test_colored_report_and_check(self):
        pal = uphawk.Palette(True)
        self.assertEqual(pal.green("x"), "\x1b[32mx\x1b[0m")
        recs = [{"ts": uphawk.iso(uphawk.utcnow()), "name": "a", "addr": "x",
                 "kind": "http", "up": True, "ms": 12.0, "err": None},
                {"ts": uphawk.iso(uphawk.utcnow()), "name": "b", "addr": "y",
                 "kind": "tcp", "up": False, "ms": 0.0, "err": "boom"}]
        text, all_up = uphawk.render_report(["a", "b"], recs, None,
                                             uphawk.utcnow(), pal)
        self.assertIn("\x1b[32m", text)
        self.assertIn("\x1b[31m", text)
        self.assertFalse(all_up)

    def test_report_window_and_ago(self):
        recs = uphawk.read_history(self.history)
        self.assertEqual(recs, [])
        now = uphawk.utcnow()
        self.assertTrue(uphawk.ago(uphawk.iso(now - timedelta(seconds=30)), now).endswith("ago"))
        text, all_up = uphawk.render_report(["ghost"], [], timedelta(hours=24),
                                             now, uphawk.Palette(False))
        self.assertIn("NO DATA", text)
        self.assertFalse(all_up)


class TestFirstRun(unittest.TestCase):
    def test_report_before_any_check_shows_zero_checks(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            t, h = os.path.join(d, "targets"), os.path.join(d, "h.jsonl")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                uphawk.main(["--targets", t, "--history", h, "init"])
                rc = uphawk.main(["--targets", t, "--history", h, "--no-color", "report"])
        text = out.getvalue()
        self.assertNotIn("None", text)
        self.assertIn("0/1 targets up", text)
        self.assertIn("real request", text)
        self.assertEqual(rc, 1)


class TestLegacyConsole(unittest.TestCase):
    def test_check_marks_do_not_crash_on_a_cp1252_console(self):
        import io
        import contextlib
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "targets")
            with open(t, "w") as fh:
                fh.write("closed = 127.0.0.1:1\n")
            with contextlib.redirect_stdout(out):
                rc = uphawk.main(["--targets", t, "--history", os.path.join(d, "h"), "check"])
            out.flush()
        self.assertEqual(rc, 1)
        self.assertIn(b"closed", raw.getvalue())


class AccentColorTest(unittest.TestCase):
    """The highlight color is amber; blue, purple and cyan ANSI codes are never used."""

    def test_accent_is_amber(self):
        self.assertEqual(uphawk.Palette(True).accent("x"), "\x1b[1;33mx\x1b[0m")
        self.assertEqual(uphawk.Palette(False).accent("x"), "x")
        self.assertFalse(hasattr(uphawk.Palette, "cyan"))

    def test_no_blue_family_codes_in_source(self):
        with open(uphawk.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIsNone(re.search(r'_(?:w|wrap)\("(?:34|35|36|94|95|96)"', src))


if __name__ == "__main__":
    unittest.main()
