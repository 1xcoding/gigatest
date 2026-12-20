import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pulseboard.db import Database
from pulseboard.errors import NotFoundError, ValidationError
from pulseboard.store import DEFAULT_COLUMNS, Store

UTC = dt.timezone.utc


class FakeClock:
    def __init__(self, start=None):
        self.now = (
            dt.datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC).timestamp()
            if start is None
            else float(start)
        )

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "store.db"
        self.db = Database(str(self.db_path))
        self.clock = FakeClock()
        self.store = Store(self.db, clock=self.clock)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def board(self):
        return self.store.get_board()

    def column_ids(self):
        return [column["id"] for column in self.board()["columns"]]

    def card_ids(self, column_index=0):
        return [card["id"] for card in self.board()["columns"][column_index]["cards"]]


class BoardAndColumnTests(StoreTestCase):
    def test_initial_board_has_default_columns(self):
        board = self.board()
        self.assertEqual(board["title"], "Моя доска")
        self.assertEqual([c["title"] for c in board["columns"]], list(DEFAULT_COLUMNS))
        self.assertEqual(board["columns"][0]["cards"], [])

    def test_update_board_title(self):
        board = self.store.update_board("  Новая доска  ")
        self.assertEqual(board["title"], "Новая доска")
        with self.assertRaises(ValidationError):
            self.store.update_board("   ")
        with self.assertRaises(ValidationError):
            self.store.update_board("x" * 201)

    def test_column_crud(self):
        created = self.store.create_column("Идеи")
        self.assertEqual(created["title"], "Идеи")
        self.assertGreater(created["position"], self.board()["columns"][-2]["position"])
        updated = self.store.update_column(created["id"], "Идеи и планы")
        self.assertEqual(updated["title"], "Идеи и планы")
        self.store.delete_column(created["id"])
        self.assertEqual(len(self.board()["columns"]), 3)
        with self.assertRaises(NotFoundError):
            self.store.delete_column(created["id"])

    def test_delete_column_cascades_cards(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "Временная"})
        self.store.start_timer(card["id"])
        self.store.delete_column(col)
        with self.assertRaises(NotFoundError):
            self.store.update_card(card["id"], {"title": "Уже нет"})
        self.assertIsNone(self.store.get_active_timer()["card"])


class CardTests(StoreTestCase):
    def test_create_card_defaults_and_validation(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "  Первая задача  "})
        self.assertEqual(card["title"], "Первая задача")
        self.assertEqual(card["description"], "")
        self.assertEqual(card["priority"], "medium")
        self.assertEqual(card["tags"], [])
        self.assertIsNone(card["due_date"])
        self.assertFalse(card["timer_running"])
        self.assertEqual(card["tracked_seconds"], 0)
        self.assertEqual(card["column_id"], col)

        with self.assertRaises(ValidationError) as ctx:
            self.store.create_card(col, {})
        self.assertEqual(ctx.exception.field, "title")
        with self.assertRaises(ValidationError):
            self.store.create_card(col, {"title": "x", "priority": "urgent"})
        with self.assertRaises(ValidationError):
            self.store.create_card(col, {"title": "x", "due_date": "20.12.2026"})
        with self.assertRaises(ValidationError):
            self.store.create_card(col, {"title": "x", "tags": "не массив"})
        with self.assertRaises(NotFoundError):
            self.store.create_card(9999, {"title": "x"})

    def test_tags_are_trimmed_and_deduplicated(self):
        col = self.column_ids()[0]
        card = self.store.create_card(
            col, {"title": "Теги", "tags": [" ui ", "UI", "api", "", "api"]}
        )
        self.assertEqual(card["tags"], ["ui", "api"])

    def test_update_card_fields(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "Старое"})
        updated = self.store.update_card(
            card["id"],
            {
                "title": "Новое",
                "description": "Описание",
                "priority": "high",
                "tags": ["срочно"],
                "due_date": "2026-12-19",
            },
        )
        self.assertEqual(updated["title"], "Новое")
        self.assertEqual(updated["description"], "Описание")
        self.assertEqual(updated["priority"], "high")
        self.assertEqual(updated["tags"], ["срочно"])
        self.assertEqual(updated["due_date"], "2026-12-19")
        self.assertTrue(updated["overdue"])

        same = self.store.update_card(card["id"], {"unknown": 1})
        self.assertEqual(same["title"], "Новое")

        cleared = self.store.update_card(card["id"], {"due_date": None})
        self.assertIsNone(cleared["due_date"])
        self.assertFalse(cleared["overdue"])

        with self.assertRaises(ValidationError):
            self.store.update_card(card["id"], {"priority": "critical"})

    def test_delete_card(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "Удалить меня"})
        self.store.delete_card(card["id"])
        with self.assertRaises(NotFoundError):
            self.store.delete_card(card["id"])
        self.assertEqual(self.card_ids(0), [])


