"""Бизнес-логика Pulseboard поверх SQLite."""
from __future__ import annotations

import datetime as dt
import json
import math
import time

from .clock import iso_from_ts, is_valid_iso, parse_iso
from .errors import NotFoundError, ValidationError

PRIORITIES = ("low", "medium", "high")
DEFAULT_COLUMNS = ("Надо сделать", "В работе", "Готово")
MAX_TITLE = 200
MAX_DESCRIPTION = 5000
MAX_TAGS = 10
MAX_TAG_LENGTH = 30
POSITION_STEP = 1000.0
MIN_POSITION_GAP = 1e-6
EXPORT_FORMAT = "pulseboard-export"
EXPORT_VERSION = 1

UNSET = object()


def _today_utc(ts):
    return dt.datetime.fromtimestamp(float(ts), dt.timezone.utc).date()


def _clean_title(value, field="title"):
    if not isinstance(value, str):
        raise ValidationError("Поле {field} должно быть строкой".format(field=field), field=field)
    title = value.strip()
    if not title:
        raise ValidationError(
            "Поле {field} не может быть пустым".format(field=field), field=field
        )
    if len(title) > MAX_TITLE:
        raise ValidationError(
            "Поле {field} длиннее {limit} символов".format(field=field, limit=MAX_TITLE),
            field=field,
        )
    return title


