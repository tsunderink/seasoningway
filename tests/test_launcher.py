"""資料 repo 的啟動器 sw.py：版本選擇、安裝、參數與結束代碼的傳遞。"""
import contextlib
import http.server
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from fixture_project import INSTALL_ENV, TEST_SOURCE, fake_engine, make_symlink
from seasoningway import __version__
from seasoningway.adapters import LAUNCHER, adapter_files
from seasoningway.records import JSONSCHEMA_MISSING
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
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(self.sw.wanted("status"), RELEASE.format(expected))
                lookup.assert_called_once()
                # 查不到時要說：不然 agent 不知道沒升級（2026-11-29 雲端實測）
                self.assertEqual("查不到最新正式版" in err.getvalue(), latest is None)

    def test_other_commands_use_engine_without_network(self):
        with mock.patch.object(self.sw, "latest", side_effect=AssertionError("不該連網")):
            self.assertEqual(self.sw.wanted("save"), RELEASE.format("0.5.0"))
            self.assertEqual(self.sw.wanted(None), RELEASE.format("0.5.0"))
            os.environ[INSTALL_ENV] = "/tmp/example.zip"
            self.assertEqual(self.sw.wanted("status"), "/tmp/example.zip")

    def test_latest_reads_tag_from_first_redirect_and_tolerates_offline(self):
        """只問 Release 檔案的第一次轉址，不查 releases/latest 頁面（有些雲端環境的代理會擋）。"""
        requests = []
        replies = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.command, self.path))
                status, location = replies.get(self.path, (403, None))
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}/owner/repo"
        asset = "/owner/repo/releases/latest/download/seasoningway.zip"
        os.environ["no_proxy"] = "*"
        with mock.patch.object(self.sw, "REPO", base):
            replies[asset] = (302, f"{base}/releases/download/v0.7.2/seasoningway.zip")
            self.assertEqual(self.sw.latest(), "0.7.2")
            self.assertEqual(requests, [("GET", asset)])  # 不跟著轉址
            for reply in ((302, f"{base}/releases"), (200, None), (403, None)):
                with self.subTest(reply=reply):
                    replies[asset] = reply
                    self.assertIsNone(self.sw.latest())
        with mock.patch.object(self.sw, "REPO", "http://127.0.0.1:1/owner/repo"):
            self.assertIsNone(self.sw.latest())  # 連不上

    def test_unreadable_engine_falls_back_to_installed_engine_or_explains(self):
        (self.root / "seasoningway.toml").write_text("engine = 5\n", encoding="utf-8")
        self.assertIsNone(self.sw.wanted("check"))
        self.assertIn('engine = "X.Y.Z"', self.fail_message(lambda: self.sw.main(["check"])))
        fake_engine(self.root)
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 4)) as run:
            self.assertEqual(self.sw.main(["check"]), 4)
        self.assertEqual(run.call_args.args[0], [str(self.sw.ENGINE), "check"])

    def test_without_config_takes_latest_release_or_installed_engine(self):
        """建立資料 repo 前：init、guide、--help 都裝最新正式版；查不到時用已裝的，沒裝就說明。"""
        (self.root / "seasoningway.toml").unlink()
        with mock.patch.object(self.sw, "latest", return_value="0.7.0"):
            for command in ("init", "guide", None):
                self.assertEqual(self.sw.wanted(command), RELEASE.format("0.7.0"))
        with mock.patch.object(self.sw, "latest", return_value=None):
            message = self.fail_message(lambda: self.sw.main(["init"]))
            self.assertIn("找不到 seasoningway.toml，也查不到最新正式版", message)
            self.assertIn("沙箱外執行", message)
            fake_engine(self.root)
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(self.sw.main(["init"]), 0)
            self.assertEqual(run.call_args.args[0], [str(self.sw.ENGINE), "init"])
            run.assert_called_once()  # 沒有重裝

    def test_init_in_installed_repo_points_to_status_without_engine(self):
        out = io.StringIO()
        with mock.patch.object(self.sw, "wanted", side_effect=AssertionError("不該裝引擎")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(self.sw.main(["init"]), 0)
        self.assertIn("已經安裝了 Seasoningway", out.getvalue())
        self.assertIn("python3 sw.py status", out.getvalue())
        self.assertIn("init --here", out.getvalue())
        # seasoningway.toml 壞了：交給引擎說明哪裡壞，不說已安裝
        self.sw.CONFIG.write_text("engine = 1\n", encoding="utf-8")
        with mock.patch.object(self.sw, "wanted", return_value=None), mock.patch.object(self.sw, "ENGINE", self.root / "none"):
            self.assertIn("讀不到 seasoningway.toml 的 engine", self.fail_message(lambda: self.sw.main(["init"])))

    def test_requires_python_313(self):
        with mock.patch.object(sys, "version_info", (3, 12, 0)):
            self.assertIn("需要 Python 3.13 以上", self.fail_message(lambda: self.sw.main(["status"])))

    def test_missing_venv_module_explains_what_to_install(self):
        real = importlib.util.find_spec
        with mock.patch("importlib.util.find_spec", lambda name: None if name == "ensurepip" else real(name)):
            message = self.fail_message(lambda: self.sw.install(RELEASE.format("0.5.0")))
        self.assertIn("python3-venv", message)
        self.assertFalse((self.root / ".venv").exists())

    def existing_venv(self, version="3.13", pip=(0,), ensurepip=1, dangling=False):
        """已有 .venv/ 時 mock subprocess.run：pip 是依序每次 `pip --version` 的結束代碼；dangling 時 .venv 的
        python 是指向不存在檔案的 symlink。回傳呼叫紀錄和 mock。"""
        self.sw.PYTHON.parent.mkdir(parents=True)
        if dangling:
            make_symlink(self, self.sw.PYTHON, self.root / "removed-python")
        else:
            self.sw.PYTHON.touch()
        calls, pip = [], list(pip)

        def checks(args: list[str], label: str) -> None:
            self.assertEqual(args[0], str(self.sw.PYTHON))  # 檢查的是 .venv 的 Python，不是執行 sw.py 的
            calls.append(label)

        def run(args, **kwargs):
            args = [str(arg) for arg in args]
            code, out = 0, ""
            if args[1:3] == ["-m", "venv"]:
                calls.append("venv")
                self.sw.PYTHON.parent.mkdir(parents=True)
                self.sw.PYTHON.touch()
            elif args[1] == "-c":
                checks(args, "version")
                code, out = (1, "") if version is None else (0, version + "\n")
            elif args[1:] == ["-m", "pip", "--version"]:
                checks(args, "pip?")
                code = pip.pop(0)
            elif "ensurepip" in args:
                checks(args, "ensurepip")
                code = ensurepip
            else:
                calls.append(next(word for word in ("uninstall", "install") if word in args))
            return subprocess.CompletedProcess(args, code, out, "")
        return calls, run

    def install_into_existing_venv(self, **venv):
        calls, run = self.existing_venv(**venv)
        with mock.patch("subprocess.run", run), mock.patch("shutil.rmtree", wraps=shutil.rmtree) as rmtree, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.sw.install(RELEASE.format("0.5.0"))
        self.assertEqual(self.sw.MARKER.read_text(encoding="utf-8").strip(), RELEASE.format("0.5.0"))
        self.assertIn(f"{self.sw.VENV.name}/{self.sw.MARKER.name} ", JSONSCHEMA_MISSING)  # 訊息叫人刪的就是這個檔
        return calls, rmtree.call_count, err.getvalue()

    def test_existing_venv_with_pip_installs_directly(self):
        calls, removed, _ = self.install_into_existing_venv()
        self.assertEqual(calls, ["version", "pip?", "uninstall", "install"])
        self.assertEqual(removed, 0)

    def test_existing_venv_without_pip_gets_it_from_ensurepip(self):
        calls, removed, err = self.install_into_existing_venv(pip=(1, 0), ensurepip=0)
        self.assertEqual(calls, ["version", "pip?", "ensurepip", "pip?", "uninstall", "install"])
        self.assertEqual(removed, 0)
        self.assertIn("沒有 pip，補上", err)

    def test_unusable_existing_venv_is_rebuilt(self):
        """別的工具建的 .venv/ 可能沒有 pip 或 Python 太舊：git hooks 會先試它。"""
        for venv, checks, reason in (({"pip": (1, 1)}, ["version", "pip?", "ensurepip", "pip?"], "沒有 pip"),
                                     ({"version": "3.12"}, ["version"], "Python 是 3.12，需要 3.13 以上"),
                                     ({"version": None}, ["version"], "Python 不能執行"),
                                     ({"version": None, "dangling": True}, ["version"], "Python 不能執行")):
            with self.subTest(**venv):
                shutil.rmtree(self.sw.VENV, ignore_errors=True)
                calls, removed, err = self.install_into_existing_venv(**venv)
                self.assertEqual(calls, [*checks, "venv", "uninstall", "install"])
                self.assertEqual(removed, 1)
                self.assertIn(f"重建 .venv/（{reason}）", err)

    def test_rebuild_stops_without_touching_venv(self):
        for case in ("running from .venv", "no venv module"):
            with self.subTest(case=case):
                shutil.rmtree(self.sw.VENV, ignore_errors=True)
                calls, run = self.existing_venv(pip=(1, 1))
                real = importlib.util.find_spec
                with mock.patch("subprocess.run", run), mock.patch("shutil.rmtree") as rmtree, contextlib.ExitStack() as stack:
                    if case == "running from .venv":
                        stack.enter_context(mock.patch.object(sys, "prefix", str(self.sw.VENV)))
                    else:
                        stack.enter_context(mock.patch("importlib.util.find_spec",
                                                       lambda name: None if name == "venv" else real(name)))
                    message = self.fail_message(lambda: self.sw.install(RELEASE.format("0.5.0")))
                rmtree.assert_not_called()
                self.assertEqual(calls, ["version", "pip?", "ensurepip", "pip?"])
                self.assertTrue(self.sw.PYTHON.is_file())
                if case == "running from .venv":
                    self.assertIn(".venv/ 沒有 pip：請用 .venv/ 外的 Python 3.13 以上執行一次 sw.py", message)
                    self.assertIn("請使用者核准在沙箱外執行", message)
                else:
                    self.assertIn("python3-venv", message)
                    self.assertIn("沒有動 .venv/。", message)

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
        # 已經設好就不寫：.git 唯讀時寫入會失敗。git 寫設定是寫鎖檔再換名，有寫就會變
        config = self.root / ".git/config"
        before = config.stat()
        self.assertEqual(self.sw("hook", "git", "pre-push", input="").returncode, 3)
        after = config.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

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
