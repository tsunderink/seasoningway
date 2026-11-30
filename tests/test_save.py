"""用本機 Git repo 驗證保存與同步。"""
import contextlib
import io
import os
import subprocess
import tempfile
import tomllib
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from fixture_project import INSTALL_ENV, TEST_SOURCE, fake_engine, seed_project
from seasoningway import __version__, cli, gitops
from seasoningway.common import LAUNCHER
from seasoningway.config import FORMAT

TODAY = date(2098, 11, 1)
SLUG = "2099-01-example-city"


class SaveTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.directory / "data-repo"
        self.root.mkdir()
        self.origin = self.directory / "origin.git"
        self.peer = self.directory / "peer"
        seed_project(self.root)
        self.ok("new", SLUG, "--currency", "TWD")
        self.git(self.root, "init", "-b", "main")
        self.identity(self.root)
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-m", "初始資料")

    def identity(self, root):
        self.git(root, "config", "user.name", "Test Agent")
        self.git(root, "config", "user.email", "test@example.com")
        self.git(root, "config", "commit.gpgsign", "false")

    def git(self, root, *args):
        result = gitops.run_git(root, *args)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result.stdout.strip()

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args), root=self.root, today=TODAY)
        return code, out.getvalue() + err.getvalue()

    def ok(self, *args):
        status, output = self.invoke(*args)
        self.assertEqual(status, 0, output)
        return output

    def failure(self, *args):
        status, output = self.invoke(*args)
        self.assertEqual(status, 1, output)
        return output

    def write(self, relative, content, root=None):
        path = (root or self.root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")

    def edit_config(self, original, updated):
        path = self.root / "seasoningway.toml"
        text = path.read_text(encoding="utf-8")
        self.assertIn(original, text)
        self.write("seasoningway.toml", text.replace(original, updated))

    def remote(self, mode):
        self.edit_config('# mode = "main"', f'mode = "{mode}"')
        self.git(self.root, "commit", "-am", "設定保存方式")
        self.git(self.directory, "init", "--bare", "-b", "main", str(self.origin))
        self.git(self.root, "remote", "add", "origin", str(self.origin))
        self.git(self.root, "push", "-u", "origin", "main")
        return self.git(self.root, "rev-parse", "HEAD")

    def clone_peer(self):
        self.git(self.directory, "clone", str(self.origin), str(self.peer))
        self.identity(self.peer)

    def peer_save(self, relative, content):
        self.write(relative, content, root=self.peer)
        self.git(self.peer, "add", ".")
        self.git(self.peer, "commit", "-m", "更新遠端資料")
        self.git(self.peer, "push", "origin", "main")
        return self.git(self.peer, "rev-parse", "HEAD")

    def test_invalid_data_blocks_commit_and_save_check_reports_worktree(self):
        head = self.git(self.root, "rev-parse", "HEAD")
        self.write(f"trips/{SLUG}/budget.json", "{")
        self.assertIn("JSON 格式錯誤", self.failure("save"))
        message = self.failure("save", "--check")
        self.assertIn("JSON 格式錯誤", message)
        self.assertIn("有未保存的改動或新檔案", message)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.root, "diff", "--cached", "--name-only"), "")

    def test_untracked_and_staged_files_outside_data_are_rejected(self):
        self.write("misc.md", "# 額外檔案\n")
        self.write("tmp.md", "# 已暫存的額外檔案\n")
        self.git(self.root, "add", "--", "tmp.md")
        message = self.failure("save")
        self.assertIn("資料路徑外有新檔", message)
        self.assertIn("misc.md", message)
        self.assertIn("tmp.md", message)
        self.assertEqual(self.git(self.root, "diff", "--cached", "--name-only"), "tmp.md")

    def test_tracked_output_is_rejected(self):
        self.write("out/index.md", "# 產物\n")
        self.git(self.root, "add", "-f", "--", "out/index.md")
        self.assertIn("out/ 有已追蹤的產物", self.failure("save"))
        self.assertTrue((self.root / "out/index.md").is_file())

    def test_local_saves_changes_and_ignores_render_outputs(self):
        self.edit_config('# mode = "main"', 'mode = "local"')
        self.write(f"trips/{SLUG}/note.md", "# 範例旅程的筆記\n")
        self.write("wishlist.md", "# 想去的地方\n\n- 範例市\n")
        self.ok("render")
        self.ok("save", "-m", "整理範例資料")
        self.ok("save", "--check")
        subject = self.git(self.root, "log", "-1", "--format=%B")
        self.assertIn(SLUG, subject)
        self.assertIn("旅程檔案", subject)
        self.assertIn("整理範例資料", subject)
        self.assertNotIn("out/", self.git(self.root, "ls-files"))

    def test_main_pulls_and_pushes_new_commit(self):
        initial = self.remote("main")
        self.clone_peer()
        remote = self.peer_save("profile/remote.md", "# 遠端新增\n")
        self.write("profile/local.md", "# 本地新增\n")
        self.ok("save")
        head = self.git(self.root, "rev-parse", "HEAD")
        self.assertNotEqual(initial, head)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD^"), remote)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), head)
        self.ok("save", "--check")

    def test_branch_pushes_to_configured_dest_even_with_different_name(self):
        initial = self.remote("branch")
        self.git(self.root, "switch", "-c", "working")
        self.git(self.root, "push", "-u", "origin", "HEAD:refs/heads/review")
        self.write("profile/local.md", "# 分支資料\n")
        self.ok("save")
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), initial)
        self.assertEqual(self.git(self.origin, "rev-parse", "review"), self.git(self.root, "rev-parse", "HEAD"))
        self.ok("save", "--check")

    def refused(self, expected=None):
        """save 找不到同步目標時在 git add 之前停下：沒有 commit、沒有暫存，待保存的檔案留在工作區。"""
        head = self.git(self.root, "rev-parse", "HEAD")
        branch = self.git(self.root, "branch", "--show-current")
        self.write("wishlist.md", "# 想去的地方\n\n- 範例市\n")  # 已追蹤的檔案
        self.write("profile/local.md", "# 待保存\n")  # 新檔案
        output = self.failure("save")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.root, "branch", "--show-current"), branch)
        self.assertEqual(self.git(self.root, "diff", "--cached", "--name-only"), "")
        self.assertEqual(gitops.checked_git(self.root, "status", "--porcelain", "--untracked-files=all"),
                         " M wishlist.md\n?? profile/local.md\n")
        check = self.failure("save", "--check")
        self.assertIn("✗ 有未保存的改動或新檔案", check.splitlines())
        if expected:
            self.assertIn(f"錯誤：{expected}", output.splitlines())
            self.assertIn(f"✗ {expected}", check.splitlines())
        return output, check

    def test_branch_without_upstream_is_refused(self):
        initial = self.remote("branch")
        self.git(self.root, "switch", "--no-track", "-c", "working")  # branch.autoSetupMerge 可能讓新分支帶上 upstream
        self.refused("working 還沒有 upstream：請先設定這個分支的 upstream")
        self.assertEqual(self.git(self.origin, "for-each-ref", "--format=%(refname) %(objectname)"),
                         f"refs/heads/main {initial}")

    def test_branch_with_local_upstream_is_refused(self):
        initial = self.remote("branch")
        self.git(self.root, "switch", "--no-track", "-c", "working")
        self.git(self.root, "branch", "-u", "main")  # 或 branch.autoSetupMerge = always：push 到 . 只更新本機
        main = self.git(self.root, "rev-parse", "main")
        status = self.ok("status")  # 開場只提醒，不同步
        self.assertIn("working 的 upstream 是本機分支 main，保存不會推到遠端", status)
        self.refused("working 的 upstream 是本機分支 main，保存不會推到遠端：把 upstream 改成遠端的分支（git branch -u <遠端>/<分支>）")
        self.assertEqual(self.git(self.root, "rev-parse", "main"), main)
        self.assertEqual(self.git(self.origin, "for-each-ref", "--format=%(refname) %(objectname)"),
                         f"refs/heads/main {initial}")

    def test_branch_on_detached_head_is_refused(self):
        initial = self.remote("branch")
        self.git(self.root, "switch", "--detach")
        self.refused("git.mode = branch：目前是 detached HEAD，請先切到要保存的分支")
        self.assertEqual(self.git(self.origin, "for-each-ref", "--format=%(refname) %(objectname)"),
                         f"refs/heads/main {initial}")

    def test_main_off_main_is_refused(self):
        initial = self.remote("main")
        self.git(self.root, "switch", "-c", "side")
        self.refused("git.mode = main：請先切到 main")
        self.assertEqual(self.git(self.origin, "for-each-ref", "--format=%(refname) %(objectname)"),
                         f"refs/heads/main {initial}")

    def test_main_without_origin_is_refused(self):
        self.edit_config('# mode = "main"', 'mode = "main"')
        self.git(self.root, "commit", "-am", "設定保存方式")
        output, check = self.refused()
        # 冒號後是 git 的原文，不固定字句；只確認是 git remote 失敗，且 save --check 報同一行
        prefix = "錯誤：git remote 失敗："
        reasons = [line for line in output.splitlines() if line.startswith(prefix)]
        self.assertEqual(len(reasons), 1, output)
        self.assertIn("✗ " + reasons[0].removeprefix("錯誤："), check.splitlines())

    def test_main_keeps_unpushed_merge(self):
        self.remote("main")
        self.clone_peer()
        self.peer_save("profile/remote.md", "# 遠端新增\n")
        self.git(self.root, "switch", "-c", "side")
        self.write("profile/side.md", "# 支線新增\n")
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-m", "支線資料")
        self.git(self.root, "switch", "main")
        self.git(self.root, "merge", "--no-ff", "--no-edit", "side")
        merge = self.git(self.root, "rev-parse", "HEAD")
        self.ok("save")
        self.git(self.origin, "merge-base", "--is-ancestor", merge, "main")
        self.assertEqual(len(self.git(self.origin, "rev-list", "--merges", "main").splitlines()), 2)

    def test_rebase_conflict_can_resume_after_resolution(self):
        self.remote("main")
        self.clone_peer()
        relative = "profile/preferences.md"
        remote = self.peer_save(relative, "# 遠端偏好\n")
        self.write(relative, "# 本地偏好\n")
        message = self.failure("save")
        self.assertIn("rebase 尚未完成", message)
        self.assertIn(relative, message)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), remote)
        self.assertIn("合併衝突", self.failure("save", "--check"))
        self.write(relative, "# 整合兩邊的偏好\n")
        self.ok("save")
        self.ok("save", "--check")
        self.assertEqual(self.git(self.origin, "show", f"main:{relative}"), "# 整合兩邊的偏好")
        self.assertFalse(gitops.git_path(self.root, "seasoningway-sync").exists())

    def test_push_retries_network_errors_and_leaves_commit_for_next_save(self):
        initial = self.remote("main")
        self.write("profile/local.md", "# 連線中斷時先保存\n")
        real = gitops.run_git

        def failing_push(root, *args):
            if args[0] == "push":
                return subprocess.CompletedProcess(args, 1, "", "fatal: Could not resolve host: example.invalid")
            return real(root, *args)

        with mock.patch.object(gitops, "run_git", side_effect=failing_push) as git, mock.patch.object(gitops, "time") as clock:
            # 只換掉 gitops 的 time：subprocess 等子程序結束時也會呼叫 time.sleep，全域替換會把那些也算進來。
            self.assertIn("Could not resolve host", self.failure("save"))
        self.assertEqual([call.args[0] for call in clock.sleep.call_args_list], [1, 2, 4, 8])
        self.assertEqual(sum(call.args[1] == "push" for call in git.call_args_list), 5)
        self.assertIn("還沒推到 origin/main", self.failure("save", "--check"))
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), initial)
        self.ok("save")
        self.ok("save", "--check")

    def test_version_mismatch_warns_in_status_and_blocks_save(self):
        self.edit_config(f'engine = "{__version__}"', 'engine = "8.1.0"')
        self.assertIn("指定引擎 8.1.0", self.ok("status"))
        self.assertIn("指定引擎 8.1.0", self.failure("save"))
        self.assertIn("指定引擎 8.1.0", self.failure("save", "--check"))
        self.assertEqual(self.git(self.root, "diff", "--cached", "--name-only"), "")

    def test_status_fast_forwards_a_clean_worktree_and_enables_hooks(self):
        initial = self.remote("main")
        self.clone_peer()
        remote = self.peer_save("profile/remote.md", "# 最新資料\n")
        (self.root / ".githooks").mkdir()
        self.write("profile/local.md", "# 未保存的資料\n")
        self.assertIn("工作區有未保存的改動", self.ok("status"))
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), initial)
        (self.root / "profile/local.md").unlink()
        output = self.ok("status")
        self.assertIn(SLUG, output)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), remote)
        self.assertEqual(self.git(self.root, "config", "core.hooksPath"), ".githooks")

    def pin_old_engine(self):
        self.edit_config(f'engine = "{__version__}"', 'engine = "0.0.1"')
        self.edit_config(f"format = {FORMAT}", f"format = {FORMAT - 1}")
        self.git(self.root, "commit", "-am", "指定舊引擎")
        self.git(self.root, "push", "origin", "main")

    def test_status_auto_upgrades_to_newer_released_engine_and_saves(self):
        self.remote("main")
        self.pin_old_engine()
        fake_engine(self.root)  # 升級寫出的 pre-commit hook 經 sw.py 執行測試中的引擎，不連網
        with (mock.patch("seasoningway.status.editable_install", return_value=False),
              mock.patch.dict(os.environ, {INSTALL_ENV: TEST_SOURCE})):
            output = self.ok("status")
        self.assertIn(f"已自動把資料 repo 從引擎 0.0.1 升級到 {__version__} 並保存", output)
        self.assertNotIn("指定引擎", output)
        config = tomllib.loads((self.root / "seasoningway.toml").read_text(encoding="utf-8"))
        self.assertEqual((config["engine"], config["format"]), (__version__, FORMAT))
        self.assertIn(f"uses: tsunderink/seasoningway@v{__version__}",
                      (self.root / ".github/workflows/check.yml").read_text(encoding="utf-8"))
        self.assertEqual(self.git(self.root, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), self.git(self.root, "rev-parse", "HEAD"))
        self.assertIn(f"升級引擎到 {__version__}", self.git(self.root, "log", "-1", "--format=%B"))
        with mock.patch("seasoningway.status.editable_install", return_value=False):
            self.assertNotIn("自動", self.ok("status"))  # 已是最新，不再升級

    def test_status_skips_auto_upgrade_for_dev_install_or_dirty_worktree(self):
        self.remote("main")
        self.pin_old_engine()
        head = self.git(self.root, "rev-parse", "HEAD")
        with mock.patch("seasoningway.status.editable_install", return_value=True):
            self.assertIn("指定引擎 0.0.1", self.failure("status"))  # 格式還是舊的
        self.write("profile/local.md", "# 未保存的資料\n")
        with mock.patch("seasoningway.status.editable_install", return_value=False):
            output = self.failure("status")
        self.assertIn(f"還沒自動升級到引擎 {__version__}：工作區有未保存的改動", output)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.assertIn('engine = "0.0.1"', (self.root / "seasoningway.toml").read_text(encoding="utf-8"))

    def test_status_reports_non_utf8_custom_adapter_instead_of_stopping(self):
        self.remote("main")
        self.pin_old_engine()
        custom = "自訂規則\n".encode("big5")
        self.assertRaises(UnicodeDecodeError, custom.decode, "utf-8")
        (self.root / "AGENTS.md").write_bytes(custom)
        self.git(self.root, "add", "AGENTS.md")
        self.git(self.root, "commit", "-m", "自訂規則")
        self.git(self.root, "push", "origin", "main")
        head = self.git(self.root, "rev-parse", "HEAD")
        with mock.patch("seasoningway.status.editable_install", return_value=False):
            _, output = self.invoke("status")
        self.assertIn(f"自動升級到引擎 {__version__} 沒有完成：AGENTS.md：已有自訂檔案，請先備份並把個人規則移到 profile/",
                      output)
        self.assertNotIn("codec", output)
        self.assertIn(SLUG, output)  # 照常列出旅程
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), custom)
        self.assertEqual(self.git(self.root, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)

    def without_identity(self):
        """模擬沒有設定 Git 作者的電腦（例如 CI）：不讀全域設定、不從主機名稱猜。"""
        empty = self.directory / "empty.gitconfig"
        empty.touch()
        self.enterContext(mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(empty), "GIT_CONFIG_NOSYSTEM": "1"}))
        for name in [name for name in os.environ if name.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")) or name == "EMAIL"]:
            del os.environ[name]
        self.git(self.root, "config", "--unset", "user.name")
        self.git(self.root, "config", "--unset", "user.email")
        self.git(self.root, "config", "user.useConfigOnly", "true")

    def test_save_stops_before_touching_git_without_identity(self):
        self.remote("main")
        self.clone_peer()
        remote = self.peer_save("profile/remote.md", "# 最新資料\n")
        head = self.git(self.root, "rev-parse", "HEAD")
        tracking = self.git(self.root, "rev-parse", "origin/main")
        self.without_identity()
        self.assertIn("Git 沒有設定作者", self.failure("save"))  # 工作區乾淨也不 fetch、pull
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.root, "rev-parse", "origin/main"), tracking)

        self.write("profile/local.md", "# 待保存\n")
        output = self.failure("save")
        self.assertIn("Git 沒有設定作者", output)
        self.assertIn("不要自行填入", output)
        self.assertEqual(self.git(self.root, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.assertIn("Git 沒有設定作者", self.failure("save", "--check"))
        self.assertIn("Git 沒有設定作者", self.ok("status"))

        self.identity(self.root)
        self.ok("save")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD~1"), remote)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), self.git(self.root, "rev-parse", "HEAD"))
        self.assertNotIn("Git 沒有設定作者", self.ok("status"))

    def test_status_does_not_auto_upgrade_without_git_identity(self):
        self.remote("main")
        self.pin_old_engine()
        head = self.git(self.root, "rev-parse", "HEAD")
        self.without_identity()
        with mock.patch("seasoningway.status.editable_install", return_value=False):
            _, output = self.invoke("status")
        self.assertIn(f"還沒自動升級到引擎 {__version__}：Git 沒有設定作者", output)
        self.assertEqual(self.git(self.root, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)

    def old_repo(self) -> str:
        """0.4.x 的資料 repo 照 README 下載了 sw.py，sw.py 建了 .venv/：兩者都未追蹤，engine 是舊版。"""
        self.root = self.directory / "old-repo"
        self.root.mkdir()
        self.git(self.root, "init", "-b", "main")
        self.identity(self.root)
        self.ok("init", "--here")
        launcher = (self.root / LAUNCHER).read_text(encoding="utf-8")
        self.edit_config('# mode = "main"', 'mode = "main"')
        bypass = ("-c", "core.hooksPath=.git/hooks")  # 0.4.x 的 hooks 不經 sw.py，這裡不測
        self.git(self.root, "add", ".")
        self.git(self.root, *bypass, "commit", "-qm", "升級後的樣子")
        self.git(self.root, "rm", "-q", "--cached", LAUNCHER)
        ignore = (self.root / ".gitignore").read_text(encoding="utf-8")
        self.write(".gitignore", ignore.replace("/.venv/\n", ""))
        self.edit_config(f'engine = "{__version__}"', 'engine = "0.4.1"')
        self.git(self.root, *bypass, "commit", "-qam", "0.4.x 的資料 repo")
        self.git(self.directory, "init", "--bare", "-b", "main", str(self.origin))
        self.git(self.root, "remote", "add", "origin", str(self.origin))
        self.git(self.root, *bypass, "push", "-u", "origin", "main")
        self.assertEqual((self.root / LAUNCHER).read_text(encoding="utf-8"), launcher)  # 照 README 下載的
        fake_engine(self.root)  # 也是 .venv/ 底下的未追蹤檔
        self.enterContext(mock.patch("seasoningway.status.editable_install", return_value=False))
        self.enterContext(mock.patch.dict(os.environ, {INSTALL_ENV: TEST_SOURCE}))
        return launcher

    def assert_saved_with_launcher(self):
        self.assertEqual(self.git(self.root, "ls-files", LAUNCHER), LAUNCHER)
        self.assertEqual(self.git(self.root, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), self.git(self.root, "rev-parse", "HEAD"))

    def test_old_repo_upgrades_with_downloaded_launcher_and_venv(self):
        launcher = self.old_repo()
        head = self.git(self.root, "rev-parse", "HEAD")
        self.write(LAUNCHER, launcher + "# 改過\n")
        self.assertIn(f"還沒自動升級到引擎 {__version__}：工作區有未保存的改動", self.ok("status"))  # 不是範本就不略過
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), head)
        self.write(LAUNCHER, launcher)
        moved = self.origin.rename(self.directory / "offline.git")
        self.assertIn(f"還沒自動升級到引擎 {__version__}：git fetch 失敗", self.ok("status"))
        self.assertEqual((self.root / LAUNCHER).read_text(encoding="utf-8"), launcher)
        moved.rename(self.origin)
        output = self.ok("status")
        self.assertIn(f"已自動把資料 repo 從引擎 0.4.1 升級到 {__version__} 並保存", output)
        self.assertEqual((self.root / LAUNCHER).read_text(encoding="utf-8"), launcher)
        self.assertIn("/.venv/", (self.root / ".gitignore").read_text(encoding="utf-8").splitlines())
        self.assert_saved_with_launcher()

    def test_old_repo_fast_forwards_when_remote_already_tracks_launcher(self):
        """另一台電腦已經升級並 push：未追蹤的 sw.py 會擋住 pull，先刪掉再快轉。"""
        self.old_repo()
        self.clone_peer()
        self.git(self.peer, "revert", "--no-edit", "HEAD")  # 還原成升級後的樣子：追蹤 sw.py、忽略 .venv/
        self.git(self.peer, "push", "origin", "main")
        launcher = (self.root / LAUNCHER).read_text(encoding="utf-8")
        self.git(self.root, "-c", "core.hooksPath=.git/hooks", "commit", "-q", "--allow-empty", "-m", "分岔")
        self.assertIn(f"還沒自動升級到引擎 {__version__}：git merge 失敗", self.ok("status"))
        self.assertEqual((self.root / LAUNCHER).read_text(encoding="utf-8"), launcher)  # 快轉前移開的要放回去
        self.git(self.root, "reset", "-q", "--hard", "HEAD~1")
        output = self.ok("status")
        self.assertNotIn("自動", output)
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), self.git(self.peer, "rev-parse", "HEAD"))
        self.assert_saved_with_launcher()

    def test_status_and_save_do_not_rewrite_enabled_hooks_path(self):
        """.git 唯讀時（例如沙箱）寫設定會失敗。git 寫設定是寫鎖檔再換名，有寫就會換 inode 和修改時間。"""
        self.remote("main")
        (self.root / ".githooks").mkdir()
        self.ok("status")
        config = gitops.git_path(self.root, "config")
        before = config.stat()
        self.ok("status")
        self.ok("save")
        after = config.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.git(self.root, "config", "--unset", "core.hooksPath")
        self.ok("status")
        self.assertEqual(self.git(self.root, "config", "core.hooksPath"), ".githooks")

    def test_save_check_keeps_index_and_refs(self):
        self.remote("main")
        self.write("profile/local.md", "# 待保存\n")
        before = self.git(self.root, "rev-parse", "HEAD")
        index = gitops.git_path(self.root, "index")
        contents = index.read_bytes()
        self.failure("save", "--check")
        self.assertEqual(self.git(self.root, "rev-parse", "HEAD"), before)
        self.assertEqual(index.read_bytes(), contents)


if __name__ == "__main__":
    unittest.main()