class MoveTests(StoreTestCase):
    def test_move_within_column_beginning_end_and_after(self):
        col = self.column_ids()[0]
        a = self.store.create_card(col, {"title": "A"})["id"]
        b = self.store.create_card(col, {"title": "B"})["id"]
        c = self.store.create_card(col, {"title": "C"})["id"]
        self.assertEqual(self.card_ids(0), [a, b, c])

        self.store.move_card(c, {"column_id": col, "after_card_id": a})
        self.assertEqual(self.card_ids(0), [a, c, b])

        self.store.move_card(b, {"column_id": col, "after_card_id": None})
        self.assertEqual(self.card_ids(0), [b, a, c])

        self.store.move_card(b, {"column_id": col})
        self.assertEqual(self.card_ids(0), [a, c, b])

    def test_move_to_another_column(self):
        first, second, _ = self.column_ids()
        a = self.store.create_card(first, {"title": "A"})["id"]
        b = self.store.create_card(second, {"title": "B"})["id"]
        moved = self.store.move_card(a, {"column_id": second, "after_card_id": None})
        self.assertEqual(moved["card"]["column_id"], second)
        self.assertEqual(self.card_ids(0), [])
        self.assertEqual(self.card_ids(1), [a, b])

    def test_move_errors(self):
        first, second, _ = self.column_ids()
        a = self.store.create_card(first, {"title": "A"})["id"]
        b = self.store.create_card(second, {"title": "B"})["id"]
        with self.assertRaises(ValidationError):
            self.store.move_card(a, {"column_id": second, "after_card_id": b + 100})
        with self.assertRaises(ValidationError):
            self.store.move_card(a, {"column_id": second, "after_card_id": a})
        with self.assertRaises(ValidationError):
            self.store.move_card(a, {"column_id": "нет"})
        with self.assertRaises(NotFoundError):
            self.store.move_card(a, {"column_id": 9999})
        with self.assertRaises(NotFoundError):
            self.store.move_card(9999, {"column_id": first})

    def test_rebalance_when_gap_is_exhausted(self):
        col = self.column_ids()[0]
        a = self.store.create_card(col, {"title": "A"})["id"]
        b = self.store.create_card(col, {"title": "B"})["id"]
        c = self.store.create_card(col, {"title": "C"})["id"]
        d = self.store.create_card(col, {"title": "D"})["id"]
        with self.store.db.transaction() as conn:
            conn.execute("UPDATE cards SET position = 1000.0 WHERE id = ?", (a,))
            conn.execute("UPDATE cards SET position = 1000.0000005 WHERE id = ?", (b,))
            conn.execute("UPDATE cards SET position = 2000.0 WHERE id = ?", (c,))
            conn.execute("UPDATE cards SET position = 3000.0 WHERE id = ?", (d,))
        self.store.move_card(d, {"column_id": col, "after_card_id": a})
        cards = self.board()["columns"][0]["cards"]
        self.assertEqual([card["id"] for card in cards], [a, d, b, c])
        self.assertEqual([card["position"] for card in cards], [1000.0, 2000.0, 3000.0, 4000.0])

    def test_many_midpoint_insertions_keep_order(self):
        col = self.column_ids()[0]
        anchor = self.store.create_card(col, {"title": "anchor"})["id"]
        created = [self.store.create_card(col, {"title": "c%d" % i})["id"] for i in range(20)]
        for card_id in created:
            self.store.move_card(card_id, {"column_id": col, "after_card_id": anchor})
        self.assertEqual(self.card_ids(0), [anchor] + list(reversed(created)))


class TimerTests(StoreTestCase):
    def test_timer_start_stop_and_single_active_timer(self):
        col = self.column_ids()[0]
        a = self.store.create_card(col, {"title": "A"})["id"]
        b = self.store.create_card(col, {"title": "B"})["id"]

        self.assertFalse(self.store.get_active_timer()["active"])

        started = self.store.start_timer(a)
        self.assertTrue(started["active"])
        self.assertEqual(started["stopped_cards"], [])
        self.clock.advance(90)
        active = self.store.get_active_timer()
        self.assertTrue(active["active"])
        self.assertEqual(active["card"]["id"], a)
        self.assertEqual(active["elapsed_seconds"], 90)

        again = self.store.start_timer(a)
        self.assertEqual(again["started_at"], started["started_at"])
        self.assertEqual(again["stopped_cards"], [])

        switched = self.store.start_timer(b)
        self.assertEqual(switched["stopped_cards"], [a])
        self.clock.advance(30)

        stopped = self.store.stop_timer(b)
        self.assertTrue(stopped["stopped"])
        self.assertEqual(stopped["tracked_seconds"], 30)
        self.assertFalse(self.store.get_active_timer()["active"])

        self.clock.advance(100)
        tracked_a = self.store.get_board()["columns"][0]["cards"][0]
        self.assertEqual(tracked_a["tracked_seconds"], 90)
        self.assertFalse(tracked_a["timer_running"])

        stopped_again = self.store.stop_timer(b)
        self.assertFalse(stopped_again["stopped"])
        self.assertEqual(stopped_again["tracked_seconds"], 30)

    def test_running_timer_counts_towards_tracked_seconds(self):
        col = self.column_ids()[0]
        a = self.store.create_card(col, {"title": "A"})["id"]
        self.store.start_timer(a)
        self.clock.advance(125)
        card = self.board()["columns"][0]["cards"][0]
        self.assertEqual(card["tracked_seconds"], 125)
        self.assertTrue(card["timer_running"])
        self.assertIsNotNone(card["timer_started_at"])

    def test_timer_not_found(self):
        with self.assertRaises(NotFoundError):
            self.store.start_timer(9999)
        with self.assertRaises(NotFoundError):
            self.store.stop_timer(9999)


