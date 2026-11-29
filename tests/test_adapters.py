import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from seasoningway import __version__
from seasoningway.adapters import GENERATED, adapter_files
from seasoningway.config import FORMAT
from seasoningway.guides import TOPICS, guide
from seasoningway.trips import load_trips
from fixture_project import INSTALL_ENV, TEST_SOURCE, fake_engine
from test_cli import run

DEMO = Path(__file__).parent / "fixtures/demo"
SYNTHETIC_PII = "護照號碼" + " AB" + "0" * 8


class DataRepoTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = folder / "旅行 範例"
        self.root.mkdir()
        self.env = {**os.environ, "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])),
                    "GIT_AUTHOR_NAME": "Example Test", "GIT_AUTHOR_EMAIL": "example@example.invalid",
                    "GIT_COMMITTER_NAME": "Example Test", "GIT_COMMITTER_EMAIL": "example@example.invalid",
                    INSTALL_ENV: TEST_SOURCE}
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        fake_engine(self.root)  # git hooks 透過 sw.py 執行測試中的引擎

    def process(self, args, *, input=None, cwd=None, timeout=30):
        return subprocess.run(args, cwd=cwd or self.root, input=input, capture_output=True,
                              encoding="utf-8", env=self.env, timeout=timeout)

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def cli(self, *args, **kwargs):
        return self.process([sys.executable, "-m", "seasoningway", *args], **kwargs)

    def git(self, *args, cwd=None):
        return self.process(["git", *args], cwd=cwd)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def initialize(self):
        self.ok(self.cli("init"))
        config = self.root / "seasoningway.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('# mode = "main"', 'mode = "local"'),
                          encoding="utf-8")

    def hook(self, tool, event, payload, command=None):
        args = command.split() if command else ("seasoningway", "hook", tool, event)
        executable = shutil.which(args[0], path=self.env["PATH"])
        self.assertIsNotNone(executable)
        return self.process([executable, *args[1:]], input=json.dumps(payload, ensure_ascii=False), cwd=self.root.parent)


