"""HTTP-сервер Pulseboard: REST API v1 и раздача статики."""
from __future__ import annotations

import json
import mimetypes
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from .db import Database
from .errors import (
    MethodNotAllowedError,
    NotFoundError,
    PulseError,
    ValidationError,
)
from .store import Store

WEB_ROOT = Path(__file__).resolve().parent / "web"
MAX_BODY_BYTES = 1_000_000
DRAIN_LIMIT = 2_000_000

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}

# (метод, шаблон пути, имя обработчика в Application)
ROUTES = [
    ("GET", r"/api/v1/health", "health"),
    ("GET", r"/api/v1/board", "board_get"),
    ("PATCH", r"/api/v1/board", "board_patch"),
    ("POST", r"/api/v1/columns", "column_create"),
    ("PATCH", r"/api/v1/columns/(?P<column_id>\d+)", "column_patch"),
    ("DELETE", r"/api/v1/columns/(?P<column_id>\d+)", "column_delete"),
    ("POST", r"/api/v1/columns/(?P<column_id>\d+)/cards", "card_create"),
    ("PATCH", r"/api/v1/cards/(?P<card_id>\d+)", "card_patch"),
    ("DELETE", r"/api/v1/cards/(?P<card_id>\d+)", "card_delete"),
    ("POST", r"/api/v1/cards/(?P<card_id>\d+)/move", "card_move"),
    ("POST", r"/api/v1/cards/(?P<card_id>\d+)/timer/start", "timer_start"),
    ("POST", r"/api/v1/cards/(?P<card_id>\d+)/timer/stop", "timer_stop"),
    ("GET", r"/api/v1/timer", "timer_get"),
    ("GET", r"/api/v1/stats", "stats"),
    ("GET", r"/api/v1/activity", "activity"),
    ("GET", r"/api/v1/export", "export"),
    ("POST", r"/api/v1/import", "import"),
]


def _ensure_object(payload):
    if not isinstance(payload, dict):
        raise ValidationError("Ожидался JSON-объект")
    return payload


def _query_int(query, name, default):
    values = query.get(name)
    if not values or values[0] == "":
        return default
    raw = values[0]
    try:
        return int(raw)
    except ValueError:
        raise ValidationError(
            "Параметр {name} должен быть целым числом".format(name=name), field=name
        )


def _query_bool(query, name):
    values = query.get(name)
    if not values or values[0] == "":
        return False
    raw = values[0].strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValidationError(
        "Параметр {name} должен быть логическим (1/0)".format(name=name), field=name
    )


class Application:
    """Маршрутизация запросов и преобразование ошибок в JSON."""

    def __init__(self, store):
        self.store = store
        self._routes = []
        for method, pattern, handler_name in ROUTES:
            self._routes.append(
                (
                    method,
                    re.compile("^" + pattern + "$"),
                    getattr(self, "_handle_" + handler_name),
                )
            )

    def handle(self, handler, method, raw_path):
        try:
            parsed = urlsplit(raw_path)
            path = parsed.path or "/"
            query = parse_qs(parsed.query, keep_blank_values=True)
            if path == "/api" or path.startswith("/api/"):
                self._dispatch_api(handler, method, path, query)
            else:
                self._dispatch_static(handler, method, path)
        except PulseError as error:
            extra = {}
            if isinstance(error, MethodNotAllowedError):
                extra["Allow"] = ", ".join(error.allowed)
            try:
                handler.drain_body()
                handler.send_json(error.status, error.to_dict(), extra_headers=extra)
            except (BrokenPipeError, ConnectionResetError):
                pass
        except Exception:
            traceback.print_exc(file=sys.stderr)
            try:
                handler.send_json(
                    500,
                    {
                        "error": {
                            "code": "internal_error",
                            "message": "Внутренняя ошибка сервера",
                        }
                    },
                )
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _match_route(self, method, path):
        allowed = set()
        for route_method, regex, func in self._routes:
            match = regex.match(path)
            if match is None:
                continue
            if route_method == method:
                return func, match.groupdict()
            allowed.add(route_method)
        if allowed:
            raise MethodNotAllowedError(method, allowed)
        raise NotFoundError("Адрес не найден")

    def _dispatch_api(self, handler, method, path, query):
        func, params = self._match_route(method, path)
        for key, value in list(params.items()):
            params[key] = int(value)
        status, payload = func(handler, query, **params)
        if status == 204 or payload is None:
            handler.send_no_content()
        else:
            handler.send_json(status, payload)

    def _dispatch_static(self, handler, method, path):
        if method != "GET":
            raise MethodNotAllowedError(method, ["GET"])
        relative = unquote(path).lstrip("/")
        if "\x00" in relative:
            raise NotFoundError("Файл не найден")
        root = WEB_ROOT.resolve()
        try:
            candidate = (root / relative).resolve() if relative else root
        except (OSError, ValueError):
            raise NotFoundError("Файл не найден")
        if candidate != root and root not in candidate.parents:
            raise NotFoundError("Файл не найден")
        if candidate == root or candidate.is_dir():
            candidate = root / "index.html"
        elif not candidate.exists():
            if Path(relative).suffix:
                raise NotFoundError("Файл не найден")
            candidate = root / "index.html"
        if not candidate.is_file():
            raise NotFoundError("Файл не найден")
        body = candidate.read_bytes()
        content_type = (
            CONTENT_TYPES.get(candidate.suffix.lower())
            or mimetypes.guess_type(candidate.name)[0]
            or "application/octet-stream"
        )
        cache_header = "no-store" if candidate.name == "index.html" else "no-cache"
        handler.send_bytes(200, body, content_type, {"Cache-Control": cache_header})

    # ------------------------------------------------------------- обработчики

    def _handle_health(self, handler, query):
        return 200, {"status": "ok", "version": __version__}

    def _handle_board_get(self, handler, query):
        return 200, self.store.get_board()

    def _handle_board_patch(self, handler, query):
        payload = _ensure_object(handler.read_json())
        if "title" not in payload:
            raise ValidationError("Поле title обязательно", field="title")
        return 200, self.store.update_board(payload.get("title"))

    def _handle_column_create(self, handler, query):
        payload = _ensure_object(handler.read_json())
        if "title" not in payload:
            raise ValidationError("Поле title обязательно", field="title")
        return 201, self.store.create_column(payload.get("title"))

    def _handle_column_patch(self, handler, query, column_id):
        payload = _ensure_object(handler.read_json())
        if "title" not in payload:
            raise ValidationError("Поле title обязательно", field="title")
        return 200, self.store.update_column(column_id, payload.get("title"))

    def _handle_column_delete(self, handler, query, column_id):
        self.store.delete_column(column_id)
        return 204, None

    def _handle_card_create(self, handler, query, column_id):
        payload = _ensure_object(handler.read_json())
        return 201, self.store.create_card(column_id, payload)

    def _handle_card_patch(self, handler, query, card_id):
        payload = _ensure_object(handler.read_json())
        return 200, self.store.update_card(card_id, payload)

    def _handle_card_delete(self, handler, query, card_id):
        self.store.delete_card(card_id)
        return 204, None

    def _handle_card_move(self, handler, query, card_id):
        payload = _ensure_object(handler.read_json())
        return 200, self.store.move_card(card_id, payload)

    def _handle_timer_start(self, handler, query, card_id):
        return 200, self.store.start_timer(card_id)

    def _handle_timer_stop(self, handler, query, card_id):
        return 200, self.store.stop_timer(card_id)

    def _handle_timer_get(self, handler, query):
        return 200, self.store.get_active_timer()

    def _handle_stats(self, handler, query):
        days = _query_int(query, "days", 7)
        return 200, self.store.stats(days)

    def _handle_activity(self, handler, query):
        limit = _query_int(query, "limit", 50)
        return 200, self.store.activity(limit)

    def _handle_export(self, handler, query):
        return 200, self.store.export_doc()

    def _handle_import(self, handler, query):
        payload = _ensure_object(handler.read_json())
        dry_run = _query_bool(query, "dry_run")
        return 200, self.store.import_doc(payload, dry_run=dry_run)


