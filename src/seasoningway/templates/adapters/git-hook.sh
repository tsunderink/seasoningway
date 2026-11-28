#!/bin/sh
# {{generated}}
# Windows 的 Git Bash 通常沒有 python3，依序找 python3、py、python。
for python in python3 py python; do
  if command -v "$python" >/dev/null 2>&1; then
    exec "$python" sw.py hook git {{event}} "$@"
  fi
done
echo "找不到 Python：seasoningway 的 git hook 需要 Python 3.13 以上" >&2
exit 1
