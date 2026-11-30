"""從套件範本建立指定版本的虛構測試 repo。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from seasoningway.adapters import project_files
from seasoningway.files import write_text

INSTALL_ENV = "SEASONINGWAY_INSTALL"  # sw.py 的安裝來源，見 templates/adapters/sw.py
TEST_SOURCE = "test-engine"
FOLDER_ENV = "SEASONINGWAY_PROJECT_FILES"  # 見 storage.py
# 測試不碰真的 project 資料夾：預設指向不存在的路徑，要測 project 模式的測試自行改成暫存目錄
os.environ[FOLDER_ENV] = str(Path(tempfile.gettempdir()) / "seasoningway-tests-no-project-folder")


def seed_project(root: Path) -> None:
    for name, text in project_files().items():
        write_text(root / name, text)


def fake_engine(root: Path, source: str = TEST_SOURCE) -> Path:
    """讓 sw.py 把測試中的引擎當成已從 source 安裝：不建立 venv、不連網。"""
    bin_dir = root / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "seasoningway"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m seasoningway "$@"\n', encoding="utf-8")
    script.chmod(0o755)
    (root / ".venv/seasoningway-install.txt").write_text(source + "\n", encoding="utf-8")
    return script


def make_symlink(test: unittest.TestCase, link: Path, target: Path, directory: bool = False) -> None:
    """建立符號連結；沒開 Developer Mode 的 Windows 不能建立時略過這個測試，而不是報錯。"""
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        if getattr(error, "winerror", None) in (50, 1314):  # 檔案系統不支援，或沒有建立 symlink 的權限
            test.skipTest("目前的 Windows 環境無法建立符號連結")
        raise
