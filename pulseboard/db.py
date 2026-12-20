"""Подключение к SQLite и идемпотентная инициализация схемы."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS boards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS columns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    position REAL NOT NULL DEFAULT 1000,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    column_id INTEGER NOT NULL REFERENCES columns(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low', 'medium', 'high')),
    tags TEXT NOT NULL DEFAULT '[]',
    due_date TEXT,
    position REAL NOT NULL DEFAULT 1000,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS time_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    card_id INTEGER,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_columns_board ON columns(board_id, position);
CREATE INDEX IF NOT EXISTS idx_cards_column ON cards(column_id, position);
CREATE INDEX IF NOT EXISTS idx_entries_card ON time_entries(card_id);
CREATE INDEX IF NOT EXISTS idx_entries_open ON time_entries(ended_at) WHERE ended_at IS NULL;
"""

DEFAULT_COLUMNS = ("Надо сделать", "В работе", "Готово")


class Database:
    """Одно соединение SQLite под общим RLock.

    Приложение локальное и однопользовательское, поэтому единая блокировка
    проще и надёжнее, чем пул соединений: она исключает гонки при одновременных
    запросах `ThreadingHTTPServer` и ошибки `database is locked`.
    """

    def __init__(self, path):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._init_schema()

    @property
    def connection(self):
        return self._conn

    @contextmanager
    def transaction(self):
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    @contextmanager
    def read(self):
        with self._lock:
            yield self._conn

    def close(self):
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def _init_schema(self):
        with self.transaction() as conn:
            conn.executescript(SCHEMA)
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            else:
                current = int(row["value"])
                if current > SCHEMA_VERSION:
                    raise RuntimeError(
                        "База создана более новой версией Pulseboard "
                        "(schema_version={current}, поддерживается {supported})".format(
                            current=current, supported=SCHEMA_VERSION
                        )
                    )
            self._ensure_board(conn)

    def _ensure_board(self, conn):
        row = conn.execute("SELECT id FROM boards ORDER BY id LIMIT 1").fetchone()
        if row is not None:
            return row["id"]
        from .clock import now_iso

        created_at = now_iso()
        cursor = conn.execute(
            "INSERT INTO boards(title, created_at) VALUES (?, ?)",
            ("Моя доска", created_at),
        )
        board_id = cursor.lastrowid
        for index, title in enumerate(DEFAULT_COLUMNS):
            conn.execute(
                "INSERT INTO columns(board_id, title, position, created_at) VALUES (?, ?, ?, ?)",
                (board_id, title, float((index + 1) * 1000), created_at),
            )
        return board_id
