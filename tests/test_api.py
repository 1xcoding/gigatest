import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pulseboard.server import make_server


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "api.db"
        self.server = make_server(str(self.db_path), host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
        if self.server.database is not None:
            self.server.database.close()
        self.tmp.cleanup()

    def raw_request(self, method, path, body=None, raw=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        request_headers = dict(headers or {})
        data = None
        if raw is not None:
            data = raw.encode("utf-8") if isinstance(raw, str) else raw
            request_headers.setdefault("Content-Type", "application/json")
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        try:
            connection.request(method, path, body=data, headers=request_headers)
            response = connection.getresponse()
            payload = response.read()
            status = response.status
            response_headers = {key.lower(): value for key, value in response.getheaders()}
        finally:
            connection.close()
        return status, payload, response_headers

    def api(self, method, path, body=None, raw=None, headers=None):
        status, payload, response_headers = self.raw_request(
            method, path, body=body, raw=raw, headers=headers
        )
        data = None
        if payload:
            data = json.loads(payload.decode("utf-8"))
        return status, data, response_headers

    def column_ids(self):
        status, board, _ = self.api("GET", "/api/v1/board")
        self.assertEqual(status, 200)
        return [column["id"] for column in board["columns"]]

    def assert_error(self, response, status, code):
        got_status, data, _ = response
        self.assertEqual(got_status, status, data)
        self.assertIn("error", data)
        self.assertEqual(data["error"]["code"], code)
        self.assertIsInstance(data["error"]["message"], str)
        self.assertTrue(data["error"]["message"])
        return data


class BasicApiTests(ApiTestCase):
    def test_health(self):
        status, data, headers = self.api("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertIn("version", data)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")

    def test_initial_board(self):
        status, board, _ = self.api("GET", "/api/v1/board")
        self.assertEqual(status, 200)
        self.assertEqual(board["title"], "Моя доска")
        self.assertEqual(
            [column["title"] for column in board["columns"]],
            ["Надо сделать", "В работе", "Готово"],
        )

    def test_board_patch(self):
        status, board, _ = self.api("PATCH", "/api/v1/board", {"title": "Спринт 1"})
        self.assertEqual(status, 200)
        self.assertEqual(board["title"], "Спринт 1")
        self.assert_error(
            self.api("PATCH", "/api/v1/board", {"title": "   "}), 422, "validation_error"
        )

    def test_unknown_path_and_method(self):
        self.assert_error(self.api("GET", "/api/v1/nope"), 404, "not_found")
        self.assert_error(self.api("GET", "/api/v1/import"), 405, "method_not_allowed")
        response = self.api("GET", "/api/v1/import")
        self.assertIn("POST", response[2].get("allow", ""))
        self.assert_error(self.api("PUT", "/api/v1/board", {}), 405, "method_not_allowed")

    def test_invalid_json(self):
        self.assert_error(
            self.api("POST", "/api/v1/columns", raw="{не json"), 400, "invalid_json"
        )
        self.assert_error(self.api("POST", "/api/v1/columns", raw=""), 400, "invalid_json")
        self.assert_error(
            self.api("POST", "/api/v1/columns", body=["не объект"]), 422, "validation_error"
        )

    def test_payload_too_large(self):
        huge = "x" * 1_000_001
        self.assert_error(
            self.api("POST", "/api/v1/columns", raw=huge), 413, "payload_too_large"
        )


class CardApiTests(ApiTestCase):
    def test_card_lifecycle(self):
        first, second, _ = self.column_ids()
        status, card, _ = self.api(
            "POST",
            "/api/v1/columns/%d/cards" % first,
            {
                "title": "Написать тесты",
                "priority": "high",
                "tags": ["tests"],
                "due_date": "2026-12-31",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(card["title"], "Написать тесты")
        self.assertEqual(card["priority"], "high")
        self.assertEqual(card["tags"], ["tests"])

        status, updated, _ = self.api(
            "PATCH", "/api/v1/cards/%d" % card["id"], {"description": "API и хранилище"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["description"], "API и хранилище")
        self.assertEqual(updated["title"], "Написать тесты")

        status, moved, _ = self.api(
            "POST",
            "/api/v1/cards/%d/move" % card["id"],
            {"column_id": second, "after_card_id": None},
        )
        self.assertEqual(status, 200)
        self.assertEqual(moved["card"]["column_id"], second)

        status, payload, _ = self.raw_request("DELETE", "/api/v1/cards/%d" % card["id"])
        self.assertEqual(status, 204)
        self.assertEqual(payload, b"")

        self.assert_error(self.api("DELETE", "/api/v1/cards/%d" % card["id"]), 404, "not_found")
        self.assert_error(
            self.api("PATCH", "/api/v1/cards/%d" % card["id"], {"title": "нет"}), 404, "not_found"
        )

    def test_column_lifecycle(self):
        status, column, _ = self.api("POST", "/api/v1/columns", {"title": "Бэклог"})
        self.assertEqual(status, 201)
        status, updated, _ = self.api(
            "PATCH", "/api/v1/columns/%d" % column["id"], {"title": "Бэклог и идеи"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["title"], "Бэклог и идеи")
        status, payload, _ = self.raw_request("DELETE", "/api/v1/columns/%d" % column["id"])
        self.assertEqual(status, 204)
        self.assert_error(self.api("PATCH", "/api/v1/columns/%d" % column["id"], {"title": "x"}), 404, "not_found")

    def test_card_validation(self):
        first, _, _ = self.column_ids()
        data = self.assert_error(
            self.api("POST", "/api/v1/columns/%d/cards" % first, {}), 422, "validation_error"
        )
        self.assertEqual(data["error"]["field"], "title")
        self.assert_error(
            self.api("POST", "/api/v1/columns/9999/cards", {"title": "x"}), 404, "not_found"
        )
        card = self.api("POST", "/api/v1/columns/%d/cards" % first, {"title": "A"})[1]
        data = self.assert_error(
            self.api("PATCH", "/api/v1/cards/%d" % card["id"], {"priority": "asap"}),
            422,
            "validation_error",
        )
        self.assertEqual(data["error"]["field"], "priority")


class TimerStatsApiTests(ApiTestCase):
    def test_timer_flow_and_stats(self):
        first, second, _ = self.column_ids()
        a = self.api("POST", "/api/v1/columns/%d/cards" % first, {"title": "A"})[1]
        b = self.api("POST", "/api/v1/columns/%d/cards" % second, {"title": "B"})[1]

        status, timer, _ = self.api("GET", "/api/v1/timer")
        self.assertEqual(status, 200)
        self.assertFalse(timer["active"])
        self.assertIsNone(timer["card"])

        status, started, _ = self.api("POST", "/api/v1/cards/%d/timer/start" % a["id"])
        self.assertEqual(status, 200)
        self.assertTrue(started["active"])
        self.assertEqual(started["card_id"], a["id"])

        status, started_b, _ = self.api("POST", "/api/v1/cards/%d/timer/start" % b["id"])
        self.assertEqual(status, 200)
        self.assertEqual(started_b["stopped_cards"], [a["id"]])

        status, active, _ = self.api("GET", "/api/v1/timer")
        self.assertTrue(active["active"])
        self.assertEqual(active["card"]["id"], b["id"])

        status, stopped, _ = self.api("POST", "/api/v1/cards/%d/timer/stop" % b["id"])
        self.assertEqual(status, 200)
        self.assertTrue(stopped["stopped"])
        self.assertFalse(stopped["active"])

        status, stopped_again, _ = self.api("POST", "/api/v1/cards/%d/timer/stop" % b["id"])
        self.assertEqual(status, 200)
        self.assertFalse(stopped_again["stopped"])

        status, stats, _ = self.api("GET", "/api/v1/stats?days=3")
        self.assertEqual(status, 200)
        self.assertEqual(len(stats["days"]), 3)
        self.assertEqual(stats["total_cards"], 2)
        self.assertIsNone(stats["active_timer"])
        self.assertIn("by_column", stats)
        self.assertEqual(set(stats["by_priority"]), {"low", "medium", "high"})

        self.assert_error(self.api("GET", "/api/v1/stats?days=abc"), 422, "validation_error")
        self.assert_error(self.api("GET", "/api/v1/stats?days=500"), 422, "validation_error")

    def test_activity_endpoint(self):
        first, _, _ = self.column_ids()
        self.api("POST", "/api/v1/columns/%d/cards" % first, {"title": "След"})
        status, data, _ = self.api("GET", "/api/v1/activity?limit=5")
        self.assertEqual(status, 200)
        self.assertEqual(data["items"][0]["action"], "card_created")
        self.assert_error(self.api("GET", "/api/v1/activity?limit=0"), 422, "validation_error")


class ExportImportApiTests(ApiTestCase):
    def test_export_dry_run_and_import(self):
        status, exported, headers = self.api("GET", "/api/v1/export")
        self.assertEqual(status, 200)
        self.assertEqual(exported["format"], "pulseboard-export")
        self.assertEqual(headers.get("cache-control"), "no-store")

        first = exported["columns"][0]["id"]
        self.api("POST", "/api/v1/columns/%d/cards" % first, {"title": "Экспортируемая"})
        exported = self.api("GET", "/api/v1/export")[1]
        exported["board"]["title"] = "Из файла"

        status, dry, _ = self.api("POST", "/api/v1/import?dry_run=1", exported)
        self.assertEqual(status, 200)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["summary"]["cards"], 1)
        self.assertEqual(self.api("GET", "/api/v1/board")[1]["title"], "Моя доска")

        status, result, _ = self.api("POST", "/api/v1/import", exported)
        self.assertEqual(status, 200)
        self.assertFalse(result["dry_run"])
        self.assertEqual(result["board"]["title"], "Из файла")
        self.assertEqual(self.api("GET", "/api/v1/board")[1]["title"], "Из файла")

        broken = json.loads(json.dumps(exported))
        broken["format"] = "unknown"
        self.assert_error(self.api("POST", "/api/v1/import", broken), 422, "validation_error")
        self.assertEqual(self.api("GET", "/api/v1/board")[1]["title"], "Из файла")


class StaticApiTests(ApiTestCase):
    def test_index_is_served(self):
        status, body, headers = self.raw_request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertEqual(headers.get("cache-control"), "no-store")
        text = body.decode("utf-8")
        self.assertIn("<html", text.lower())
        self.assertIn("core.js", text)
        self.assertIn("app.js", text)

    def test_head_request_has_no_body(self):
        status, body, headers = self.raw_request("HEAD", "/")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers.get("content-length", "0")), 0)

    def test_static_assets_and_missing_files(self):
        js = self.raw_request("GET", "/app.js")
        self.assertEqual(js[0], 200)
        self.assertIn("javascript", js[2].get("content-type", ""))
        self.assertEqual(js[2].get("cache-control"), "no-cache")
        self.assert_error(self.api("GET", "/missing-file.js"), 404, "not_found")
        self.assert_error(self.api("POST", "/"), 405, "method_not_allowed")

    def test_path_traversal_is_blocked(self):
        for path in (
            "/..%2f..%2fREADME.md",
            "/%2e%2e/%2e%2e/README.md",
            "/..\\..\\README.md",
            "/../pulseboard/server.py",
        ):
            status, data, _ = self.api("GET", path)
            self.assertEqual(status, 404, path)
            self.assertEqual(data["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