def _clean_description(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("Поле description должно быть строкой", field="description")
    if len(value) > MAX_DESCRIPTION:
        raise ValidationError(
            "Поле description длиннее {limit} символов".format(limit=MAX_DESCRIPTION),
            field="description",
        )
    return value


def _clean_priority(value):
    if value not in PRIORITIES:
        raise ValidationError(
            "Поле priority должно быть одним из: low, medium, high", field="priority"
        )
    return value


def _clean_tags(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValidationError("Поле tags должно быть массивом строк", field="tags")
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, str):
            raise ValidationError("Каждый тег должен быть строкой", field="tags")
        tag = item.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise ValidationError(
                "Тег длиннее {limit} символов".format(limit=MAX_TAG_LENGTH), field="tags"
            )
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
    if len(result) > MAX_TAGS:
        raise ValidationError(
            "Нельзя указать больше {limit} тегов".format(limit=MAX_TAGS), field="tags"
        )
    return result


def _clean_due_date(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValidationError("Поле due_date должно быть датой YYYY-MM-DD", field="due_date")
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError:
        raise ValidationError("Поле due_date должно быть датой YYYY-MM-DD", field="due_date")
    if parsed.isoformat() != value:
        raise ValidationError("Поле due_date должно быть датой YYYY-MM-DD", field="due_date")
    return value


def _clean_int(value, field, minimum=1, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError("Поле {field} должно быть целым числом".format(field=field), field=field)
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            message = "Поле {field} должно быть не меньше {minimum}".format(
                field=field, minimum=minimum
            )
        else:
            message = "Поле {field} должно быть в диапазоне {minimum}–{maximum}".format(
                field=field, minimum=minimum, maximum=maximum
            )
        raise ValidationError(message, field=field)
    return value


def _clean_position(value, field="position"):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError("Поле {field} должно быть числом".format(field=field), field=field)
    number = float(value)
    if not math.isfinite(number):
        raise ValidationError("Поле {field} должно быть конечным числом".format(field=field), field=field)
    return number


def _ensure_object(payload):
    if not isinstance(payload, dict):
        raise ValidationError("Ожидался JSON-объект")
    return payload


class Store:
    """Операции над доской. Все записи выполняются под блокировкой базы."""

    def __init__(self, db, clock=time.time):
        self.db = db
        self.clock = clock

    # ------------------------------------------------------------------ время

    def _now_ts(self):
        return float(self.clock())

    def _now(self):
        return iso_from_ts(self._now_ts())

    # ------------------------------------------------------------- вспомогательное

    def _board_row(self, conn):
        row = conn.execute("SELECT * FROM boards ORDER BY id LIMIT 1").fetchone()
        if row is None:
            raise NotFoundError("Доска не найдена")
        return row

    def _column_row(self, conn, column_id):
        row = conn.execute("SELECT * FROM columns WHERE id = ?", (column_id,)).fetchone()
        if row is None:
            raise NotFoundError("Колонка не найдена")
        return row

    def _card_row(self, conn, card_id):
        row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if row is None:
            raise NotFoundError("Карточка не найдена")
        return row

    def _log(self, conn, action, card_id, details):
        conn.execute(
            "INSERT INTO activity(created_at, card_id, action, details) VALUES (?, ?, ?, ?)",
            (self._now(), card_id, action, details[:200]),
        )

    def _serialize_column(self, row):
        return {"id": row["id"], "title": row["title"], "position": float(row["position"])}

    def _serialize_card(self, row, entries, today_iso, now_ts):
        tracked = 0.0
        running_start = None
        for started_at, ended_at in entries:
            start = parse_iso(started_at)
            if ended_at is None:
                running_start = start
                end = now_ts
            else:
                end = parse_iso(ended_at)
            tracked += max(0.0, end - start)
        try:
            tags = json.loads(row["tags"] or "[]")
        except (TypeError, ValueError):
            tags = []
        if not isinstance(tags, list):
            tags = []
        due = row["due_date"]
        return {
            "id": row["id"],
            "column_id": row["column_id"],
            "title": row["title"],
            "description": row["description"],
            "priority": row["priority"],
            "tags": [str(tag) for tag in tags],
            "due_date": due,
            "position": float(row["position"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "tracked_seconds": int(tracked),
            "timer_running": running_start is not None,
            "timer_started_at": iso_from_ts(running_start) if running_start is not None else None,
            "overdue": bool(due is not None and due < today_iso),
        }

    def _card_dict(self, conn, card_id, now_ts=None):
        row = self._card_row(conn, card_id)
        now_ts = self._now_ts() if now_ts is None else float(now_ts)
        entries = conn.execute(
            "SELECT started_at, ended_at FROM time_entries WHERE card_id = ? ORDER BY id",
            (card_id,),
        ).fetchall()
        return self._serialize_card(
            row,
            [(entry["started_at"], entry["ended_at"]) for entry in entries],
            _today_utc(now_ts).isoformat(),
            now_ts,
        )

    def _build_board(self, conn, now_ts):
        board = self._board_row(conn)
        today_iso = _today_utc(now_ts).isoformat()
        columns = conn.execute(
            "SELECT * FROM columns WHERE board_id = ? ORDER BY position, id", (board["id"],)
        ).fetchall()
        cards = conn.execute(
            "SELECT * FROM cards WHERE board_id = ? ORDER BY position, id", (board["id"],)
        ).fetchall()
        entries_by_card = {}
        for entry in conn.execute(
            "SELECT card_id, started_at, ended_at FROM time_entries ORDER BY id"
        ):
            entries_by_card.setdefault(entry["card_id"], []).append(
                (entry["started_at"], entry["ended_at"])
            )
        columns_out = []
        by_id = {}
        for column in columns:
            item = {
                "id": column["id"],
                "title": column["title"],
                "position": float(column["position"]),
                "cards": [],
            }
            columns_out.append(item)
            by_id[column["id"]] = item
        for card in cards:
            target = by_id.get(card["column_id"])
            if target is None:
                continue
            target["cards"].append(
                self._serialize_card(
                    card, entries_by_card.get(card["id"], []), today_iso, now_ts
                )
            )
        return {
            "id": board["id"],
            "title": board["title"],
            "created_at": board["created_at"],
            "columns": columns_out,
        }

    # -------------------------------------------------------------------- доска

    def get_board(self):
        with self.db.read() as conn:
            return self._build_board(conn, self._now_ts())

    def update_board(self, title):
        clean = _clean_title(title)
        with self.db.transaction() as conn:
            board = self._board_row(conn)
            conn.execute("UPDATE boards SET title = ? WHERE id = ?", (clean, board["id"]))
            self._log(conn, "board_updated", None, "Доска переименована: «{title}»".format(title=clean))
            return self._build_board(conn, self._now_ts())

    # ------------------------------------------------------------------ колонки

    def create_column(self, title):
        clean = _clean_title(title)
        now = self._now()
        with self.db.transaction() as conn:
            board = self._board_row(conn)
            max_pos = conn.execute(
                "SELECT COALESCE(MAX(position), 0) FROM columns WHERE board_id = ?",
                (board["id"],),
            ).fetchone()[0]
            cursor = conn.execute(
                "INSERT INTO columns(board_id, title, position, created_at) VALUES (?, ?, ?, ?)",
                (board["id"], clean, float(max_pos) + POSITION_STEP, now),
            )
            column_id = cursor.lastrowid
            self._log(conn, "column_created", None, "Колонка «{title}»".format(title=clean))
            row = conn.execute("SELECT * FROM columns WHERE id = ?", (column_id,)).fetchone()
            return self._serialize_column(row)

    def update_column(self, column_id, title):
        clean = _clean_title(title)
        with self.db.transaction() as conn:
            row = self._column_row(conn, column_id)
            conn.execute("UPDATE columns SET title = ? WHERE id = ?", (clean, column_id))
            self._log(
                conn,
                "column_updated",
                None,
                "Колонка «{old}» переименована в «{new}»".format(old=row["title"], new=clean),
            )
            updated = conn.execute("SELECT * FROM columns WHERE id = ?", (column_id,)).fetchone()
            return self._serialize_column(updated)

    def delete_column(self, column_id):
        with self.db.transaction() as conn:
            row = self._column_row(conn, column_id)
            conn.execute("DELETE FROM columns WHERE id = ?", (column_id,))
            self._log(
                conn,
                "column_deleted",
                None,
                "Колонка «{title}» удалена".format(title=row["title"]),
            )

    # ----------------------------------------------------------------- карточки

    def create_card(self, column_id, payload):
        data = _ensure_object(payload)
        if "title" not in data:
            raise ValidationError("Поле title обязательно", field="title")
        title = _clean_title(data.get("title"))
        description = _clean_description(data.get("description", ""))
        priority = _clean_priority(data.get("priority", "medium"))
        tags = _clean_tags(data.get("tags", []))
        due_date = _clean_due_date(data.get("due_date"))
        now = self._now()
        with self.db.transaction() as conn:
            column = self._column_row(conn, column_id)
            max_pos = conn.execute(
                "SELECT COALESCE(MAX(position), 0) FROM cards WHERE column_id = ?",
                (column_id,),
            ).fetchone()[0]
            cursor = conn.execute(
                """
                INSERT INTO cards(board_id, column_id, title, description, priority, tags,
                                  due_date, position, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    column["board_id"],
                    column_id,
                    title,
                    description,
                    priority,
                    json.dumps(tags, ensure_ascii=False),
                    due_date,
                    float(max_pos) + POSITION_STEP,
                    now,
                    now,
                ),
            )
            card_id = cursor.lastrowid
            self._log(
                conn, "card_created", card_id, "Карточка «{title}»".format(title=title)
            )
            return self._card_dict(conn, card_id)

    def update_card(self, card_id, payload):
        data = _ensure_object(payload)
        with self.db.transaction() as conn:
            row = self._card_row(conn, card_id)
            title = row["title"]
            description = row["description"]
            priority = row["priority"]
            try:
                tags = json.loads(row["tags"] or "[]")
            except (TypeError, ValueError):
                tags = []
            due_date = row["due_date"]
            changed = False
            if "title" in data:
                title = _clean_title(data.get("title"))
                changed = True
            if "description" in data:
                description = _clean_description(data.get("description"))
                changed = True
            if "priority" in data:
                priority = _clean_priority(data.get("priority"))
                changed = True
            if "tags" in data:
                tags = _clean_tags(data.get("tags"))
                changed = True
            if "due_date" in data:
                due_date = _clean_due_date(data.get("due_date"))
                changed = True
            if changed:
                conn.execute(
                    """
                    UPDATE cards
                       SET title = ?, description = ?, priority = ?, tags = ?, due_date = ?,
                           updated_at = ?
                     WHERE id = ?
                    """,
                    (
                        title,
                        description,
                        priority,
                        json.dumps(tags, ensure_ascii=False),
                        due_date,
                        self._now(),
                        card_id,
                    ),
                )
                self._log(
                    conn,
                    "card_updated",
                    card_id,
                    "Карточка «{title}» обновлена".format(title=title),
                )
            return self._card_dict(conn, card_id)

    def delete_card(self, card_id):
        with self.db.transaction() as conn:
            row = self._card_row(conn, card_id)
            conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
            self._log(
                conn,
                "card_deleted",
                card_id,
                "Карточка «{title}» удалена".format(title=row["title"]),
            )

    def move_card(self, card_id, payload):
        data = _ensure_object(payload)
        if "column_id" not in data:
            raise ValidationError("Поле column_id обязательно", field="column_id")
        column_id = _clean_int(data.get("column_id"), "column_id", minimum=1)
        if "after_card_id" in data:
            raw_after = data.get("after_card_id")
            after_card_id = (
                None
                if raw_after is None
                else _clean_int(raw_after, "after_card_id", minimum=1)
            )
        else:
            after_card_id = UNSET
        with self.db.transaction() as conn:
            card = self._card_row(conn, card_id)
            column = self._column_row(conn, column_id)
            rows = [
                row
                for row in conn.execute(
                    "SELECT id, position FROM cards WHERE column_id = ? ORDER BY position, id",
                    (column_id,),
                ).fetchall()
                if row["id"] != card_id
            ]
            new_pos = None
            if after_card_id is UNSET:
                new_pos = (float(rows[-1]["position"]) + POSITION_STEP) if rows else POSITION_STEP
            elif after_card_id is None:
                new_pos = (float(rows[0]["position"]) - POSITION_STEP) if rows else POSITION_STEP
            else:
                index = next(
                    (i for i, row in enumerate(rows) if row["id"] == after_card_id), None
                )
                if index is None:
                    raise ValidationError(
                        "Карточка after_card_id не найдена в целевой колонке",
                        field="after_card_id",
                    )
                low = float(rows[index]["position"])
                next_row = rows[index + 1] if index + 1 < len(rows) else None
                if next_row is None:
                    new_pos = low + POSITION_STEP
                else:
                    high = float(next_row["position"])
                    if high - low < 2 * MIN_POSITION_GAP:
                        order = [row["id"] for row in rows]
                        order.insert(index + 1, card_id)
                        for position_index, ordered_id in enumerate(order):
                            conn.execute(
                                "UPDATE cards SET position = ? WHERE id = ?",
                                (float((position_index + 1) * POSITION_STEP), ordered_id),
                            )
                        new_pos = float((index + 2) * POSITION_STEP)
                    else:
                        new_pos = (low + high) / 2.0
            conn.execute(
                "UPDATE cards SET column_id = ?, position = ?, updated_at = ? WHERE id = ?",
                (column_id, new_pos, self._now(), card_id),
            )
            self._log(
                conn,
                "card_moved",
                card_id,
                "Карточка «{title}» → колонка «{column}»".format(
                    title=card["title"], column=column["title"]
                ),
            )
            return {"card": self._card_dict(conn, card_id)}

    # -------------------------------------------------------------------- таймер

    def _active_entry(self, conn):
        return conn.execute(
            """
            SELECT te.id, te.card_id, te.started_at
              FROM time_entries te
             WHERE te.ended_at IS NULL
             ORDER BY te.id
             LIMIT 1
            """
        ).fetchone()

    def start_timer(self, card_id):
        with self.db.transaction() as conn:
            card = self._card_row(conn, card_id)
            now = self._now()
            open_entries = conn.execute(
                """
                SELECT te.id, te.card_id, te.started_at, c.title
                  FROM time_entries te
                  JOIN cards c ON c.id = te.card_id
                 WHERE te.ended_at IS NULL
                 ORDER BY te.id
                """
            ).fetchall()
            for entry in open_entries:
                if entry["card_id"] == card_id:
                    return {
                        "card_id": card_id,
                        "active": True,
                        "started_at": entry["started_at"],
                        "stopped_cards": [],
                    }
            stopped_cards = []
            for entry in open_entries:
                if entry["card_id"] == card_id:
                    continue
                conn.execute(
                    "UPDATE time_entries SET ended_at = ? WHERE id = ?", (now, entry["id"])
                )
                stopped_cards.append(entry["card_id"])
                self._log(
                    conn,
                    "timer_stopped",
                    entry["card_id"],
                    "Таймер остановлен: «{title}»".format(title=entry["title"]),
                )
            conn.execute(
                "INSERT INTO time_entries(card_id, started_at, ended_at) VALUES (?, ?, NULL)",
                (card_id, now),
            )
            self._log(
                conn,
                "timer_started",
                card_id,
                "Таймер запущен: «{title}»".format(title=card["title"]),
            )
            return {
                "card_id": card_id,
                "active": True,
                "started_at": now,
                "stopped_cards": stopped_cards,
            }

    def stop_timer(self, card_id):
        with self.db.transaction() as conn:
            card = self._card_row(conn, card_id)
            now = self._now()
            row = conn.execute(
                "SELECT id FROM time_entries WHERE card_id = ? AND ended_at IS NULL",
                (card_id,),
            ).fetchone()
            stopped = row is not None
            if stopped:
                conn.execute(
                    "UPDATE time_entries SET ended_at = ? WHERE id = ?", (now, row["id"])
                )
                self._log(
                    conn,
                    "timer_stopped",
                    card_id,
                    "Таймер остановлен: «{title}»".format(title=card["title"]),
                )
            card_info = self._card_dict(conn, card_id)
            return {
                "card_id": card_id,
                "active": False,
                "stopped": stopped,
                "tracked_seconds": card_info["tracked_seconds"],
            }

    def get_active_timer(self):
        with self.db.read() as conn:
            now_ts = self._now_ts()
            entry = self._active_entry(conn)
            if entry is None:
                return {
                    "active": False,
                    "card": None,
                    "started_at": None,
                    "elapsed_seconds": 0,
                }
            return {
                "active": True,
                "card": self._card_dict(conn, entry["card_id"], now_ts),
                "started_at": entry["started_at"],
                "elapsed_seconds": max(0, int(now_ts - parse_iso(entry["started_at"]))),
            }

    # -------------------------------------------------------- статистика и лента

    def stats(self, days=7):
        days = _clean_int(days, "days", minimum=1, maximum=90)
        with self.db.read() as conn:
            now_ts = self._now_ts()
            board = self._build_board(conn, now_ts)
            today = _today_utc(now_ts)
            buckets = []
            for offset in range(days - 1, -1, -1):
                day = today - dt.timedelta(days=offset)
                start = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)
                end = start + dt.timedelta(days=1)
                buckets.append(
                    {
                        "date": day.isoformat(),
                        "seconds": 0.0,
                        "start": start.timestamp(),
                        "end": end.timestamp(),
                    }
                )
            for entry in conn.execute("SELECT started_at, ended_at FROM time_entries"):
                start_ts = parse_iso(entry["started_at"])
                end_ts = parse_iso(entry["ended_at"]) if entry["ended_at"] else now_ts
                if end_ts <= start_ts:
                    continue
                for bucket in buckets:
                    overlap = min(end_ts, bucket["end"]) - max(start_ts, bucket["start"])
                    if overlap > 0:
                        bucket["seconds"] += overlap
            by_column = []
            by_priority = {priority: 0 for priority in PRIORITIES}
            total_cards = 0
            overdue = 0
            active_card = None
            for column in board["columns"]:
                seconds = 0
                for card in column["cards"]:
                    total_cards += 1
                    seconds += card["tracked_seconds"]
                    by_priority[card["priority"]] = by_priority.get(card["priority"], 0) + 1
                    if card["overdue"]:
                        overdue += 1
                    if card["timer_running"]:
                        active_card = card
                by_column.append(
                    {
                        "id": column["id"],
                        "title": column["title"],
                        "cards": len(column["cards"]),
                        "seconds": int(seconds),
                    }
                )
            days_out = [
                {"date": bucket["date"], "seconds": int(round(bucket["seconds"]))}
                for bucket in buckets
            ]
            active_timer = None
            if active_card is not None:
                started_ts = parse_iso(active_card["timer_started_at"])
                active_timer = {
                    "card_id": active_card["id"],
                    "started_at": active_card["timer_started_at"],
                    "elapsed_seconds": max(0, int(now_ts - started_ts)),
                }
            return {
                "today": today.isoformat(),
                "total_cards": total_cards,
                "overdue": overdue,
                "by_column": by_column,
                "by_priority": by_priority,
                "days": days_out,
                "total_seconds": sum(item["seconds"] for item in days_out),
                "active_timer": active_timer,
            }

    def activity(self, limit=50):
        limit = _clean_int(limit, "limit", minimum=1, maximum=200)
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return {
                "items": [
                    {
                        "id": row["id"],
                        "created_at": row["created_at"],
                        "card_id": row["card_id"],
                        "action": row["action"],
                        "details": row["details"],
                    }
                    for row in rows
                ]
            }

    # ----------------------------------------------------------- экспорт/импорт

    def export_doc(self):
        with self.db.read() as conn:
            board = self._board_row(conn)
            columns = conn.execute(
                "SELECT id, title, position FROM columns WHERE board_id = ? ORDER BY position, id",
                (board["id"],),
            ).fetchall()
            cards = conn.execute(
                """
                SELECT id, column_id, title, description, priority, tags, due_date,
                       position, created_at, updated_at
                  FROM cards
                 WHERE board_id = ?
                 ORDER BY column_id, position, id
                """,
                (board["id"],),
            ).fetchall()
            entries = conn.execute(
                "SELECT card_id, started_at, ended_at FROM time_entries ORDER BY id"
            ).fetchall()
            return {
                "format": EXPORT_FORMAT,
                "version": EXPORT_VERSION,
                "exported_at": self._now(),
                "board": {"title": board["title"]},
                "columns": [
                    {
                        "id": row["id"],
                        "title": row["title"],
                        "position": float(row["position"]),
                    }
                    for row in columns
                ],
                "cards": [
                    {
                        "id": row["id"],
                        "column_id": row["column_id"],
                        "title": row["title"],
                        "description": row["description"],
                        "priority": row["priority"],
                        "tags": json.loads(row["tags"] or "[]"),
                        "due_date": row["due_date"],
                        "position": float(row["position"]),
                        "created_at": row["created_at"],
                        "updated_at": row["updated_at"],
                    }
                    for row in cards
                ],
                "time_entries": [
                    {
                        "card_id": row["card_id"],
                        "started_at": row["started_at"],
                        "ended_at": row["ended_at"],
                    }
                    for row in entries
                ],
            }

    def _validate_import(self, doc):
        _ensure_object(doc)
        if doc.get("format") != EXPORT_FORMAT:
            raise ValidationError(
                "Ожидался формат {expected}".format(expected=EXPORT_FORMAT), field="format"
            )
        if doc.get("version") != EXPORT_VERSION or isinstance(doc.get("version"), bool):
            raise ValidationError(
                "Поддерживается только версия экспорта {version}".format(version=EXPORT_VERSION),
                field="version",
            )
        board_raw = doc.get("board")
        if not isinstance(board_raw, dict):
            raise ValidationError("Поле board должно быть объектом", field="board")
        board_title = _clean_title(board_raw.get("title"), field="board.title")

        columns_raw = doc.get("columns")
        if not isinstance(columns_raw, list):
            raise ValidationError("Поле columns должно быть массивом", field="columns")
        columns = []
        if not columns_raw:
            for index, title in enumerate(DEFAULT_COLUMNS):
                columns.append(
                    {"id": index + 1, "title": title, "position": float((index + 1) * POSITION_STEP)}
                )
        else:
            seen = set()
            for index, item in enumerate(columns_raw):
                prefix = "columns[{index}]".format(index=index)
                if not isinstance(item, dict):
                    raise ValidationError("Элемент {prefix} должен быть объектом".format(prefix=prefix))
                column_id = _clean_int(item.get("id"), prefix + ".id", minimum=1)
                if column_id in seen:
                    raise ValidationError("Повторяющийся id колонки: {id}".format(id=column_id), field=prefix + ".id")
                seen.add(column_id)
                title = _clean_title(item.get("title"), field=prefix + ".title")
                position = (
                    _clean_position(item.get("position"), prefix + ".position")
                    if "position" in item
                    else float((index + 1) * POSITION_STEP)
                )
                columns.append({"id": column_id, "title": title, "position": position})

        cards_raw = doc.get("cards", [])
        if not isinstance(cards_raw, list):
            raise ValidationError("Поле cards должно быть массивом", field="cards")
        column_ids = {column["id"] for column in columns}
        now = self._now()
        cards = []
        seen_cards = set()
        for index, item in enumerate(cards_raw):
            prefix = "cards[{index}]".format(index=index)
            if not isinstance(item, dict):
                raise ValidationError("Элемент {prefix} должен быть объектом".format(prefix=prefix))
            card_id = _clean_int(item.get("id"), prefix + ".id", minimum=1)
            if card_id in seen_cards:
                raise ValidationError("Повторяющийся id карточки: {id}".format(id=card_id), field=prefix + ".id")
            seen_cards.add(card_id)
            column_id = _clean_int(item.get("column_id"), prefix + ".column_id", minimum=1)
            if column_id not in column_ids:
                raise ValidationError(
                    "Карточка {id} ссылается на несуществующую колонку {column}".format(
                        id=card_id, column=column_id
                    ),
                    field=prefix + ".column_id",
                )
            title = _clean_title(item.get("title"), field=prefix + ".title")
            description = _clean_description(item.get("description", ""))
            priority = _clean_priority(item.get("priority", "medium"))
            tags = _clean_tags(item.get("tags", []))
            due_date = _clean_due_date(item.get("due_date"))
            position = (
                _clean_position(item.get("position"), prefix + ".position")
                if "position" in item
                else float((index + 1) * POSITION_STEP)
            )
            created_at = item.get("created_at")
            updated_at = item.get("updated_at")
            created_iso = iso_from_ts(parse_iso(created_at)) if is_valid_iso(created_at) else now
            updated_iso = iso_from_ts(parse_iso(updated_at)) if is_valid_iso(updated_at) else created_iso
            cards.append(
                {
                    "id": card_id,
                    "column_id": column_id,
                    "title": title,
                    "description": description,
                    "priority": priority,
                    "tags": tags,
                    "due_date": due_date,
                    "position": position,
                    "created_at": created_iso,
                    "updated_at": updated_iso,
                }
            )

        entries_raw = doc.get("time_entries", [])
        if not isinstance(entries_raw, list):
            raise ValidationError("Поле time_entries должно быть массивом", field="time_entries")
        entries = []
        running = 0
        for index, item in enumerate(entries_raw):
            prefix = "time_entries[{index}]".format(index=index)
            if not isinstance(item, dict):
                raise ValidationError("Элемент {prefix} должен быть объектом".format(prefix=prefix))
            card_id = _clean_int(item.get("card_id"), prefix + ".card_id", minimum=1)
            if card_id not in seen_cards:
                raise ValidationError(
                    "Интервал времени ссылается на несуществующую карточку {card}".format(card=card_id),
                    field=prefix + ".card_id",
                )
            started_at = item.get("started_at")
            if not is_valid_iso(started_at):
                raise ValidationError(
                    "Поле {field} должно быть датой ISO 8601".format(field=prefix + ".started_at"),
                    field=prefix + ".started_at",
                )
            started_ts = parse_iso(started_at)
            ended_at = item.get("ended_at")
            if ended_at is None:
                ended_iso = None
                running += 1
                if running > 1:
                    raise ValidationError(
                        "Допускается не более одного интервала с ended_at: null",
                        field=prefix + ".ended_at",
                    )
            else:
                if not is_valid_iso(ended_at):
                    raise ValidationError(
                        "Поле {field} должно быть датой ISO 8601 или null".format(
                            field=prefix + ".ended_at"
                        ),
                        field=prefix + ".ended_at",
                    )
                ended_ts = parse_iso(ended_at)
                if ended_ts < started_ts:
                    raise ValidationError(
                        "Поле {field} не может быть раньше started_at".format(field=prefix + ".ended_at"),
                        field=prefix + ".ended_at",
                    )
                ended_iso = iso_from_ts(ended_ts)
            entries.append(
                {
                    "card_id": card_id,
                    "started_at": iso_from_ts(started_ts),
                    "ended_at": ended_iso,
                }
            )

        parsed = {
            "board_title": board_title,
            "columns": columns,
            "cards": cards,
            "time_entries": entries,
        }
        summary = {
            "columns": len(columns),
            "cards": len(cards),
            "time_entries": len(entries),
            "running_timers": running,
        }
        return parsed, summary

    def import_doc(self, doc, dry_run=False):
        parsed, summary = self._validate_import(doc)
        if dry_run:
            return {"dry_run": True, "summary": summary}
        with self.db.transaction() as conn:
            self._board_row(conn)
            conn.execute("DELETE FROM cards")
            conn.execute("DELETE FROM columns")
            conn.execute("DELETE FROM boards")
            cursor = conn.execute(
                "INSERT INTO boards(title, created_at) VALUES (?, ?)",
                (parsed["board_title"], self._now()),
            )
            board_id = cursor.lastrowid
            for column in parsed["columns"]:
                conn.execute(
                    "INSERT INTO columns(id, board_id, title, position, created_at) VALUES (?, ?, ?, ?, ?)",
                    (column["id"], board_id, column["title"], column["position"], self._now()),
                )
            for card in parsed["cards"]:
                conn.execute(
                    """
                    INSERT INTO cards(id, board_id, column_id, title, description, priority, tags,
                                      due_date, position, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        card["id"],
                        board_id,
                        card["column_id"],
                        card["title"],
                        card["description"],
                        card["priority"],
                        json.dumps(card["tags"], ensure_ascii=False),
                        card["due_date"],
                        card["position"],
                        card["created_at"],
                        card["updated_at"],
                    ),
                )
            for entry in parsed["time_entries"]:
                conn.execute(
                    "INSERT INTO time_entries(card_id, started_at, ended_at) VALUES (?, ?, ?)",
                    (entry["card_id"], entry["started_at"], entry["ended_at"]),
                )
            self._log(
                conn,
                "imported",
                None,
                "Импортировано: колонок {columns}, карточек {cards}".format(
                    columns=summary["columns"], cards=summary["cards"]
                ),
            )
            return {
                "dry_run": False,
                "summary": summary,
                "board": self._build_board(conn, self._now_ts()),
            }

    # ------------------------------------------------------------- демо-данные

    def seed_demo(self):
        with self.db.transaction() as conn:
            board = self._board_row(conn)
            existing = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            if existing:
                return {"seeded": False, "cards": int(existing)}
            columns = conn.execute(
                "SELECT id, title FROM columns WHERE board_id = ? ORDER BY position, id",
                (board["id"],),
            ).fetchall()
            now_ts = self._now_ts()
            now = iso_from_ts(now_ts)
            while len(columns) < 3:
                title = DEFAULT_COLUMNS[len(columns)]
                cursor = conn.execute(
                    "INSERT INTO columns(board_id, title, position, created_at) VALUES (?, ?, ?, ?)",
                    (board["id"], title, float((len(columns) + 1) * POSITION_STEP), now),
                )
                columns = conn.execute(
                    "SELECT id, title FROM columns WHERE board_id = ? ORDER BY position, id",
                    (board["id"],),
                ).fetchall()
            today = _today_utc(now_ts)

            def day(offset):
                return (today + dt.timedelta(days=offset)).isoformat()

            demo = [
                {
                    "col": 0,
                    "title": "Продумать структуру доски",
                    "description": "Колонки, приоритеты, теги и сроки.",
                    "priority": "high",
                    "tags": ["план"],
                    "due_date": day(2),
                    "entries": [(-3 * 86400 - 1800, -3 * 86400)],
                },
                {
                    "col": 0,
                    "title": "Собрать требования",
                    "description": "Что должно быть в первой версии, а что подождёт.",
                    "priority": "medium",
                    "tags": ["анализ"],
                    "due_date": day(4),
                    "entries": [],
                },
                {
                    "col": 0,
                    "title": "Настроить резервное копирование",
                    "description": "Экспорт JSON по расписанию.",
                    "priority": "low",
                    "tags": ["инфра"],
                    "due_date": None,
                    "entries": [],
                },
                {
                    "col": 1,
                    "title": "Сверстать карточки",
                    "description": "Заголовок, теги, приоритет, срок и таймер.",
                    "priority": "high",
                    "tags": ["ui", "frontend"],
                    "due_date": day(1),
                    "entries": [(-540, None)],
                },
                {
                    "col": 1,
                    "title": "Подключить статистику",
                    "description": "Запрос к /api/v1/stats и столбики по дням.",
                    "priority": "medium",
                    "tags": ["api"],
                    "due_date": day(3),
                    "entries": [(-1800, -900)],
                },
                {
                    "col": 1,
                    "title": "Проверить drag & drop",
                    "description": "Перенос между колонками и сортировка внутри колонки.",
                    "priority": "medium",
                    "tags": ["ui", "тесты"],
                    "due_date": day(-1),
                    "entries": [(-7200, -5400)],
                },
                {
                    "col": 2,
                    "title": "Выбрать стек",
                    "description": "Только стандартная библиотека Python и ванильный JS.",
                    "priority": "low",
                    "tags": ["план"],
                    "due_date": None,
                    "entries": [(-2 * 86400 - 1200, -2 * 86400)],
                },
                {
                    "col": 2,
                    "title": "Настроить CI",
                    "description": "Тесты бэкенда, JS-логики и smoke-проверка.",
                    "priority": "medium",
                    "tags": ["ci", "инфра"],
                    "due_date": None,
                    "entries": [(-2 * 86400 - 3600, -2 * 86400 - 1200)],
                },
            ]
            per_column = {}
            for item in demo:
                column_id = columns[item["col"]]["id"]
                position = float((per_column.get(column_id, 0) + 1) * POSITION_STEP)
                per_column[column_id] = per_column.get(column_id, 0) + 1
                cursor = conn.execute(
                    """
                    INSERT INTO cards(board_id, column_id, title, description, priority, tags,
                                      due_date, position, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        board["id"],
                        column_id,
                        item["title"],
                        item["description"],
                        item["priority"],
                        json.dumps(item["tags"], ensure_ascii=False),
                        item["due_date"],
                        position,
                        now,
                        now,
                    ),
                )
                card_id = cursor.lastrowid
                for start_offset, end_offset in item["entries"]:
                    started_at = iso_from_ts(now_ts + start_offset)
                    ended_at = None if end_offset is None else iso_from_ts(now_ts + end_offset)
                    conn.execute(
                        "INSERT INTO time_entries(card_id, started_at, ended_at) VALUES (?, ?, ?)",
                        (card_id, started_at, ended_at),
                    )
            self._log(
                conn,
                "demo_seeded",
                None,
                "Добавлены демо-карточки ({count})".format(count=len(demo)),
            )
            return {"seeded": True, "cards": len(demo)}