class PulseHandler(BaseHTTPRequestHandler):
    server_version = "Pulseboard/" + __version__
    protocol_version = "HTTP/1.0"

    def log_message(self, format, *args):
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._head_only = True
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_OPTIONS(self):
        self._dispatch("OPTIONS")

    def _dispatch(self, method):
        if not hasattr(self, "_head_only"):
            self._head_only = False
        self._body_consumed = False
        try:
            self.server.app.handle(self, method, self.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            try:
                self.drain_body()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def drain_body(self):
        """Дочитывает тело запроса, чтобы не обрывать соединение до ответа об ошибке."""
        if getattr(self, "_body_consumed", True):
            return
        self._body_consumed = True
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return
        try:
            remaining = int(length_header)
        except ValueError:
            return
        if 0 < remaining <= DRAIN_LIMIT:
            try:
                self.rfile.read(remaining)
            except (OSError, ValueError):
                pass

    def _send(self, status, body=b"", content_type="application/json; charset=utf-8", extra_headers=None):
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body and status != 204 and not getattr(self, "_head_only", False):
            self.wfile.write(body)

    def send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send(status, body, "application/json; charset=utf-8", headers)

    def send_bytes(self, status, body, content_type, extra_headers=None):
        self._send(status, body, content_type, extra_headers)

    def send_no_content(self):
        self._send(204)

    def read_json(self):
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            raw = b""
        else:
            try:
                length = int(length_header)
            except ValueError:
                raise PulseError("Некорректный заголовок Content-Length", status=400)
            if length < 0:
                raise PulseError("Некорректный заголовок Content-Length", status=400)
            if length > MAX_BODY_BYTES:
                raise PulseError(
                    "Тело запроса больше {limit} байт".format(limit=MAX_BODY_BYTES),
                    code="payload_too_large",
                    status=413,
                )
            raw = self.rfile.read(length) if length else b""
            self._body_consumed = True
        if not raw.strip():
            raise PulseError("Ожидался JSON в теле запроса", code="invalid_json", status=400)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise PulseError("Некорректный JSON в теле запроса", code="invalid_json", status=400)


class PulseServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app, verbose=False, store=None, database=None):
        super().__init__(address, PulseHandler)
        self.app = app
        self.verbose = verbose
        self.store = store
        self.database = database


def make_server(db_path="pulseboard.db", host="127.0.0.1", port=8765, store=None, verbose=False, demo=False):
    database = None
    if store is None:
        database = Database(db_path)
        store = Store(database)
    if demo:
        store.seed_demo()
    app = Application(store)
    server = PulseServer((host, int(port)), app, verbose=verbose, store=store, database=database)
    return server