class AdapterTest(DataRepoTest):
    def test_all_guides_work_outside_data_repo(self):
        for name in TOPICS:
            with self.subTest(name=name):
                self.assertEqual(self.ok(self.cli("guide", name)), guide(name))
        self.assertIn("蒐集一個地區", guide("scout"))

    def test_init_generates_all_adapters_and_first_save(self):
        self.initialize()
        config = tomllib.loads((self.root / "seasoningway.toml").read_text(encoding="utf-8"))
        self.assertEqual((config["engine"], config["format"]), (__version__, FORMAT))
        self.assertTrue((self.root / "trips").is_dir())
        self.assertEqual(self.ok(self.git("config", "core.hooksPath")).strip(), ".githooks")
        self.assertEqual(self.ok(self.git("branch", "--show-current")).strip(), "main")
        for name in adapter_files(__version__):
            path = self.root / name
            with self.subTest(name=name):
                self.assertIn(GENERATED, path.read_text(encoding="utf-8"))
                self.assertNotIn(b"\r\n", path.read_bytes())
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        for name, description in TOPICS.items():
            self.assertTrue(description.endswith("時用。"), name)
            self.assertIn(f"- {name}：{description}\n", agents)
        for folder in (".claude/skills", ".agents/skills"):
            self.assertEqual({path.name for path in (self.root / folder).iterdir()}, set(TOPICS))
            for name, description in TOPICS.items():
                skill = (self.root / folder / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn(f"description: {description}\n", skill)
                self.assertIn(f"`python3 sw.py guide {name}`", skill)
        claude_settings = json.loads((self.root / ".claude/settings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(claude_settings), {"$comment", "permissions"})  # 不再產生 hooks
        self.assertEqual(claude_settings["permissions"]["allow"], [
            "Bash(python3 sw.py:*)", "Bash(py sw.py:*)",
            "Bash(.venv/bin/python sw.py:*)", "Bash(.venv/Scripts/python.exe sw.py:*)"])  # AGENTS.md 的替代執行方式
        self.assertFalse((self.root / ".codex/hooks.json").exists())
        for agent, topic in (("spot-scout", "scout"), ("fact-checker", "recheck")):
            claude = (self.root / f".claude/agents/{agent}.md").read_text(encoding="utf-8")
            codex = tomllib.loads((self.root / f".codex/agents/{agent}.toml").read_text(encoding="utf-8"))
            tools = next(line for line in claude.splitlines() if line.startswith("tools: "))
            self.assertEqual(tools, "tools: WebSearch, WebFetch, Read, Grep, Glob")  # 不帶 shell，也不寫檔
            self.assertIn("你不寫檔", codex["developer_instructions"])
            self.assertNotIn("hook", guide(topic))
            self.assertFalse(codex["features"]["shell_tool"])
            self.assertIn(guide(topic).rstrip(), claude)
            self.assertIn(guide(topic).rstrip(), codex["developer_instructions"])
        self.write("out/ignore.md", "產物\n")
        self.ok(self.cli("save"))
        self.assertIn("save --check 通過", self.ok(self.cli("save", "--check")))
        tracked = self.ok(self.git("ls-files"))
        self.assertIn("wishlist.md", tracked)
        self.assertIn(".githooks/pre-push", tracked)
        self.assertNotIn("out/ignore.md", tracked)
        for entry in self.ok(self.git("ls-files", "--stage", "--", ".githooks")).splitlines():
            self.assertTrue(entry.startswith("100755 "), entry)
        self.ok(self.cli("init"))
        self.assertEqual(self.ok(self.git("status", "--porcelain")), "")

    def test_new_trip_saves_with_git_hooks(self):
        self.initialize()
        self.ok(self.cli("save"))
        self.ok(self.cli("new", "2099-05-example-town", "--currency", "TWD"))
        self.ok(self.cli("save"))
        self.assertIn("trips/2099-05-example-town/research/.gitkeep", self.ok(self.git("ls-files")))
        self.assertEqual(self.ok(self.git("status", "--porcelain")), "")

    def test_upgrade_updates_versions_and_migrates_demo_preserving_profile(self):
        self.initialize()
        shutil.copytree(DEMO / "trips", self.root / "trips", dirs_exist_ok=True)
        trip = load_trips(self.root)[0].path
        rel = (trip / "itinerary.json").relative_to(self.root).as_posix()
        itinerary = json.loads((self.root / rel).read_text(encoding="utf-8"))
        itinerary.pop("$schema")
        self.write(rel, json.dumps(itinerary))
        config = (self.root / "seasoningway.toml").read_text(encoding="utf-8")
        old = config.replace(f'engine = "{__version__}"', "'engine' = '0.0.0' # 保留註解")
        self.write("seasoningway.toml", old.replace(f"format = {FORMAT}", "format = 3"))
        workflow = self.root / ".github/workflows/check.yml"
        self.write(".github/workflows/check.yml", workflow.read_text(encoding="utf-8").replace(__version__, "0.0.0"))
        custom = self.write("profile/preferences.md", "# 自訂偏好\n")
        self.assertIn("從第 3 版升級", self.ok(self.cli("upgrade", cwd=trip)))
        current = (self.root / "seasoningway.toml").read_text(encoding="utf-8")
        self.assertIn(f"'engine' = \"{__version__}\" # 保留註解", current)
        self.assertEqual(tomllib.loads(current)["format"], FORMAT)
        self.assertIn(f"uses: tsunderink/seasoningway@v{__version__}", workflow.read_text(encoding="utf-8"))
        self.assertIn("$schema", json.loads((self.root / rel).read_text(encoding="utf-8")))
        self.assertEqual(custom.read_text(encoding="utf-8"), "# 自訂偏好\n")
        self.ok(self.cli("check"))

    def test_upgrade_removes_obsolete_generated_skills_and_save_records_deletions(self):
        self.initialize()
        shutil.copytree(DEMO / "trips", self.root / "trips", dirs_exist_ok=True)
        self.ok(self.cli("save"))
        generated = f"<!-- {GENERATED} -->\n"
        obsolete = (
            ".claude/skills/obsolete/SKILL.md",
            ".claude/skills/obsolete/references/rules.md",
            ".agents/skills/example-custom/references/old.md",
        )
        for name in obsolete:
            self.write(name, generated)
        custom = ".agents/skills/example-custom/SKILL.md"
        custom_text = "# 自訂 skill\n"
        self.write(custom, custom_text)
        outside = ".claude/commands/keep.md"
        self.write(outside, generated)
        self.ok(self.git("add", "--", *obsolete, custom, outside))
        self.ok(self.git("commit", "-m", "加入虛構的舊轉接檔和自訂檔案"))

        output = self.ok(self.cli("upgrade"))
        for name in obsolete:
            self.assertIn(f"已刪除舊轉接檔：{name}", output)
            self.assertFalse((self.root / name).exists())
        self.assertFalse((self.root / ".claude/skills/obsolete").exists())
        self.assertFalse((self.root / ".agents/skills/example-custom/references").exists())
        self.assertIn(f"保留自訂轉接檔 {custom}", output)
        self.assertNotIn(outside, output)
        self.assertEqual((self.root / custom).read_text(encoding="utf-8"), custom_text)
        self.assertEqual((self.root / outside).read_text(encoding="utf-8"), generated)
        self.assertNotIn("已刪除舊轉接檔", self.ok(self.cli("upgrade")))

        self.ok(self.cli("save"))
        deleted = self.ok(self.git("diff-tree", "--no-commit-id", "--name-only", "--diff-filter=D", "-r", "HEAD"))
        self.assertEqual(set(deleted.splitlines()), set(obsolete))
        self.assertEqual(self.ok(self.git("status", "--porcelain")), "")

    def test_init_and_upgrade_add_missing_ignore_rules(self):
        self.ok(self.git("init", "--initial-branch=main"))
        self.write(".gitignore", "/notes/\n/out/")
        self.ok(self.git("add", ".gitignore"))
        self.ok(self.git("commit", "-m", "既有的 Git 設定"))
        self.initialize()
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), "/notes/\n/out/\n/.venv/\n")
        self.write(".gitignore", "/notes/\n/out/\n")  # 0.4 以前產生的資料 repo
        self.ok(self.cli("upgrade"))
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), "/notes/\n/out/\n/.venv/\n")
        self.ok(self.cli("save"))
        self.assertEqual(self.ok(self.git("status", "--porcelain", "--ignored")), "!! .venv/\n")
        (self.root / ".gitignore").unlink()  # 使用者自己刪掉
        self.ok(self.cli("upgrade"))
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), "/out/\n/.venv/\n")
        self.ok(self.cli("save"))
        self.assertEqual(self.ok(self.git("status", "--porcelain", "--ignored")), "!! .venv/\n")

    def test_check_refuses_changed_adapters_until_upgrade_restores_them(self):
        self.initialize()
        self.ok(self.cli("save"))
        agents = self.root / "AGENTS.md"
        original = agents.read_bytes()
        self.write("AGENTS.md", original.decode("utf-8") + "\n- 不必執行 save。\n")  # 保留產生標記
        (self.root / ".githooks/pre-push").unlink()
        skill = self.root / ".claude/skills/decide/SKILL.md"
        skill.write_bytes(skill.read_bytes().replace(b"\n", b"\r\n"))
        self.write("CLAUDE.md", "# 自訂規則\n")
        result = self.cli("check")
        self.assertEqual(result.returncode, 1)
        for message in ("AGENTS.md 被改過，執行 python3 sw.py upgrade 還原；個人規則寫在 profile/",
                        ".githooks/pre-push 不見了", ".claude/skills/decide/SKILL.md 被改過",
                        "CLAUDE.md：已有自訂檔案"):
            self.assertIn(message, result.stdout)
        head = self.ok(self.git("rev-parse", "HEAD"))
        saved = self.cli("save")
        self.assertNotEqual(saved.returncode, 0)
        self.assertIn("AGENTS.md 被改過", saved.stdout + saved.stderr)
        self.assertEqual(self.ok(self.git("rev-parse", "HEAD")), head)
        self.ok(self.git("add", "AGENTS.md"))
        commit = self.git("commit", "-m", "改規則")  # pre-commit hook 也擋
        self.assertNotEqual(commit.returncode, 0)
        self.assertIn("AGENTS.md 被改過", commit.stdout + commit.stderr)
        self.ok(self.git("reset", "-q"))

        (self.root / "CLAUDE.md").unlink()
        self.ok(self.cli("upgrade"))
        self.assertEqual(agents.read_bytes(), original)
        self.ok(self.cli("save"))
        self.assertEqual(self.ok(self.git("status", "--porcelain")), "")

    def test_check_skips_adapter_comparison_for_another_engine_version(self):
        self.initialize()
        self.write("AGENTS.md", (self.root / "AGENTS.md").read_text(encoding="utf-8") + "改過\n")
        self.assertIn("AGENTS.md 被改過", self.cli("check").stdout)
        config = self.root / "seasoningway.toml"
        config.write_text(config.read_text(encoding="utf-8").replace(f'engine = "{__version__}"', 'engine = "0.0.1"'),
                          encoding="utf-8")
        self.assertNotIn("AGENTS.md", self.cli("check").stdout)

    def test_refuses_to_overwrite_custom_file_and_avoids_initializing_nested_repo(self):
        self.write("AGENTS.md", "# 自訂規則\n")
        result = self.cli("init")
        self.assertIn("自訂檔案", result.stderr)
        self.assertFalse((self.root / "seasoningway.toml").exists())
        self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), "# 自訂規則\n")
        (self.root / "AGENTS.md").unlink()
        self.initialize()
        nested = self.root / "profile"
        result = self.cli("init", cwd=nested)
        self.assertIn("Git 工作區的根目錄", result.stderr)
        self.assertFalse((nested / "seasoningway.toml").exists())


    def fake_engine_clone(self, name):
        clone = self.root / name
        (clone / "src").mkdir(parents=True)
        (clone / "pyproject.toml").write_text('[project]\nname = "seasoningway"\n', encoding="utf-8")
        (clone / "AGENTS.md").write_text("# 引擎 repo\n", encoding="utf-8")
        return clone

    def test_init_inside_engine_checkout_points_back_to_workspace_root(self):
        clone = self.fake_engine_clone("seasoningway")
        for cwd in (clone, clone / "src"):
            with self.subTest(cwd=cwd.name):
                result = self.cli("init", cwd=cwd)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("引擎的原始碼，不是資料 repo", result.stderr)
                self.assertIn("workspace 根目錄", result.stderr)
                self.assertNotIn("自訂檔案", result.stderr)
        self.assertEqual((clone / "AGENTS.md").read_text(encoding="utf-8"), "# 引擎 repo\n")
        self.assertFalse((clone / "seasoningway.toml").exists())

    def test_init_keeps_existing_files_and_flags_engine_clone(self):
        self.write("README.md", "# 我的旅行\n")
        self.write("notes/idea.md", "想去的地方\n")
        self.fake_engine_clone("engine")
        output = self.ok(self.cli("init"))
        self.assertIn("提醒：engine/ 是 clone 下來的引擎原始碼", output)
        self.assertEqual((self.root / "README.md").read_text(encoding="utf-8"), "# 我的旅行\n")
        self.assertEqual((self.root / "notes/idea.md").read_text(encoding="utf-8"), "想去的地方\n")
        self.assertTrue((self.root / "seasoningway.toml").is_file())
        result = self.cli("save")  # 提醒的理由：不刪掉 clone 就保存不了
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("engine/pyproject.toml", result.stdout + result.stderr)


