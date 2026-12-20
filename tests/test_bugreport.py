import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import bugreport


SAMPLE_INFO = {
    "schema": 1,
    "tool": {"name": "bugreport.py", "version": "1.0.0"},
    "generated_at": "2026-12-20T00:00:00Z",
    "system": {"os": "TestOS-1.0", "python": "3.12.1", "machine": "X86_64"},
    "git": {"branch": "main", "commit": "abc1234", "dirty": False},
}


def fresh_info():
    return json.loads(json.dumps(SAMPLE_INFO))


class RenderTests(unittest.TestCase):
    def test_markdown_contains_system_and_git(self):
        text = bugreport.render_markdown(SAMPLE_INFO)
        self.assertIn("TestOS-1.0", text)
        self.assertIn("Python: 3.12.1", text)
        self.assertIn("ветка `main`", text)
        self.assertIn("рабочее дерево чистое", text)

    def test_markdown_reports_dirty_tree(self):
        info = fresh_info()
        info["git"]["dirty"] = True
        self.assertIn("есть незакоммиченные изменения", bugreport.render_markdown(info))

    def test_markdown_without_git(self):
        info = fresh_info()
        info["git"] = None
        self.assertIn("Git: данные недоступны", bugreport.render_markdown(info))

    def test_json_roundtrip(self):
        rendered = bugreport.render_json(SAMPLE_INFO)
        self.assertEqual(json.loads(rendered), SAMPLE_INFO)
        self.assertTrue(rendered.endswith("\n"))


class SanitizeTests(unittest.TestCase):
    def test_clip_truncates_long_values(self):
        self.assertEqual(bugreport.clip("a" * 10, limit=5), "aaaa…")
        self.assertEqual(bugreport.clip("abc", limit=5), "abc")

    def test_redact_home_replaces_windows_and_posix_paths(self):
        home = r"C:\Users\alice"
        source = r"path C:\Users\alice\project and C:/Users/alice/project"
        redacted = bugreport.redact_home(source, home=home)
        self.assertNotIn("alice", redacted)
        self.assertIn("~", redacted)

    def test_redact_value_walks_nested_structures(self):
        home = "/home/alice"
        value = {
            "a": "/home/alice/x",
            "b": ["/home/alice/y", 3],
            "c": {"d": "/home/alice/z"},
        }
        result = bugreport._redact_value(value, home=home)
        self.assertEqual(
            result,
            {"a": "~/x", "b": ["~/y", 3], "c": {"d": "~/z"}},
        )

    def test_collect_info_has_expected_shape(self):
        info = bugreport.collect_info(include_git=False)
        self.assertEqual(info["schema"], 1)
        self.assertEqual(info["tool"]["name"], "bugreport.py")
        self.assertIsNone(info["git"])
        self.assertTrue(info["generated_at"].endswith("Z"))
        self.assertEqual(
            sorted(info["system"]),
            ["machine", "os", "python"],
        )


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class GitTests(unittest.TestCase):
    def test_collect_git_outside_repository_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(bugreport.collect_git(tmp))

    def test_collect_git_reads_branch_commit_and_dirty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run(*args):
                subprocess.run(
                    ["git", *args],
                    cwd=tmp,
                    check=True,
                    capture_output=True,
                    text=True,
                )

            run("init", "-q")
            run("config", "user.email", "test@example.com")
            run("config", "user.name", "Test")
            (Path(tmp) / "a.txt").write_text("hello", encoding="utf-8")
            run("add", "a.txt")
            run("commit", "-q", "-m", "init")

            info = bugreport.collect_git(tmp)
            self.assertIsNotNone(info)
            self.assertFalse(info["dirty"])
            self.assertTrue(info["commit"])
            self.assertTrue(info["branch"])

            (Path(tmp) / "a.txt").write_text("changed", encoding="utf-8")
            self.assertTrue(bugreport.collect_git(tmp)["dirty"])


class CliTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "bugreport.py"), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_cli_json_without_git(self):
        proc = self._run("--json", "--no-git")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIsNone(data["git"])
        self.assertEqual(data["schema"], 1)
        self.assertIn("python", data["system"])

    def test_cli_markdown_stdout(self):
        proc = self._run("--no-git")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("**Диагностика**", proc.stdout)
        self.assertIn("Git: данные недоступны", proc.stdout)

    def test_cli_writes_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.json"
            proc = self._run("--json", "--no-git", "-o", str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["tool"]["name"], "bugreport.py")

    def test_cli_missing_repo_is_not_fatal(self):
        proc = self._run("--json", "--repo", str(ROOT / "no-such-dir"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIsNone(data["git"])


if __name__ == "__main__":
    unittest.main()
