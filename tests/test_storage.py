"""旅程資料存在 Claude Code project 資料夾（storage.py、init --project、sessions/* 併回、資料夾的 sw.py）。"""
import contextlib
import io
import os
import subprocess
import sys
import tomllib
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from fixture_project import FOLDER_ENV, INSTALL_ENV, TEST_SOURCE, fake_engine
from seasoningway import __version__, adapters, storage
from seasoningway.adapters import LAUNCHER, adapter_files
from seasoningway.status import prune_sessions
from test_adapters import DataRepoTest
from test_launcher import load_launcher


class ProjectFolderBase(DataRepoTest):
    def setUp(self):
        super().setUp()
        base = self.root.parent
        self.folder = base / "project-files"
        self.home = base / "home"
        self.home.mkdir()
        self.env.update({FOLDER_ENV: str(self.folder), "HOME": str(self.home)})
        # 直接呼叫引擎函式的測試，git hooks 也要用測試中的引擎
        self.enterContext(mock.patch.dict("os.environ", {FOLDER_ENV: str(self.folder), "HOME": str(self.home),
                                                         INSTALL_ENV: TEST_SOURCE,
                                                         **{key: value for key, value in self.env.items()
                                                            if key.startswith("GIT_")}}))
        self.bare = self.folder / "seasoningway/data.git"
        self.clone = self.home / "seasoningway-data"

    def create_project(self):
        self.folder.mkdir(exist_ok=True)
        fake_engine(self.clone)  # clone 裡的 git hooks 透過 sw.py 執行測試中的引擎
        return self.ok(self.cli("init", "--project"))

    def second_clone(self, name="other"):
        clone = self.root.parent / name
        self.ok(self.git("clone", "--quiet", str(self.bare), str(clone)))
        self.ok(self.git("config", "core.hooksPath", ".githooks", cwd=clone))
        fake_engine(clone)
        return clone

    def edit(self, clone, name, text):
        path = clone / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def remote(self, *args):
        return self.ok(self.git(f"--git-dir={self.bare}", *args))

    def on_main(self, clone, *names):
        files = self.remote("ls-tree", "-r", "--name-only", "main").split()
        for name in names:
            self.assertIn(name, files)


