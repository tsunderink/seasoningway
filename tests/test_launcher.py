"""資料 repo 的啟動器 sw.py：版本選擇、安裝、參數與結束代碼的傳遞。"""
import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from fixture_project import INSTALL_ENV, TEST_SOURCE, fake_engine
from seasoningway import __version__
from seasoningway.adapters import LAUNCHER, adapter_files
from test_adapters import DataRepoTest

ENGINE_REPO = Path(__file__).resolve().parents[1]
RELEASE = "https://github.com/tsunderink/seasoningway/releases/download/v{}/seasoningway.zip"


def write_launcher(root: Path, engine: str = "0.5.0") -> Path:
    (root / "seasoningway.toml").write_text(f'engine = "{engine}"\nformat = 1\n', encoding="utf-8")
    path = root / LAUNCHER
    path.write_text(adapter_files(__version__)[LAUNCHER], encoding="utf-8", newline="\n")
    return path


def release_archive(destination: Path) -> Path:
    """仿照 release.yml 的 git archive，但包含工作區還沒 commit 的改動。"""
    names = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ENGINE_REPO,
                           capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    archive = destination / "seasoningway.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for name in filter(None, names):
            if (ENGINE_REPO / name).is_file():
                bundle.write(ENGINE_REPO / name, f"seasoningway/{name}")
    return archive


def load_launcher(path: Path):
    spec = importlib.util.spec_from_file_location("sw_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LauncherUnitTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.sw = load_launcher(write_launcher(self.root))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(INSTALL_ENV, None)

    def fail_message(self, call) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            call()
        self.assertEqual(stop.exception.code, 1)
        return err.getvalue()

    def test_status_takes_the_newer_of_latest_release_and_engine(self):
        for latest, expected in (("0.6.1", "0.6.1"), ("0.4.9", "0.5.0"), (None, "0.5.0")):
            with self.subTest(latest=latest), mock.patch.object(self.sw, "latest", return_value=latest) as lookup:
                self.assertEqual(self.sw.wanted("status"), RELEASE.format(expected))
                lookup.assert_called_once()

    def test_other_commands_use_engine_without_network(self):
        with mock.patch.object(self.sw, "latest", side_effect=AssertionError("不該連網")):
            self.assertEqual(self.sw.wanted("save"), RELEASE.format("0.5.0"))
            self.assertEqual(self.sw.wanted(None), RELEASE.format("0.5.0"))
            os.environ[INSTALL_ENV] = "/tmp/example.zip"
            self.assertEqual(self.sw.wanted("status"), "/tmp/example.zip")

    def test_latest_reads_tag_from_redirect_and_tolerates_offline(self):
        response = mock.MagicMock()
        response.__enter__.return_value.geturl.return_value = \
            "https://github.com/tsunderink/seasoningway/releases/tag/v0.7.2"
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(self.sw.latest(), "0.7.2")
        response.__enter__.return_value.geturl.return_value = "https://github.com/tsunderink/seasoningway/releases"
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertIsNone(self.sw.latest())
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertIsNone(self.sw.latest())

    def test_unreadable_engine_falls_back_to_installed_engine_or_explains(self):
        (self.root / "seasoningway.toml").write_text("engine = 5\n", encoding="utf-8")
        self.assertIsNone(self.sw.wanted("check"))
        self.assertIn('engine = "X.Y.Z"', self.fail_message(lambda: self.sw.main(["check"])))
        fake_engine(self.root)
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 4)) as run:
            self.assertEqual(self.sw.main(["check"]), 4)
        self.assertEqual(run.call_args.args[0], [str(self.sw.ENGINE), "check"])

    def test_requires_python_313(self):
        with mock.patch.object(sys, "version_info", (3, 12, 0)):
            self.assertIn("需要 Python 3.13 以上", self.fail_message(lambda: self.sw.main(["status"])))

    def test_missing_venv_module_explains_what_to_install(self):
        real = importlib.util.find_spec
        with mock.patch("importlib.util.find_spec", lambda name: None if name == "ensurepip" else real(name)):
            message = self.fail_message(lambda: self.sw.install(RELEASE.format("0.5.0")))
        self.assertIn("python3-venv", message)
        self.assertFalse((self.root / ".venv").exists())

    def test_reinstalls_only_when_the_source_changes(self):
        fake_engine(self.root, RELEASE.format("0.5.0"))
        with mock.patch.object(self.sw, "install") as install, \
                mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)):
            self.sw.main(["save"])
            install.assert_not_called()
            os.environ[INSTALL_ENV] = TEST_SOURCE
            self.sw.main(["save"])
            install.assert_called_once_with(TEST_SOURCE)


class LauncherProcessTest(DataRepoTest):
    def sw(self, *args, cwd=None, **kwargs):
        return self.process([sys.executable, str(self.root / LAUNCHER), *args], cwd=cwd, **kwargs)

    def test_passes_arguments_stdin_and_exit_code_and_enables_hooks(self):
        write_launcher(self.root)
        (self.root / ".githooks").mkdir()
        self.ok(self.git("init", "--initial-branch=main"))
        engine = self.root / ".venv/bin/seasoningway"
        engine.write_text('#!/bin/sh\nprintf "%s|" "$@"\ncat\nexit 3\n', encoding="utf-8")
        result = self.sw("hook", "git", "pre-push", "含 空白", input="stdin 內容", cwd=self.root / ".githooks")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(result.stdout, "hook|git|pre-push|含 空白|stdin 內容")
        self.assertEqual(self.ok(self.git("config", "core.hooksPath")).strip(), ".githooks")

    def test_fresh_workspace_installs_engine_into_venv_and_saves(self):
        """pip 安裝的引擎執行 init，之後只用 sw.py：第一次執行時 .venv/ 還不存在。"""
        for path in sorted((self.root / ".venv").rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() else path.unlink()
        (self.root / ".venv").rmdir()
        self.initialize()
        archive = str(release_archive(self.root.parent))
        self.env[INSTALL_ENV] = archive
        output = self.ok(self.sw("status", timeout=600))
        self.assertIn("目前沒有進行中的旅程", output)
        self.assertNotIn("安裝引擎", output)  # pip 和安裝訊息只寫 stderr
        installed = self.root / ".venv/bin/seasoningway"
        self.assertTrue(installed.is_file())
        self.assertEqual((self.root / ".venv/seasoningway-install.txt").read_text(encoding="utf-8").strip(),
                         archive)
        self.assertEqual(self.ok(self.process([str(installed), "--version"])).strip(), f"seasoningway {__version__}")

        self.write("profile/notes.md", "# 筆記\n")
        self.ok(self.sw("save"))  # commit 時 pre-commit hook 透過 sw.py 執行同一個 .venv
        self.assertEqual(self.ok(self.git("status", "--porcelain")), "")
        self.assertNotIn(".venv", self.ok(self.git("ls-files")))


if __name__ == "__main__":
    unittest.main()
