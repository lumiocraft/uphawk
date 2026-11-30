"""Regenerate docs/ demo captures: spins up local targets, runs real checks."""
import os, socket, subprocess, sys, tempfile, threading, time, random
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(random.uniform(0.004, 0.05))
        if self.path.startswith("/health") or self.path == "/":
            self.send_response(200)
        else:
            self.send_response(500)
        self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass

def tcp_listener():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(16)
    port = s.getsockname()[1]
    def loop():
        while True:
            try:
                c, _ = s.accept(); time.sleep(random.uniform(0.001, 0.01)); c.close()
            except OSError: return
    threading.Thread(target=loop, daemon=True).start()
    return port

def main():
    h1 = HTTPServer(("127.0.0.1", 0), H); p1 = h1.server_address[1]
    h2 = HTTPServer(("127.0.0.1", 0), H); p2 = h2.server_address[1]
    for h in (h1, h2):
        threading.Thread(target=h.serve_forever, daemon=True).start()
    tp = tcp_listener()
    dead = socket.socket(); dead.bind(("127.0.0.1", 0)); dp = dead.getsockname()[1]; dead.close()
    d = tempfile.mkdtemp()
    targets = os.path.join(d, "targets")
    with open(targets, "w") as fh:
        fh.write("shop-web = http://127.0.0.1:%d/\n" % p1)
        fh.write("shop-api = http://127.0.0.1:%d/health\n" % p2)
        fh.write("postgres = 127.0.0.1:%d\n" % tp)
        fh.write("redis-eu = 127.0.0.1:%d\n" % dp)
    hist = os.path.join(d, "history.jsonl")
    env = dict(os.environ, UPWATCH_FORCE_COLOR="1")
    base = [sys.executable, os.path.join(ROOT, "upwatch.py"), "--targets", targets, "--history", hist]
    for i in range(4):
        subprocess.run(base + ["check"], env=env, capture_output=True)
        time.sleep(1.1)
    out = subprocess.run(base + ["check"], env=env, capture_output=True, text=True)
    open(os.path.join(ROOT, "docs", "demo-check.txt"), "w").write(out.stdout)
    out = subprocess.run(base + ["report"], env=env, capture_output=True, text=True)
    open(os.path.join(ROOT, "docs", "report.txt"), "w").write(out.stdout)
    print("captures written")

if __name__ == "__main__":
    main()
