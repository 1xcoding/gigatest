import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SmokeTest(unittest.TestCase):
    """Поднимает реальный процесс `python -m pulseboard` и проходит полный сценарий."""

    def test_full_flow_through_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "smoke.db"
            env = dict(os.environ)
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "pulseboard",
                    "--port",
                    "0",
                    "--db",
                    str(db_path),
                    "--demo",
                ],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=env,
            )
            try:
                line = proc.stdout.readline()
                match = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
                if match is None:
                    stderr = proc.stderr.read() if proc.poll() is not None else ""
                    self.fail("Нет строки запуска: {line!r}; stderr: {stderr!r}".format(line=line, stderr=stderr))
                port = int(match.group(1))

                def call(method, path, body=None):
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
                    data = None
                    headers = {}
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        headers["Content-Type"] = "application/json"
                    try:
                        connection.request(method, path, body=data, headers=headers)
                        response = connection.getresponse()
                        payload = response.read()
                        status = response.status
                        content_type = response.getheader("Content-Type", "")
                    finally:
                        connection.close()
                    parsed = None
                    if payload and "json" in content_type:
                        parsed = json.loads(payload.decode("utf-8"))
                    return status, parsed, payload

                status, health, _ = call("GET", "/api/v1/health")
                self.assertEqual(status, 200)
                self.assertEqual(health["status"], "ok")

                status, page, raw_page = call("GET", "/")
                self.assertEqual(status, 200)
                self.assertIn(b"<html", raw_page.lower())

                status, board, _ = call("GET", "/api/v1/board")
                self.assertEqual(status, 200)
                self.assertEqual(
                    sum(len(column["cards"]) for column in board["columns"]), 8
                )
                first, second = board["columns"][0]["id"], board["columns"][1]["id"]

                status, created, _ = call(
                    "POST",
                    "/api/v1/columns/%d/cards" % first,
                    {"title": "Smoke-карточка", "priority": "high"},
                )
                self.assertEqual(status, 201)
                card_id = created["id"]

                status, moved, _ = call(
                    "POST",
                    "/api/v1/cards/%d/move" % card_id,
                    {"column_id": second, "after_card_id": None},
                )
                self.assertEqual(status, 200)
                self.assertEqual(moved["card"]["column_id"], second)

                status, started, _ = call("POST", "/api/v1/cards/%d/timer/start" % card_id)
                self.assertEqual(status, 200)
                self.assertTrue(started["active"])

                status, stopped, _ = call("POST", "/api/v1/cards/%d/timer/stop" % card_id)
                self.assertEqual(status, 200)
                self.assertTrue(stopped["stopped"])

                status, exported, _ = call("GET", "/api/v1/export")
                self.assertEqual(status, 200)
                self.assertEqual(exported["format"], "pulseboard-export")
                titles = [card["title"] for card in exported["cards"]]
                self.assertIn("Smoke-карточка", titles)

                exported["board"]["title"] = "Smoke-импорт"
                status, dry, _ = call("POST", "/api/v1/import?dry_run=1", exported)
                self.assertEqual(status, 200)
                self.assertTrue(dry["dry_run"])
                self.assertEqual(call("GET", "/api/v1/board")[1]["title"], board["title"])

                status, imported, _ = call("POST", "/api/v1/import", exported)
                self.assertEqual(status, 200)
                self.assertFalse(imported["dry_run"])
                self.assertEqual(imported["board"]["title"], "Smoke-импорт")

                status, stats, _ = call("GET", "/api/v1/stats?days=7")
                self.assertEqual(status, 200)
                self.assertEqual(len(stats["days"]), 7)
                self.assertGreaterEqual(stats["total_cards"], 9)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()


if __name__ == "__main__":
    unittest.main()
