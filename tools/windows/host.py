"""The Linux end of the test PC's agent: hands it commands and files, on this computer's loopback only."""
import http.server, json, os, queue, threading, urllib.parse
Q, R, N = queue.Queue(), {}, [0]
FILES = os.path.expanduser("~/orbit-win/vm/files"); os.makedirs(FILES, exist_ok=True)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def body(self): return self.rfile.read(int(self.headers.get("Content-Length", 0)))
    def ok(self, b=b""): self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def path_(self): return os.path.join(FILES, os.path.basename(urllib.parse.unquote(self.path)))
    def do_GET(self):
        if self.path == "/next":
            try: return self.ok(json.dumps(Q.get_nowait()).encode())
            except queue.Empty: return self.ok(b"{}")
        p = self.path_()
        if not os.path.isfile(p): self.send_error(404); return
        self.send_response(200); self.send_header("Content-Length", str(os.path.getsize(p))); self.end_headers()
        with open(p, "rb") as f:
            while b := f.read(1 << 20): self.wfile.write(b)
    def do_POST(self):
        b = self.body()
        if self.path == "/run":
            m = json.loads(b); N[0] += 1; i = N[0]; R[i] = [threading.Event(), b""]; Q.put({"id": i, **m})
            R[i][0].wait(m["wait"] + 20); return self.ok(R.pop(i)[1] or b"(no answer)")
        if self.path.startswith("/done/"):
            r = R.get(int(self.path[6:]))
            if r: r[1] = b; r[0].set()
            return self.ok()
        with open(self.path_(), "wb") as f: f.write(b)
        self.ok()
    do_PUT = do_POST
http.server.ThreadingHTTPServer(("127.0.0.1", 8766), H).serve_forever()
