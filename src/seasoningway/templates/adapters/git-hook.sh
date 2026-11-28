#!/bin/sh
# {{generated}}
# 依序試 python3、py、python，用第一個能執行且是 3.13 以上的。Windows 的 python3 可能是
# 應用程式執行別名的空殼，Git Bash 也常沒有 python3，所以要實際試跑。
for python in python3 py python; do
  if "$python" -c 'import sys; sys.exit(sys.version_info < (3, 13))' >/dev/null 2>&1; then
    exec "$python" sw.py hook git {{event}} "$@"
  fi
done
echo "找不到 Python 3.13 以上：seasoningway 的 git hook 需要它" >&2
exit 1