class ProjectFolderTest(ProjectFolderBase):
    def test_init_shows_the_installer_and_creates_nothing_until_chosen(self):
        output = self.ok(self.cli("init"))  # 沒有 project：只有 GitHub repository 與不安裝
        self.assertIn("問題：「要不要安裝 Seasoningway？」", output)  # 先問要不要安裝，再問位置
        self.assertIn("「安裝」，說明「接著選擇安裝位置。」：發第二張卡", output)
        self.assertIn("問題：「要把 Seasoningway 安裝至哪裡？」", output)
        self.assertIn("「GitHub repository」，說明", output)
        self.assertIn("第一個選項是推薦的", output)
        self.assertIn("「取消安裝」", output)
        self.assertIn("產品名寫 Seasoningway", output)  # 給使用者看的字眼
        self.assertIn("init --repo <網址>。", output)
        self.assertIn("「不安裝」", output)
        self.assertIn("不要提議改用其他方式規劃", output)  # 不安裝＝不規劃
        self.assertIn("當作重新安裝", output)
        self.assertNotIn("project 資料夾", output)  # 沒有 project 時不提 project 資料夾的舊資料
        self.assertIn("舊資料留在哪裡（他的 GitHub repository）", output)
        self.assertFalse((self.root / "seasoningway.toml").exists())
        for args, message in ((("init", "--repo", ""), "--repo 要接 repo 網址"),
                              (("--root", str(self.root), "init", "--repo", "https://example.invalid/a/b.git"),
                               "不能和 --root 一起用")):
            result = self.cli(*args)
            self.assertEqual(result.returncode, 1)
            self.assertIn(message, result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

        self.folder.mkdir()
        output = self.ok(self.cli("init"))  # project 裡：預設安裝在 project 資料夾
        self.assertIn("「Project」，說明「旅程相關資料將會存在 Project 的內建資料夾呢。」", output)
        self.assertIn("init --project --preview", output)
        self.assertIn("init --repo <網址> --preview", output)
        self.assertIn("顯示同一張卡、附帶訊息照抄，不另發新卡", output)
        self.assertIn("把使用者的選擇轉回這個 thread", output)
        self.assertNotIn("不加", output)
        self.assertIn("重新發第二張卡", output)
        self.assertFalse((self.folder / "seasoningway").exists())
        self.assertFalse((self.root / "seasoningway.toml").exists())

        self.create_project()
        result = self.cli("init")
        self.assertEqual(result.returncode, 1)
        self.assertIn("已有旅程資料", result.stderr)
        # 已有 data.git 的路徑沒經過前兩張卡：換位置時要用的第二張卡和發卡規則都附上
        self.assertIn(storage.where_card(True, installed=True), result.stderr)
        self.assertIn("「維持原位置」", result.stderr)  # 已經安裝好：不換位置是照常規劃，不是取消安裝
        self.assertNotIn("取消安裝", result.stderr)
        self.assertIn(storage.CARD_RULES, result.stderr)
        self.assertIn(storage.RELAY, result.stderr)

    def test_card_numbers(self):
        self.assertTrue(storage.card(9, "訊息", "問題", []).startswith("第九張卡"))
        for n in (0, 10):
            with self.assertRaises(ValueError):
                storage.card(n, "訊息", "問題", [])

    def test_init_preview_prints_the_paste_steps_and_creates_nothing(self):
        self.folder.mkdir()
        output = self.ok(self.cli("init", "--project", "--preview"))
        self.assertIn("問題：「要在 Project 使用 Seasoningway，得在 Project instructions 裡加一段指示。你同意嗎？」", output)  # 第三張卡
        self.assertIn("附帶訊息：「安裝前還有最後一步。」", output)
        self.assertIn("「同意」，說明「把該段指示加進 Project instructions，完成安裝。」", output)
        self.assertIn("「不同意，重新選擇安裝位置」", output)
        self.assertIn("先把下面的原文傳給主對話", output)  # 卡片比原文先到時主對話沒有原文
        self.assertIn("也不提議不安裝時改用其他方式規劃", output)
        self.assertIn("等修改工具回傳結果後才回覆", output)  # 主對話沒拿到結果就回報完成
        self.assertIn("只說「完成」而沒有貼出那一行時", output)
        self.assertIn("不要叫他去 Project settings", output)  # 手機版沒有這個欄位
        self.assertIn("沒有主對話可以轉交時", output)
        self.assertIn(storage.CARD_RULES, output)  # 直接跑 --preview 的 agent 沒看過前兩張卡的規則
        self.assertIn(storage.RELAY, output)
        self.assertIn("第二張卡的規格（重新發時用）：\n" + storage.where_card(True), output)
        self.assertIn("補上後沿用已建立的資料", output)
        self.assertIn("「幫我把下面這段加進 Project instructions：」", output)  # 寫入被擋時的備案
        self.assertIn(f"python3 {self.folder.as_posix()}/seasoningway/sw.py status`", output)  # 確認用的文字
        self.assertIn("主對話請你先繼續也一樣等", output)
        self.assertIn("重新發第二張卡", output)
        self.assertIn("舊資料留在哪裡", output)
        self.assertIn("由 Seasoningway 管理", output)  # project 指示原文
        self.assertNotIn("我的偏好", output)  # 主對話代加含轉達規則的指示會被擋
        self.assertFalse((self.folder / "seasoningway").exists())
        self.assertFalse(self.clone.exists())

        remote = self.root.parent / "my-trips.git"
        self.ok(self.git("init", "--bare", "--initial-branch=main", str(remote)))
        output = self.ok(self.cli("init", "--repo", str(remote), "--preview"))
        self.assertIn(f"git clone {remote} ~/my-trips", output)
        self.assertIn(f"init --repo {remote}", output)
        self.assertFalse((self.home / "my-trips").exists())
        result = self.cli("init", "--repo", str(self.root.parent / "missing.git"), "--preview")
        self.assertEqual(result.returncode, 1)
        self.assertIn("重新發第二張卡", result.stderr)
        self.assertEqual(self.cli("init", "--preview").returncode, 1)
        result = self.cli("init", "--repo=--upload-pack=touch x", "--preview")
        self.assertEqual(result.returncode, 1)
        self.assertIn("不是 repo 網址", result.stderr)

    def repo_init(self, remote, *extra):
        dest = self.home / remote.name.removesuffix(".git")
        fake_engine(dest)
        return dest, self.cli("init", "--repo", str(remote), *extra)

    def test_init_repo_clones_the_users_repo_and_pushes_the_first_commit(self):
        self.folder.mkdir()
        remote = self.root.parent / "my-trips.git"
        self.ok(self.git("init", "--bare", "--initial-branch=main", str(remote)))
        dest, result = self.repo_init(remote)
        output = self.ok(result)
        self.assertIn("安裝完成", output)
        cfg = tomllib.loads((dest / "seasoningway.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["git"]["mode"], "main")
        self.assertEqual(self.git("rev-parse", "main", cwd=dest).stdout,
                         self.git("--git-dir", str(remote), "rev-parse", "main").stdout)
        self.assertFalse((self.folder / "seasoningway").exists())
        output = self.ok(self.cli("init", "--repo", str(remote)))  # 同一個容器裡換回這個 repo：沿用 clone
        self.assertIn("已有旅程資料", output)
        self.assertTrue((dest / "seasoningway.toml").is_file())
        relative = os.path.relpath(remote, self.root)  # 相對路徑照目前目錄解讀，不是 clone 裡
        self.assertIn(f"init --repo {remote.as_posix()}", self.ok(self.cli("init", "--repo", relative, "--preview")))

    def test_init_repo_that_cannot_be_read_goes_back_to_the_installer(self):
        dest, result = self.repo_init(self.root.parent / "missing.git")
        self.assertEqual(result.returncode, 1)
        self.assertIn("重新發第二張卡", result.stderr)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), [".venv"])
        result = self.cli("init", "--repo", "https://user:secret@example.com/trips.git")
        self.assertEqual(result.returncode, 1)
        self.assertIn("token", result.stderr)
        result = self.cli("init", "--repo", "https://github.com/me/trips/tree/main")
        self.assertEqual(result.returncode, 1)
        self.assertIn("網頁網址", result.stderr)
        dest, result = self.repo_init(self.root.parent / "issues")  # repo 名稱剛好是 issues 不算網頁網址
        self.assertNotIn("網頁網址", result.stderr)

    def test_init_repo_with_branches_but_no_default_goes_back_to_the_installer(self):
        remote = self.root.parent / "odd.git"
        self.ok(self.git("init", "--bare", "--initial-branch=main", str(remote)))
        self.ok(self.git("init", "--initial-branch=trunk", "seed", cwd=self.root.parent))
        seed = self.root.parent / "seed"
        (seed / "README.md").write_text("x\n", encoding="utf-8")
        self.ok(self.git("add", "README.md", cwd=seed))
        self.ok(self.git("commit", "-qm", "seed", cwd=seed))
        self.ok(self.git("push", "-q", str(remote), "trunk", cwd=seed))  # HEAD 仍指向不存在的 main
        dest, result = self.repo_init(remote)
        self.assertEqual(result.returncode, 1)
        self.assertIn("預設分支", result.stderr)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), [".venv"])

    def test_init_repo_reports_a_failed_branch_listing(self):
        remote = self.root.parent / "unborn.git"
        self.ok(self.git("init", "--bare", "--initial-branch=main", str(remote)))  # HEAD 指向還沒有的 main：沒有 symref
        real = adapters.run_git

        def run_git(root, *args, **kwargs):
            if args[:2] == ("ls-remote", "--heads"):
                return subprocess.CompletedProcess(args, 128, "", "fatal: 連線中斷")
            return real(root, *args, **kwargs)
        fake_engine(self.home / "unborn")
        with mock.patch.object(adapters, "run_git", side_effect=run_git), self.assertRaises(adapters.Problem) as caught:
            adapters.init_repo(str(remote), date.today())
        self.assertIn("的分支（fatal: 連線中斷）", str(caught.exception))
        self.assertEqual([p.name for p in (self.home / "unborn").iterdir()], [".venv"])

    def test_init_in_a_project_with_an_origin_repo_asks_which_and_here_stays_local(self):
        self.folder.mkdir()
        self.ok(self.git("init", "--initial-branch=main"))
        self.ok(self.git("remote", "add", "origin", str(self.root.parent / "elsewhere.git")))
        result = self.cli("init")
        self.assertEqual(result.returncode, 1)
        self.assertIn("init --project --preview", result.stderr)
        self.assertIn("init --here", result.stderr)
        self.assertFalse((self.folder / "seasoningway").exists())
        self.ok(self.cli("init", "--here"))
        self.assertTrue((self.root / "seasoningway.toml").is_file())
        self.assertFalse((self.folder / "seasoningway").exists())

    def test_init_project_stops_when_another_conversation_created_data_first(self):
        self.folder.mkdir()
        fake_engine(self.clone)
        real = Path.rename

        def rename(path, target):  # 改名前另一個對話已建好 data.git
            Path(target).mkdir(parents=True)
            (Path(target) / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            return real(path, target)

        from seasoningway import cli
        with mock.patch.object(Path, "rename", rename):
            self.assertEqual(cli.main(["init", "--project"]), 1)
        shared = self.folder / "seasoningway"
        self.assertEqual([p.name for p in shared.iterdir() if p.name.startswith(".")], [])
        self.assertTrue((shared / "data.git" / "HEAD").is_file())  # 對方建好的 data.git 不刪
        self.assertEqual(sorted(p.name for p in self.clone.iterdir()), [".venv"])
        trusted = subprocess.run(["git", "config", "--global", "--get-all", "safe.directory"],
                                 capture_output=True, text=True).stdout
        self.assertNotIn("/.data.git-", trusted)

    def test_init_in_a_repo_with_origin_outside_a_project_keeps_the_github_route(self):
        self.ok(self.git("init", "--initial-branch=main"))
        self.ok(self.git("remote", "add", "origin", str(self.root.parent / "remote.git")))
        self.ok(self.cli("init"))
        self.assertTrue((self.root / "seasoningway.toml").is_file())
        cfg = tomllib.loads((self.root / "seasoningway.toml").read_text(encoding="utf-8"))
        self.assertNotIn("mode", cfg["git"])

    def test_init_project_creates_shared_repo_clone_and_first_save(self):
        umask = os.umask(0o022)  # 固定 umask：環境是 077 時也驗得出 data.git 誤建成 0700
        self.addCleanup(os.umask, umask)
        output = self.create_project()
        self.assertIn("第 5 步", output)
        self.assertIn("安裝完成", output)
        self.assertIn("可略過，不影響安裝", output)
        self.assertIn(f"python3 {self.folder.as_posix()}/seasoningway/sw.py status", output)
        self.assertEqual(self.remote("symbolic-ref", "HEAD").strip(), "refs/heads/main")
        self.assertEqual(self.remote("config", "core.logAllRefUpdates").strip(), "true")
        self.assertEqual((self.folder / "seasoningway" / "data.git").stat().st_mode & 0o777, 0o755)
        self.assertEqual(self.remote("config", "gc.auto").strip(), "0")
        self.assertEqual(self.ok(self.git("remote", "get-url", "origin", cwd=self.clone)).strip(),
                         self.bare.as_posix())
        cfg = tomllib.loads((self.clone / "seasoningway.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["git"]["mode"], "main")
        self.assertEqual((self.folder / "seasoningway/sw.py").read_text(encoding="utf-8"),
                         adapter_files(__version__)[LAUNCHER])
        self.assertIn(self.bare.as_posix(), (self.home / ".gitconfig").read_text(encoding="utf-8"))
        self.on_main(self.clone, "AGENTS.md", "seasoningway.toml")
        session = self.ok(self.git("config", "seasoningway.session", cwd=self.clone)).strip()
        self.assertEqual(self.remote("rev-parse", "main"), self.remote("rev-parse", f"sessions/{session}"))
        self.assertEqual(self.ok(self.git("status", "--porcelain", cwd=self.clone)), "")

        result = self.cli("init", "--project")
        self.assertEqual(result.returncode, 1)
        self.assertIn("已有旅程資料", result.stderr)
        self.assertIn("已有旅程資料", self.cli("init").stderr)
        self.assertIn(f"舊資料留在 {self.bare}", self.cli("init").stderr)  # 換到 repo＝重新安裝
        remote = self.root.parent / "my-trips.git"
        self.ok(self.git("init", "--bare", "--initial-branch=main", str(remote)))
        output = self.ok(self.cli("init", "--repo", str(remote), "--preview"))
        self.assertIn(f"已有旅程資料（{self.bare}）", output)
        self.assertIn("這份是舊資料、不要用", self.cli("init").stderr)  # 換到 repo 後不回舊資料
        output = self.ok(self.cli("init", "--project", "--preview"))  # 換回 project 資料夾：沿用舊資料
        self.assertIn("剛裝好就直接用", output)
        self.assertIn("沿用那份資料", output)
        self.assertIn(f"確認了才執行 python3 {self.folder.as_posix()}/seasoningway/sw.py status，安裝完成", output)

    def test_concurrent_saves_keep_both_commits(self):
        self.create_project()
        other = self.second_clone()
        self.edit(self.clone, "profile/a.md", "甲\n")
        self.ok(self.cli("save", cwd=self.clone))
        self.edit(other, "profile/b.md", "乙\n")
        self.ok(self.cli("save", cwd=other))  # 先 pull 再 push：一般的先後保存
        self.on_main(other, "profile/a.md", "profile/b.md")

        # 模擬資料夾後寫者勝：另一個對話同時 push，main 被蓋回沒有 c.md 的版本
        before = self.remote("rev-parse", "main").strip()
        self.edit(self.clone, "profile/c.md", "丙\n")
        self.ok(self.cli("save", cwd=self.clone))
        self.remote("update-ref", "refs/heads/main", before)
        files = self.remote("ls-tree", "-r", "--name-only", "main").split()
        self.assertNotIn("profile/c.md", files)

        self.assertIn("已保存", self.ok(self.cli("status", cwd=other)))  # 開場就併回 sessions/*
        self.on_main(other, "profile/c.md")
        self.assertEqual(self.ok(self.git("status", "--porcelain", cwd=other)), "")
        # 被蓋掉的一方照常保存：它已推送的 commit 不會被 rebase 改寫
        self.edit(self.clone, "profile/d.md", "丁\n")
        self.ok(self.cli("save", cwd=self.clone))
        self.on_main(self.clone, "profile/a.md", "profile/b.md", "profile/c.md", "profile/d.md")
        self.ok(self.cli("save", "--check", cwd=self.clone))

    def test_lost_commit_returns_on_next_save_of_the_overwriting_clone(self):
        self.create_project()
        other = self.second_clone()
        before = self.remote("rev-parse", "main").strip()
        self.edit(self.clone, "profile/a.md", "甲\n")
        self.ok(self.cli("save", cwd=self.clone))
        self.remote("update-ref", "refs/heads/main", before)
        self.edit(other, "profile/b.md", "乙\n")
        self.ok(self.cli("save", cwd=other))
        self.on_main(other, "profile/a.md", "profile/b.md")

    def test_overwritten_clone_merges_instead_of_rewriting_its_pushed_commit(self):
        self.create_project()
        before = self.remote("rev-parse", "main").strip()
        self.edit(self.clone, "profile/a.md", "甲\n")
        self.ok(self.cli("save", cwd=self.clone))
        pushed = self.ok(self.git("rev-parse", "HEAD", cwd=self.clone)).strip()
        self.remote("update-ref", "refs/heads/main", before)
        other = self.second_clone()  # 蓋掉 main 的一方：只 push main，還沒併回 sessions/*
        self.ok(self.git("reset", "--quiet", "--hard", before, cwd=other))
        self.edit(other, "profile/b.md", "乙\n")
        self.ok(self.git("add", "--all", cwd=other))
        self.ok(self.git("commit", "--quiet", "-m", "保存", cwd=other))
        self.ok(self.git("push", "--quiet", "origin", "HEAD:main", cwd=other))
        self.edit(self.clone, "profile/c.md", "丙\n")
        self.ok(self.cli("save", cwd=self.clone))  # rebase 會改寫 pushed，sessions/* 就推不上去
        self.on_main(self.clone, "profile/a.md", "profile/b.md", "profile/c.md")
        self.ok(self.git(f"--git-dir={self.bare}", "merge-base", "--is-ancestor", pushed, "main"))
        self.assertEqual(self.remote("log", "--format=%H", "main", "--", "profile/a.md").split(), [pushed])

    def test_init_project_refuses_files_in_clone_and_undoes_a_failed_first_save(self):
        self.folder.mkdir()
        self.clone.mkdir()
        (self.clone / "notes.txt").write_text("筆記\n", encoding="utf-8")
        result = self.cli("init", "--project")
        self.assertIn("已有其他檔案", result.stderr)
        self.assertFalse(self.bare.exists())
        (self.clone / "notes.txt").unlink()

        engine = fake_engine(self.clone)
        engine.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")  # pre-commit hook 失敗
        self.assertNotEqual(self.cli("init", "--project").returncode, 0)
        self.assertFalse(self.bare.exists())
        self.assertFalse((self.folder / "seasoningway/sw.py").exists())
        self.assertEqual([child.name for child in self.clone.iterdir()], [".venv"])
        self.create_project()  # 復原後可以重來
        self.on_main(self.clone, "AGENTS.md")

    def test_status_merges_before_upgrading_and_pushes_when_the_upgrade_does_not_save(self):
        from seasoningway import cli, status
        self.create_project()
        other = self.second_clone()
        before = self.remote("rev-parse", "main").strip()
        self.edit(other, "profile/b.md", "乙\n")
        self.ok(self.cli("save", cwd=other))
        self.remote("update-ref", "refs/heads/main", before)  # 只剩 sessions/<other> 指著 b.md
        self.edit(self.clone, "profile/a.md", "甲\n")
        self.ok(self.git("add", "--all", cwd=self.clone))
        self.ok(self.git("commit", "--quiet", "-m", "保存", cwd=self.clone))  # 本地與 main 分岔

        def upgrade(root, today):  # 例如別處已升級，這裡不必保存
            self.assertTrue((root / "profile/b.md").is_file())  # 升級前已併入
            return None

        with mock.patch.object(status, "upgrade_due", return_value=True), \
                mock.patch.object(status, "auto_upgrade", side_effect=upgrade) as called:
            cli.main(["status"], root=self.clone)
        called.assert_called_once()
        self.on_main(self.clone, "profile/a.md", "profile/b.md")

    def test_prune_keeps_a_session_that_moved_since_the_fetch(self):
        self.create_project()
        other = self.second_clone()
        self.edit(other, "profile/b.md", "乙\n")
        self.ok(self.cli("save", cwd=other))
        self.ok(self.git("fetch", "--prune", "origin", cwd=self.clone))
        self.edit(other, "profile/c.md", "丙\n")
        self.ok(self.cli("save", cwd=other))  # 抓取之後 sessions/<other> 又往前
        prune_sessions(self.clone, "origin", date.today() + timedelta(days=8))
        names = self.remote("for-each-ref", "--format=%(refname)", "refs/heads/sessions/").split()
        session = self.ok(self.git("config", "seasoningway.session", cwd=other)).strip()
        self.assertIn(f"refs/heads/sessions/{session}", names)

    def test_status_prunes_merged_sessions_after_seven_days(self):
        self.create_project()
        other = self.second_clone()
        self.edit(other, "profile/b.md", "乙\n")
        self.ok(self.cli("save", cwd=other))
        self.ok(self.git("fetch", "--prune", "origin", cwd=self.clone))
        sessions = lambda: self.remote("for-each-ref", "--format=%(refname)", "refs/heads/sessions/").split()
        self.assertEqual(len(sessions()), 2)
        prune_sessions(self.clone, "origin", date.today())
        self.assertEqual(len(sessions()), 2)
        prune_sessions(self.clone, "origin", date.today() + timedelta(days=8))
        self.assertEqual(sessions(), [])

    def test_outside_the_project_status_and_save_refuse(self):
        self.create_project()
        self.env[FOLDER_ENV] = str(self.root.parent / "missing")
        self.env["HOME"] = str(self.home)
        self.ok(self.git("remote", "set-url", "origin", str(self.root.parent / "missing/seasoningway/data.git"),
                         cwd=self.clone))
        for args in (("status",), ("save",), ("save", "--check")):
            with self.subTest(args=args):
                result = self.cli(*args, cwd=self.clone)
                self.assertIn("不在建立資料的 Claude Code project 裡", result.stdout + result.stderr)
        self.assertNotEqual(self.cli("save", cwd=self.clone).returncode, 0)

    def test_repo_mode_pushes_no_sessions_branch(self):
        bare = self.root.parent / "remote.git"
        self.ok(self.git("init", "--bare", "--initial-branch=main", str(bare)))
        self.ok(self.git("init", "--initial-branch=main"))
        self.ok(self.git("remote", "add", "origin", str(bare)))
        self.ok(self.cli("init"))
        config = self.root / "seasoningway.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('# mode = "main"', 'mode = "main"'),
                          encoding="utf-8")
        self.write("profile/notes.md", "筆記\n")
        self.ok(self.cli("save"))
        status = self.ok(self.cli("status"))
        self.assertNotIn("project", status)
        self.assertEqual(self.ok(self.git(f"--git-dir={bare}", "for-each-ref", "--format=%(refname)")).split(),
                         ["refs/heads/main"])
        self.assertNotEqual(self.git("config", "seasoningway.session").returncode, 0)


class FolderLauncherTest(ProjectFolderBase):
    def folder_sw(self, *args, **kwargs):
        return self.process([sys.executable, str(self.folder / "seasoningway/sw.py"), *args], **kwargs)

    def test_existing_clone_runs_there(self):
        self.create_project()
        self.edit(self.clone, "profile/a.md", "甲\n")
        output = self.ok(self.folder_sw("save", cwd=self.root))  # 在 clone 裡執行，不管目前目錄
        self.assertIn("已保存", output)
        self.on_main(self.clone, "profile/a.md")

    def test_first_run_clones_then_forwards(self):
        self.create_project()
        for path in sorted(self.clone.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        self.clone.rmdir()
        sw = load_launcher(self.folder / "seasoningway/sw.py")
        real = subprocess.run
        forwarded = []

        def run(args, **kwargs):
            if args[0] == sys.executable:
                forwarded.append((args, kwargs.get("cwd")))
                return subprocess.CompletedProcess(args, 0)
            return real(args, **kwargs)

        with mock.patch.object(sw.subprocess, "run", side_effect=run):
            self.assertEqual(sw.main(["status"]), 0)
        self.assertTrue((self.clone / "seasoningway.toml").is_file())
        self.assertEqual(forwarded, [([sys.executable, str(self.clone / LAUNCHER), "status"], self.clone)])

        self.ok(self.git("remote", "set-url", "origin", str(self.root.parent / "elsewhere.git"), cwd=self.clone))
        result = self.folder_sw("status")
        self.assertEqual(result.returncode, 1)
        self.assertIn("不是這個 project 資料的 clone", result.stderr)

    def test_empty_clone_from_before_the_first_save_catches_up(self):
        self.create_project()
        for path in sorted(self.clone.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        self.ok(self.git("init", "--quiet", "--initial-branch=main", cwd=self.clone))  # 像 clone 到還沒保存的 data.git
        self.ok(self.git("remote", "add", "origin", self.bare.as_posix(), cwd=self.clone))
        self.ok(self.git("symbolic-ref", "HEAD", "refs/heads/master", cwd=self.clone))  # 舊版 Git 的空 clone 停在 master
        sw = load_launcher(self.folder / "seasoningway/sw.py")
        real = subprocess.run
        forwarded = []

        def run(args, **kwargs):
            if args[0] == sys.executable:
                forwarded.append((args, kwargs.get("cwd")))
                return subprocess.CompletedProcess(args, 0)
            return real(args, **kwargs)

        with mock.patch.object(sw.subprocess, "run", side_effect=run):
            self.assertEqual(sw.main(["status"]), 0)
        self.assertTrue((self.clone / "seasoningway.toml").is_file())
        self.assertEqual(self.ok(self.git("branch", "--show-current", cwd=self.clone)).strip(), "main")
        self.assertEqual(self.ok(self.git("rev-parse", "--abbrev-ref", "main@{upstream}", cwd=self.clone)).strip(),
                         "origin/main")
        self.assertEqual(forwarded, [([sys.executable, str(self.clone / LAUNCHER), "status"], self.clone)])

    def test_clone_with_only_the_engine_venv_is_filled_in(self):
        self.create_project()
        for path in sorted(self.clone.rglob("*"), reverse=True):
            if ".venv" not in path.relative_to(self.clone).parts:
                path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        self.assertEqual([p.name for p in self.clone.iterdir()], [".venv"])
        sw = load_launcher(self.folder / "seasoningway/sw.py")
        real = subprocess.run
        with mock.patch.object(sw.subprocess, "run",
                               side_effect=lambda args, **kw: subprocess.CompletedProcess(args, 0) if args[0] == sys.executable
                               else real(args, **kw)):
            self.assertEqual(sw.main(["status"]), 0)
        self.assertTrue((self.clone / "seasoningway.toml").is_file())
        self.assertEqual(self.ok(self.git("branch", "--show-current", cwd=self.clone)).strip(), "main")

    def test_empty_clone_reports_a_failed_checkout(self):
        self.create_project()
        for path in sorted(self.clone.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        self.ok(self.git("init", "--quiet", "--initial-branch=main", cwd=self.clone))
        self.ok(self.git("remote", "add", "origin", self.bare.as_posix(), cwd=self.clone))
        (self.clone / "AGENTS.md").write_text("擋住 checkout\n", encoding="utf-8")  # 未追蹤的檔案會被覆寫：checkout 失敗
        result = self.folder_sw("status")
        self.assertEqual(result.returncode, 1)
        self.assertIn("切到 main 失敗", result.stderr)
        self.assertNotIn("還沒有第一次保存", result.stderr)

    def test_empty_clone_reports_a_failed_catch_up(self):
        self.create_project()
        for path in sorted(self.clone.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        self.ok(self.git("init", "--quiet", "--initial-branch=main", cwd=self.clone))
        self.ok(self.git("remote", "add", "origin", self.bare.as_posix(), cwd=self.clone))
        for ref in self.remote("for-each-ref", "--format=%(refname)").split():  # 像建立時沒有完成第一次保存
            self.remote("update-ref", "-d", ref)
        result = self.folder_sw("status")
        self.assertEqual(result.returncode, 1)
        self.assertIn("讀不到 project 資料夾裡旅程資料的 main（", result.stderr)
        self.assertIn("還沒有第一次保存", result.stderr)


class CleanupTest(ProjectFolderBase):
    def test_undo_project_reports_a_data_git_it_cannot_delete(self):
        self.bare.parent.mkdir(parents=True)
        self.ok(self.git("init", "--quiet", "--bare", str(self.bare)))  # 沒建完：沒有任何分支
        self.ok(self.git(f"--git-dir={self.bare}", "config", adapters.CREATOR_KEY, "mine"))
        stderr = io.StringIO()
        with mock.patch.object(adapters.shutil, "rmtree"), contextlib.redirect_stderr(stderr):
            adapters.undo_project(self.bare, self.clone, "mine")
        self.assertIn(f"刪不掉沒建完的 {self.bare}", stderr.getvalue())
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            adapters.undo_project(self.bare, self.clone, "mine")
        self.assertEqual(stderr.getvalue(), "")
        self.assertFalse(self.bare.exists())

    def test_undo_project_keeps_what_another_conversation_or_an_earlier_init_made(self):
        self.bare.parent.mkdir(parents=True)
        self.ok(self.git("init", "--quiet", "--bare", str(self.bare)))
        self.ok(self.git(f"--git-dir={self.bare}", "config", adapters.CREATOR_KEY, "theirs"))
        launcher = self.bare.parent / LAUNCHER
        launcher.write_text("# 之前寫的\n", encoding="utf-8")
        adapters.undo_project(self.bare, self.clone, "mine")  # 另一個對話剛建、還沒推送的 data.git
        self.assertTrue(self.bare.is_dir())
        self.ok(self.git(f"--git-dir={self.bare}", "config", adapters.CREATOR_KEY, "mine"))
        adapters.undo_project(self.bare, self.clone, "mine", launcher_existed=True)
        self.assertFalse(self.bare.exists())
        self.assertTrue(launcher.is_file())  # 不是這次寫的 sw.py 不刪

    def test_create_shared_repo_explains_other_write_errors(self):
        self.bare.parent.mkdir(parents=True)
        with mock.patch.object(adapters.Path, "rename", side_effect=PermissionError(13, "Permission denied")), \
                self.assertRaises(adapters.Problem) as caught:
            adapters.create_shared_repo(self.bare, "mine")
        self.assertIn("確認 project 資料夾可以寫入", str(caught.exception))
        self.assertEqual([p.name for p in self.bare.parent.iterdir()], [])  # 暫存的 bare repo 已刪

    def test_project_url_accepts_file_urls_and_relative_paths(self):
        self.assertTrue(storage.is_project_url(self.bare.as_uri()))
        relative = os.path.relpath(self.bare, self.root)
        self.assertTrue(storage.is_project_url(relative, self.root))
        self.assertFalse(storage.is_project_url("https://example.com/seasoningway/data.git"))

    def test_repo_urls_are_checked_before_cloning(self):
        bad = {"ext::sh -c touch% x": "不是 repo 網址", "foo://host/a.git": "不是 repo 網址",
               "ssh://tok@host/a.git": "token", "tok@host:a/b.git": "token", "https://tok@github.com/a/b.git": "token",
               "https://github.com/me/issues": None, "https://github.com/me/trips/pull/3": "網頁網址",
               "https://gitlab.com/me/trips/-/tree/main": "網頁網址", "https://github.com/me/trips/commits": "網頁網址"}
        for url, message in bad.items():
            with self.subTest(url=url):
                if message is None:
                    self.assertEqual(adapters.repo_destination(url).name, "issues")
                    continue
                with self.assertRaises(adapters.Problem) as caught:
                    adapters.repo_destination(url)
                self.assertIn(message, str(caught.exception))
        for url in ("git@github.com:me/trips.git", "ssh://git@github.com/me/trips.git", "https://gitlab.com/g/sub/trips.git",
                    "../trips.git", "/srv/trips.git"):
            self.assertEqual(adapters.repo_destination(url).name, "trips", url)
        self.assertEqual(adapters.repo_destination("https://github.com/me/Seasoningway-Data.git").name,
                         "Seasoningway-Data-repo")  # 不分大小寫的檔案系統上也不撞到 project 的 clone

    def test_default_branch_from_the_head_commit_when_there_is_no_symref(self):
        a, b = "a" * 40, "b" * 40
        self.assertEqual(adapters.head_branch(f"{a}\tHEAD\n", f"{b}\trefs/heads/x\n{a}\trefs/heads/trunk\n"), "trunk")
        self.assertEqual(adapters.head_branch(f"{a}\tHEAD\n", f"{a}\trefs/heads/x\n{a}\trefs/heads/main\n"), "main")
        self.assertIsNone(adapters.head_branch(f"{a}\tHEAD\n", f"{a}\trefs/heads/x\n{a}\trefs/heads/y\n"))
        self.assertIsNone(adapters.head_branch("", f"{a}\trefs/heads/x\n"))

    def test_init_in_a_project_with_root_does_not_claim_a_git_repo(self):
        self.folder.mkdir()
        message = storage.init_route(False)
        self.assertIn("目前目錄或 --root 指定的目錄", message)
        self.assertNotIn("另有 Git repo", message)

    def test_upgrade_check_covers_the_old_map_page(self):
        page = self.root / "trips/2099-01-example-city/map/index.html"
        page.parent.mkdir(parents=True)
        page.write_bytes("地圖".encode("big5"))
        other = self.root / "trips/2099-01-example-city/map/photos/index.html"  # migrate 不讀
        other.parent.mkdir()
        other.write_bytes("地圖".encode("big5"))
        self.assertEqual(adapters.not_utf8_trip_files(self.root, 3), ["trips/2099-01-example-city/map/index.html"])
        self.assertEqual(adapters.not_utf8_trip_files(self.root, 4), [])
