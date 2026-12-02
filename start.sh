#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "▸ 首次运行：创建虚拟环境并安装 websockets"
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q websockets
fi
exec .venv/bin/python -u server.py "$@"