class StatsTests(StoreTestCase):
    def test_stats_aggregates(self):
        first, second, _ = self.column_ids()
        a = self.store.create_card(first, {"title": "A", "priority": "high", "due_date": "2026-12-19"})
        b = self.store.create_card(second, {"title": "B", "priority": "low"})

        self.store.start_timer(a["id"])
        self.clock.advance(3600)
        self.store.stop_timer(a["id"])
        self.store.start_timer(b["id"])
        self.clock.advance(1800)

        stats = self.store.stats(days=7)
        self.assertEqual(stats["today"], "2026-12-20")
        self.assertEqual(len(stats["days"]), 7)
        self.assertEqual(stats["days"][-1], {"date": "2026-12-20", "seconds": 5400})
        self.assertEqual(stats["days"][0]["date"], "2026-12-14")
        self.assertEqual(stats["total_seconds"], 5400)
        self.assertEqual(stats["total_cards"], 2)
        self.assertEqual(stats["overdue"], 1)
        self.assertEqual(stats["by_priority"], {"low": 1, "medium": 0, "high": 1})
        by_column = {item["id"]: item for item in stats["by_column"]}
        self.assertEqual(by_column[first]["cards"], 1)
        self.assertEqual(by_column[first]["seconds"], 3600)
        self.assertEqual(by_column[second]["seconds"], 1800)
        self.assertEqual(stats["active_timer"]["card_id"], b["id"])
        self.assertEqual(stats["active_timer"]["elapsed_seconds"], 1800)

    def test_stats_splits_entries_across_days(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "Через полночь"})
        self.clock.now = dt.datetime(2026, 12, 19, 23, 30, 0, tzinfo=UTC).timestamp()
        self.store.start_timer(card["id"])
        self.clock.advance(3600)
        self.store.stop_timer(card["id"])
        stats = self.store.stats(days=2)
        self.assertEqual(
            stats["days"],
            [
                {"date": "2026-12-19", "seconds": 1800},
                {"date": "2026-12-20", "seconds": 1800},
            ],
        )
        self.assertEqual(stats["total_seconds"], 3600)

    def test_stats_validates_days(self):
        with self.assertRaises(ValidationError):
            self.store.stats(days=0)
        with self.assertRaises(ValidationError):
            self.store.stats(days=91)
        with self.assertRaises(ValidationError):
            self.store.stats(days="7")


