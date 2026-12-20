"""Командная строка Pulseboard: запуск локального сервера."""
from __future__ import annotations

import argparse
import sys
import webbrowser

from . import __version__
from .server import make_server


def build_parser():
    parser = argparse.ArgumentParser(
        prog="pulseboard",
        description="Pulseboard — локальная канбан-доска с учётом времени и аналитикой.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="адрес для прослушивания (по умолчанию 127.0.0.1 — только локально)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="порт (0 — выбрать свободный, по умолчанию 8765)",
    )
    parser.add_argument(
        "--db",
        default="pulseboard.db",
        metavar="PATH",
        help="файл базы SQLite (по умолчанию pulseboard.db)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="добавить демо-карточки, если доска пуста",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="открыть доску в браузере после запуска",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="печатать журнал HTTP-запросов",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="pulseboard {version}".format(version=__version__),
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not (0 <= args.port <= 65535):
        print("Порт должен быть в диапазоне 0–65535", file=sys.stderr)
        return 2
    try:
        server = make_server(
            args.db, host=args.host, port=args.port, verbose=args.verbose, demo=args.demo
        )
    except Exception as error:
        print("Не удалось запустить Pulseboard: {error}".format(error=error), file=sys.stderr)
        return 1
    host, port = server.server_address[:2]
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = "http://{host}:{port}/".format(host=display_host, port=port)
    print(
        "Pulseboard {version}: {url} (база: {db})".format(
            version=__version__, url=url, db=args.db
        ),
        flush=True,
    )
    if args.demo:
        print("Демо-данные: добавлены, если доска была пуста.", flush=True)
    if args.open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Остановлено.", flush=True)
    finally:
        server.server_close()
        if getattr(server, "database", None) is not None:
            server.database.close()
    return 0