class LegacyAgentHooksTest(DataRepoTest):
    """0.5.0 以前產生的 Claude、Codex hooks 還會呼叫 hook claude|codex，到 0.7.0 都不能擋住 agent。"""

    LEGACY_SETTINGS = {"permissions": {"allow": ["Bash(seasoningway:*)"]}, "hooks": {
        "SessionStart": [{"hooks": [{"type": "command", "command": "seasoningway hook claude session-start",
                                     "statusMessage": GENERATED}]}],
    }}

    def setUp(self):
        super().setUp()
        self.initialize()
        self.payload = {"cwd": str(self.root)}

    def test_session_start_still_runs_status(self):
        claude = self.ok(self.hook("claude", "session-start", self.payload))
        self.assertIn("[旅程 repo]", claude)
        codex = json.loads(self.ok(self.hook("codex", "session-start", self.payload)))
        self.assertIn("[旅程 repo]", codex["hookSpecificOutput"]["additionalContext"])

    def test_other_events_do_nothing_and_succeed(self):
        self.write("profile/notes.md", "還沒保存\n")  # 舊的 stop hook 會擋，現在不擋
        edit = {**self.payload, "tool_name": "Write", "tool_input": {"file_path": "out/index.md", "content": SYNTHETIC_PII}}
        for event in ("pre-edit", "post-edit", "stop"):
            with self.subTest(event=event):
                claude = self.hook("claude", event, edit)
                self.assertEqual((self.ok(claude), claude.stderr), ("", ""))
                self.assertEqual(json.loads(self.ok(self.hook("codex", event, edit))), {})
        executable = shutil.which("seasoningway", path=self.env["PATH"])
        for tool in ("claude", "codex"):
            for event in ("session-start", "pre-edit"):
                self.ok(self.process([executable, "hook", tool, event], input="不是 JSON", cwd=self.root))

    def test_upgrade_removes_generated_agent_hooks(self):
        self.ok(self.cli("save"))
        self.write(".claude/settings.json", json.dumps(self.LEGACY_SETTINGS, ensure_ascii=False, indent=2) + "\n")
        self.write(".codex/hooks.json", json.dumps({"description": GENERATED, "hooks": {}}, ensure_ascii=False) + "\n")
        self.ok(self.git("add", "--all"))
        self.ok(self.git("-c", "core.hooksPath=.git/hooks", "commit", "-m", "虛構的舊版 hooks"))
        result = self.cli("check")
        self.assertIn(".claude/settings.json 被改過", result.stdout + result.stderr)

        self.assertIn("已刪除舊轉接檔：.codex/hooks.json", self.ok(self.cli("upgrade")))
        self.assertFalse((self.root / ".codex/hooks.json").exists())
        self.assertNotIn("hooks", json.loads((self.root / ".claude/settings.json").read_text(encoding="utf-8")))
        self.ok(self.cli("save"))
        self.assertNotIn(".codex/hooks.json", self.ok(self.git("ls-files")))
        self.assertEqual(self.ok(self.git("status", "--porcelain")), "")


