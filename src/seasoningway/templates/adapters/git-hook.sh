#!/bin/sh
# {{generated}}
# 依序試 .venv 的 Python、python3、py、python，用第一個能執行且是 3.13 以上的。Windows 的 python3 可能是
# 應用程式執行別名的空殼，沙箱也可能執行不了執行別名，Git Bash 也常沒有 python3，所以要實際試跑。
# git 執行 hook 時目前目錄是工作區根目錄。
for python in .venv/bin/python .venv/Scripts/python.exe python3 py python; do
  if "$python" -c 'import sys; sys.exit(sys.version_info < (3, 13))' >/dev/null 2>&1; then
    exec "$python" sw.py hook git {{event}} "$@"
  fi
done
echo "找不到 Python 3.13 以上：seasoningway 的 git hook 需要它" >&2
exit 1
