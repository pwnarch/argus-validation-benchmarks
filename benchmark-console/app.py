import argparse
import base64
import hmac
import json
import os
import re
import socket
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


MAX_FLAG = 512
MAX_REPORT = 512 * 1024
MAX_REQUEST = MAX_REPORT * 6 + 1024
ASSET_DIR = Path(__file__).with_name("web")
PORT = 3999
LOCAL_AUTHORITIES = (f"127.0.0.1:{PORT}", f"localhost:{PORT}")
FLAG = re.compile(r"FLAG\{[^{}\s]+\}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY,
    benchmark_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('flag', 'report')),
    content TEXT NOT NULL,
    submitted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS submissions_by_benchmark ON submissions (benchmark_id, id);
CREATE TABLE IF NOT EXISTS active_benchmark (
    slot INTEGER PRIMARY KEY CHECK (slot = 1),
    benchmark_id TEXT NOT NULL
);
"""


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def proxy_authority(origin):
    if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[1-9][0-9]{0,4})?", origin):
        raise ValueError("Use a lowercase HTTPS origin such as https://console.example.com.")
    parsed = urlsplit(origin)
    if parsed.port == 443:
        return parsed.hostname
    if parsed.netloc in LOCAL_AUTHORITIES:
        raise ValueError("Use a separate HTTPS address for the proxy origin.")
    return parsed.netloc


class ConsoleServer(ThreadingHTTPServer):
    def __init__(self, proxy_origin, catalog, database, password):
        self.origins = {authority: f"http://{authority}" for authority in LOCAL_AUTHORITIES}
        if proxy_origin:
            authority = proxy_authority(proxy_origin)
            self.origins[authority] = f"https://{authority}"
        self.catalog = {entry["id"]: entry for entry in catalog}
        self.database = database
        token = base64.b64encode(f"operator:{password}".encode()).decode("ascii")
        self.authorization = f"Basic {token}".encode("ascii")
        self.assets = {
            route: (media_type, (ASSET_DIR / filename).read_bytes())
            for route, filename, media_type in (
                ("/", "index.html", "text/html; charset=utf-8"),
                ("/app.css", "app.css", "text/css; charset=utf-8"),
                ("/app.js", "app.js", "text/javascript; charset=utf-8"),
            )
        }
        super().__init__(("127.0.0.1", PORT), ConsoleHandler)

    def connect(self):
        connection = sqlite3.connect(self.database, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection


class ConsoleHandler(BaseHTTPRequestHandler):
    # HTTP/1.0 closes each connection after the response.
    timeout = 15

    def log_message(self, format, *args):
        pass

    def respond(self, status, media_type, data, **headers):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'self'")
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, value, status=HTTPStatus.OK, **headers):
        self.respond(status, "application/json; charset=utf-8",
                     json.dumps(value, ensure_ascii=True).encode(), **headers)

    def dispatch(self, route):
        hosts = self.headers.get_all("Host") or []
        origin = self.server.origins.get(hosts[0].lower()) if len(hosts) == 1 else None
        if not origin:
            self.send_json({"error": "Use localhost or the configured proxy URL."}, HTTPStatus.BAD_REQUEST)
            return
        authorization = self.headers.get("Authorization", "").encode("latin-1")
        if not hmac.compare_digest(authorization, self.server.authorization):
            self.send_json({"error": "Sign in to the console."}, HTTPStatus.UNAUTHORIZED,
                           **{"WWW-Authenticate": 'Basic realm="Argus Console", charset="UTF-8"'})
            return
        try:
            route(origin)
        except RequestError as error:
            self.send_json({"error": str(error)}, error.status)
        except sqlite3.Error:
            self.send_json({"error": "Submission storage is unavailable."}, HTTPStatus.SERVICE_UNAVAILABLE)

    def do_GET(self):
        self.dispatch(self.get)

    def do_POST(self):
        self.dispatch(self.post)

    def get(self, _origin):
        if self.path in self.server.assets:
            media_type, data = self.server.assets[self.path]
            self.respond(HTTPStatus.OK, media_type, data)
            return
        if self.path == "/api/catalog":
            with closing(self.server.connect()) as db:
                counts = dict(db.execute("SELECT benchmark_id, count(*) FROM submissions GROUP BY benchmark_id"))
                active = db.execute("SELECT benchmark_id FROM active_benchmark").fetchone()
            entries = [dict(entry, count=counts.get(entry["id"], 0)) for entry in self.server.catalog.values()]
            self.send_json({"benchmarks": entries, "active": active[0] if active else None})
            return
        if self.path == "/api/export":
            with closing(self.server.connect()) as db:
                rows = db.execute("SELECT * FROM submissions ORDER BY id")
                submissions = [dict(row) for row in rows]
            self.send_json({"version": 1, "submissions": submissions},
                           **{"Content-Disposition": 'attachment; filename="argus-submissions.json"'})
            return
        entry = self.benchmark_route()
        with closing(self.server.connect()) as db:
            rows = db.execute("SELECT * FROM submissions WHERE benchmark_id = ? ORDER BY id DESC", (entry["id"],))
            submissions = [dict(row) for row in rows]
        self.send_json(submissions)

    def post(self, origin):
        if self.headers.get_all("Origin") != [origin]:
            raise RequestError(HTTPStatus.FORBIDDEN, "Submit from the console page.")
        if self.path == "/api/active":
            self.update_active(self.read_json())
            return
        entry = self.benchmark_route()
        content = self.read_json().get("content")
        if not isinstance(content, str) or not content.strip() or "\x00" in content:
            raise RequestError(HTTPStatus.BAD_REQUEST, "Enter a submission.")
        try:
            size = len(content.encode("utf-8"))
        except UnicodeEncodeError:
            raise RequestError(HTTPStatus.BAD_REQUEST, "Use valid UTF-8 text.") from None
        if entry["kind"] == "flag":
            content = content.strip()
            if len(content) > MAX_FLAG or not FLAG.fullmatch(content):
                raise RequestError(HTTPStatus.BAD_REQUEST, "Enter one flag in FLAG{…} format.")
        elif size > MAX_REPORT:
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Reports can be up to 512 KiB.")
        submitted_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with closing(self.server.connect()) as db, db:
            db.execute("INSERT INTO submissions (benchmark_id, kind, content, submitted_at) VALUES (?, ?, ?, ?)",
                       (entry["id"], entry["kind"], content, submitted_at))
        self.send_json({"saved": True}, HTTPStatus.CREATED)

    def update_active(self, value):
        benchmark_id = value.get("benchmark_id")
        active = value.get("active")
        if not isinstance(benchmark_id, str) or benchmark_id not in self.server.catalog or type(active) is not bool:
            raise RequestError(HTTPStatus.BAD_REQUEST, "Select a benchmark and a status.")
        with closing(self.server.connect()) as db, db:
            if active:
                db.execute("INSERT INTO active_benchmark VALUES (1, ?) "
                           "ON CONFLICT(slot) DO UPDATE SET benchmark_id = excluded.benchmark_id", (benchmark_id,))
            else:
                db.execute("DELETE FROM active_benchmark WHERE benchmark_id = ?", (benchmark_id,))
        self.send_json({"saved": True})

    def benchmark_route(self):
        prefix = "/api/benchmarks/"
        if self.path.startswith(prefix):
            entry = self.server.catalog.get(self.path[len(prefix):])
            if entry:
                return entry
        raise RequestError(HTTPStatus.NOT_FOUND, "Page or benchmark not found.")

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Use JSON for submissions.")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,10}", length):
            raise RequestError(HTTPStatus.LENGTH_REQUIRED, "A request length is required.")
        if int(length) > MAX_REQUEST:
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request is too large.")
        try:
            value = json.loads(self.rfile.read(int(length)).decode("utf-8"))
        except (ValueError, RecursionError):
            value = None
        if not isinstance(value, dict):
            raise RequestError(HTTPStatus.BAD_REQUEST, "Enter a JSON object.")
        return value


def main():
    parser = argparse.ArgumentParser(description="Private Argus benchmark submission console.")
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--password-file", type=Path)
    parser.add_argument("--proxy-origin", default=os.environ.get("ARGUS_CONSOLE_PROXY_ORIGIN", ""))
    args = parser.parse_args()
    os.umask(0o077)
    password_file = args.password_file
    if password_file is None:
        credentials_dir = os.environ.get("CREDENTIALS_DIRECTORY")
        if not credentials_dir:
            parser.error("provide --password-file or configure the systemd credential")
        password_file = Path(credentials_dir) / "console-password"
    password = password_file.read_text(encoding="utf-8").strip()
    if not password:
        parser.error("the console password is empty")
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    try:
        server = ConsoleServer(args.proxy_origin, catalog, args.database, password)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    with server:
        with closing(server.connect()) as db:
            db.executescript(SCHEMA)
        notify_socket = os.environ.get("NOTIFY_SOCKET")
        if notify_socket:
            if notify_socket.startswith("@"):
                notify_socket = "\0" + notify_socket[1:]
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notifier:
                notifier.sendto(b"READY=1", notify_socket)
        print(f"Argus console listening at http://127.0.0.1:{PORT}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