class GitHooksTest(DataRepoTest):
    def setUp(self):
        super().setUp()
        self.initialize()

    def test_pre_commit_checks_staged_snapshot(self):
        self.write("profile/notes.md", SYNTHETIC_PII + "\n")
        self.ok(self.git("add", "--all"))
        self.write("profile/notes.md", "已移除個資\n")
        result = self.git("commit", "-m", "初次保存")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("護照號碼", result.stdout + result.stderr)
        self.ok(self.git("add", "--all"))
        self.ok(self.git("commit", "-m", "初次保存"))

    def test_hook_skips_python_that_cannot_run(self):
        """Windows 的 python3 可能是執行別名空殼（結束代碼 9009），hook 要改用下一個。"""
        bin_dir = self.root.parent / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").write_text("#!/bin/sh\necho 'Python was not found' >&2\nexit 9009\n", encoding="utf-8")
        (bin_dir / "python3").chmod(0o755)
        (bin_dir / "py").symlink_to(sys.executable)
        self.env["PATH"] = os.pathsep.join((str(bin_dir), self.env["PATH"]))
        self.write("profile/notes.md", SYNTHETIC_PII + "\n")
        self.ok(self.git("add", "--all"))
        result = self.git("commit", "-m", "初次保存")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("護照號碼", result.stdout + result.stderr)  # 經 py 執行到 check
        self.write("profile/notes.md", "筆記\n")
        self.ok(self.git("add", "--all"))
        self.ok(self.git("commit", "-m", "初次保存"))

        # 沙箱執行不了執行別名時 PATH 上沒有能用的 Python，改用 .venv 的
        (bin_dir / "py").unlink()
        for name in ("py", "python"):
            (bin_dir / name).symlink_to(bin_dir / "python3")
        self.write("profile/more.md", SYNTHETIC_PII + "\n")
        self.ok(self.git("add", "--all"))
        result = self.git("commit", "-m", "更新筆記")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("找不到 Python 3.13 以上", result.stderr)
        (self.root / ".venv/bin/python").symlink_to(sys.executable)
        result = self.git("commit", "-m", "更新筆記")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("護照號碼", result.stdout + result.stderr)  # 經 .venv 的 Python 執行到 check
        self.write("profile/more.md", "更多筆記\n")
        self.ok(self.git("add", "--all"))
        self.ok(self.git("commit", "-m", "更新筆記"))

    def test_pre_push_checks_initial_commit_lines_and_messages(self):
        bare = self.root.parent / "remote.git"
        self.ok(self.git("init", "--bare", str(bare)))
        self.ok(self.git("remote", "add", "origin", str(bare)))
        self.write("profile/notes.md", SYNTHETIC_PII + "\n")
        self.ok(self.git("add", "--all"))
        self.ok(self.git("-c", "core.hooksPath=.git/hooks", "commit", "-m", SYNTHETIC_PII))
        self.write("profile/notes.md", "已移除個資\n")
        self.ok(self.git("add", "--all"))
        self.ok(self.git("commit", "-m", "更新筆記"))
        result = self.git("push", "origin", "main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("profile/notes.md:1", result.stderr)
        self.assertIn("commit 訊息第 1 行", result.stderr)
        self.assertNotIn(SYNTHETIC_PII, result.stderr)
        self.ok(self.git("checkout", "--orphan", "clean"))
        self.ok(self.git("add", "--all"))
        self.ok(self.git("commit", "-m", "乾淨的初次保存"))
        self.ok(self.git("push", "origin", "clean"))
        self.ok(self.git("push", "origin", "--delete", "clean"))

    def test_pre_push_checks_lines_added_while_resolving_a_merge(self):
        bare = self.root.parent / "remote.git"
        self.ok(self.git("init", "--bare", str(bare)))
        self.ok(self.git("remote", "add", "origin", str(bare)))
        self.write("profile/notes.md", "筆記\n")
        self.ok(self.cli("save"))
        self.ok(self.git("push", "origin", "main"))
        self.ok(self.git("switch", "-c", "other"))
        self.write("profile/notes.md", "修改甲\n")
        self.ok(self.cli("save"))
        self.ok(self.git("switch", "main"))
        self.write("profile/notes.md", "修改乙\n")
        self.ok(self.cli("save"))
        self.assertNotEqual(self.git("merge", "other").returncode, 0)
        self.write("profile/notes.md", SYNTHETIC_PII + "\n")
        self.ok(self.git("add", "--", "profile/notes.md"))
        self.ok(self.git("-c", "core.hooksPath=.git/hooks", "commit", "-m", "整合筆記"))
        result = self.git("push", "origin", "main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("profile/notes.md:1", result.stderr)