class ExportImportTests(StoreTestCase):
    def test_export_import_roundtrip(self):
        self.store.seed_demo()
        exported = self.store.export_doc()
        self.assertEqual(exported["format"], "pulseboard-export")
        self.assertEqual(exported["version"], 1)
        self.assertEqual(len(exported["cards"]), 8)

        depth_before = self.store.get_board()

        exported["board"]["title"] = "Импортированная доска"
        exported["cards"] = exported["cards"][:5]
        exported["time_entries"] = exported["time_entries"][:2]

        dry = self.store.import_doc(exported, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["summary"]["cards"], 5)
        self.assertEqual(self.store.get_board(), depth_before)

        result = self.store.import_doc(exported)
        self.assertFalse(result["dry_run"])
        board = result["board"]
        self.assertEqual(board["title"], "Импортированная доска")
        total_cards = sum(len(column["cards"]) for column in board["columns"])
        self.assertEqual(total_cards, 5)

    def test_import_validation_does_not_change_state(self):
        col = self.column_ids()[0]
        self.store.create_card(col, {"title": "Останется"})
        before = self.store.get_board()
        exported = self.store.export_doc()

        broken = json.loads(json.dumps(exported))
        broken["cards"][0]["column_id"] = 999
        with self.assertRaises(ValidationError):
            self.store.import_doc(broken)
        self.assertEqual(self.store.get_board(), before)

        bad_format = json.loads(json.dumps(exported))
        bad_format["format"] = "что-то другое"
        with self.assertRaises(ValidationError) as ctx:
            self.store.import_doc(bad_format)
        self.assertEqual(ctx.exception.field, "format")

        two_running = json.loads(json.dumps(exported))
        two_running["time_entries"] = [
            {"card_id": exported["cards"][0]["id"], "started_at": "2026-12-20T10:00:00Z", "ended_at": None},
            {"card_id": exported["cards"][0]["id"], "started_at": "2026-12-20T10:00:00Z", "ended_at": None},
        ]
        with self.assertRaises(ValidationError):
            self.store.import_doc(two_running)

        bad_dates = json.loads(json.dumps(exported))
        bad_dates["time_entries"] = [
            {"card_id": exported["cards"][0]["id"], "started_at": "вчера", "ended_at": "сегодня"}
        ]
        with self.assertRaises(ValidationError):
            self.store.import_doc(bad_dates)
        self.assertEqual(self.store.get_board(), before)

    def test_import_with_empty_columns_creates_defaults(self):
        doc = {
            "format": "pulseboard-export",
            "version": 1,
            "board": {"title": "Пустая"},
            "columns": [],
            "cards": [],
            "time_entries": [],
        }
        result = self.store.import_doc(doc)
        self.assertEqual([c["title"] for c in result["board"]["columns"]], list(DEFAULT_COLUMNS))
        with self.assertRaises(ValidationError):
            self.store.import_doc(dict(doc, version=2))

    def test_import_replaces_state_with_new_ids(self):
        self.store.seed_demo()
        doc = {
            "format": "pulseboard-export",
            "version": 1,
            "board": {"title": "Новая"},
            "columns": [{"id": 50, "title": "Единственная", "position": 1000}],
            "cards": [
                {
                    "id": 77,
                    "column_id": 50,
                    "title": "Первая",
                    "description": "",
                    "priority": "high",
                    "tags": ["x"],
                    "due_date": None,
                    "position": 1000,
                    "created_at": "2026-12-01T00:00:00Z",
                    "updated_at": "2026-12-01T00:00:00Z",
                }
            ],
            "time_entries": [],
        }
        result = self.store.import_doc(doc)
        board = result["board"]
        self.assertEqual(board["title"], "Новая")
        self.assertEqual(board["columns"][0]["id"], 50)
        self.assertEqual(board["columns"][0]["cards"][0]["id"], 77)
        created = self.store.create_card(50, {"title": "Следующая"})
        self.assertGreater(created["id"], 77)


class DemoAndActivityTests(StoreTestCase):
    def test_seed_demo_only_when_empty(self):
        first = self.store.seed_demo()
        self.assertTrue(first["seeded"])
        self.assertEqual(first["cards"], 8)
        second = self.store.seed_demo()
        self.assertFalse(second["seeded"])

        board = self.board()
        total = sum(len(column["cards"]) for column in board["columns"])
        self.assertEqual(total, 8)
        stats = self.store.stats(days=7)
        self.assertEqual(stats["total_cards"], 8)
        self.assertGreaterEqual(stats["overdue"], 1)
        self.assertIsNotNone(stats["active_timer"])
        self.assertGreater(stats["total_seconds"], 0)

    def test_seed_demo_after_import_empty_board(self):
        doc = {
            "format": "pulseboard-export",
            "version": 1,
            "board": {"title": "Пустая"},
            "columns": [],
            "cards": [],
            "time_entries": [],
        }
        self.store.import_doc(doc)
        seeded = self.store.seed_demo()
        self.assertTrue(seeded["seeded"])
        self.assertEqual(seeded["cards"], 8)

    def test_activity_log(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "Событие"})
        self.store.update_card(card["id"], {"priority": "high"})
        self.store.start_timer(card["id"])
        self.store.stop_timer(card["id"])
        items = self.store.activity(limit=10)["items"]
        actions = [item["action"] for item in items]
        self.assertEqual(actions[0], "timer_stopped")
        self.assertEqual(actions[1], "timer_started")
        self.assertIn("card_updated", actions)
        self.assertIn("card_created", actions)
        self.assertEqual(len(self.store.activity(limit=3)["items"]), 3)
        with self.assertRaises(ValidationError):
            self.store.activity(limit=0)

    def test_activity_survives_card_deletion(self):
        col = self.column_ids()[0]
        card = self.store.create_card(col, {"title": "Удаляемая"})
        self.store.delete_card(card["id"])
        items = self.store.activity()["items"]
        self.assertEqual(items[0]["action"], "card_deleted")
        self.assertEqual(items[0]["card_id"], card["id"])


if __name__ == "__main__":
    unittest.main()
