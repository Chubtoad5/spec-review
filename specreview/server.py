"""HTTP server: renders registered .md docs and stores review edits.

GET  /                    index of registered docs (?project=<name> shows one project)
GET  /view/<rel>          review page for a registered doc (rel = path under $HOME)
GET  /api/doc/<rel>       {sha, round} — the page polls this to notice edits
GET  /api/review/<rel>    review state JSON
POST /api/review/<rel>    one edit op (application/json only — blocks cross-site form posts)
GET  /static/<file>       app.css / app.js
"""

import html
import ipaddress
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, changes, render, store

STATIC = Path(__file__).resolve().parent.parent / "static"
STATIC_FILES = {"app.css": "text/css; charset=utf-8", "app.js": "text/javascript; charset=utf-8"}
MAX_BODY = 256 * 1024
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
)
QUIET_PREFIXES = ("/api/doc/", "/static/", "/favicon")


def host_allowed(host):
    """True if a Host header names this server: localhost, an IP address, or base_url's host.

    Blocks DNS rebinding, where a hostile site points its own domain name at this machine so the
    browser treats the two as one site. That needs a domain name, so a bare IP address is safe.
    """
    try:
        name = urlsplit("//" + (host or "")).hostname or ""
    except ValueError:
        return False
    if name in ("localhost", urlsplit(store.base_url()).hostname):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = f"spec-review/{__version__}"

    def log_message(self, fmt, *args):
        if not self.path.startswith(QUIET_PREFIXES):
            super().log_message(fmt, *args)

    def _send(self, code, body, ctype):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _html(self, code, text):
        self._send(code, text, "text/html; charset=utf-8")

    def _doc_rel(self, path, prefix):
        """Map a URL path to a registered doc, or None. Only registered docs are reachable."""
        rel = unquote(path[len(prefix) :]).strip("/")
        if not rel or rel not in store.registry():
            return None
        if not store.abs_for(rel).is_file():
            return None
        return rel

    def _bad_host(self):
        """Refuse a request addressed to a host name that isn't ours. True if it was refused."""
        if host_allowed(self.headers.get("Host")):
            return False
        self._send(421, "unknown host name: set base_url in config.json to the address you use\n", "text/plain")
        return True

    def do_GET(self):
        if self._bad_host():
            return None
        path = urlsplit(self.path).path
        try:
            if path in ("/", "/index.html"):
                only = parse_qs(urlsplit(self.path).query).get("project", [None])[0]
                return self._html(200, self._index(only))
            if path == "/healthz":
                return self._send(200, "ok\n", "text/plain")
            if path.startswith("/static/"):
                name = path[len("/static/") :]
                if name not in STATIC_FILES:
                    return self._send(404, "not found\n", "text/plain")
                return self._send(200, (STATIC / name).read_bytes(), STATIC_FILES[name])
            if path.startswith("/view/"):
                rel = self._doc_rel(path, "/view/")
                if rel is None:
                    want = html.escape(unquote(path[len("/view/") :]))
                    return self._html(
                        404,
                        render.message_page(
                            "Not registered",
                            f"<code>~/{want}</code> isn't registered for review. Ask {html.escape(render.agent())} to run "
                            f"<code>spec-review link ~/{want}</code>.",
                        ),
                    )
                review = store.load_review(rel)
                doc = render.render_doc(rel, changes.last_seen(review.get("history") or []))
                return self._html(200, render.page(rel, doc, review, store.file_sha(rel)))
            if path.startswith("/api/doc/"):
                rel = self._doc_rel(path, "/api/doc/")
                if rel is None:
                    return self._json(404, {"error": "not registered"})
                r = store.load_review(rel)
                return self._json(200, {"sha": store.file_sha(rel), "round": r["round"]})
            if path.startswith("/api/review/"):
                rel = self._doc_rel(path, "/api/review/")
                if rel is None:
                    return self._json(404, {"error": "not registered"})
                return self._json(200, store.load_review(rel))
            return self._send(404, "not found\n", "text/plain")
        except BrokenPipeError:
            pass
        except Exception as exc:  # keep the server up; the page shows the message
            self.log_error("GET %s failed: %r", path, exc)
            return self._send(500, f"internal error: {exc}\n", "text/plain")

    def do_POST(self):
        if self._bad_host():
            return None
        origin = self.headers.get("Origin")
        if origin is not None and urlsplit(origin).netloc.lower() != self.headers["Host"].lower():
            return self._json(403, {"error": "cross-site request refused"})
        path = urlsplit(self.path).path
        if not path.startswith("/api/review/"):
            return self._send(404, "not found\n", "text/plain")
        rel = self._doc_rel(path, "/api/review/")
        if rel is None:
            return self._json(404, {"error": "not registered"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(415, {"error": "application/json required"})
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            return self._json(413, {"error": "bad length"})
        try:
            op = json.loads(self.rfile.read(length))
            submitting = isinstance(op, dict) and op.get("op") == "submit"
            seen = changes.snapshot(render.parse_doc(rel)[1]) if submitting else None
            review, item = store.apply_op(rel, op, (op or {}).get("md_sha", ""), seen)
        except (ValueError, store.StoreError) as exc:
            return self._json(400, {"error": str(exc)})
        return self._json(200, {"ok": True, "review": review, "item": item, "state": store.review_state(review)})

    def _index(self, only=None):
        groups = {}
        for rel, meta in sorted(store.registry().items()):
            project = store.project_of(rel)
            r = store.load_review(rel)
            info = render.doc_info(rel)
            title = info["title"] or meta.get("title") or Path(rel).name
            if info["missing"]:
                title += " (file missing)"
            ts, what = store.last_activity(r)
            groups.setdefault(project, []).append(
                {
                    "rel": rel,
                    "title": title,
                    "status": info["status"],
                    "state": store.review_state(r),
                    "trail": store.round_trail(r),
                    "changed": store.changed_since_close(r, rel),
                    "feedback": store.feedback_counts(r),
                    "open_round": r["round"],
                    "when": (ts or meta.get("added"), what or "registered"),
                }
            )
        names = [name for name, _ in groups]
        rows = [(root if names.count(name) > 1 else name, docs) for (name, root), docs in groups.items()]
        return render.index_page(sorted(rows, key=lambda r: r[0].lower()), only)


def serve(bind="127.0.0.1", port=store.DEFAULT_PORT):
    store.DATA.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((bind, port), Handler)
    srv.daemon_threads = True
    print(f"spec-review on http://{bind}:{port} · data {store.DATA} · {time.ctime()}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
