"""Stands in for Google's servers in the widget test: made-up tasks around today."""
import datetime as dt, json
from http.server import BaseHTTPRequestHandler, HTTPServer


def at(days, hour=0, minute=0):
    d = dt.datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0) + dt.timedelta(days=days)
    return int(d.timestamp() * 1000)


ITEMS = [(-1, 9, True, "rem", "Image plate", "VEGF dose | Plate 1"), (0, 1, False, "media", "Media ×2", "HUVEC, HeLa"),
         (0, 11, True, "treat", "Add VEGF", "VEGF dose"), (0, 15, True, "pass", "Passage", "HeLa · P11 → Scratch assay"),
         (1, 10, True, "seed", "Seed plate", "Scratch assay"), (1, 11, True, "harv", "Harvest", "VEGF dose | Plate 1")]


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        good = body == "grant_type=refresh_token&refresh_token=test-key-123"
        self.send(200 if good else 400, {"id_token": "idt", "user_id": "u1", "expires_in": "3600"} if good else {})

    def do_GET(self):
        if self.path != "/doc/u1" or self.headers.get("Authorization") != "Bearer idt":
            return self.send(403, {})
        data = {"v": 1, "day": at(0), "end": at(15), "done": 1,
                "items": [dict(d=at(d, h), time=t, k=k, t=w, o=o) for d, h, t, k, w, o in ITEMS]}
        self.send(200, {"fields": {"j": {"stringValue": json.dumps(data)}}})


HTTPServer(("0.0.0.0", 8791), Handler).serve_forever()
