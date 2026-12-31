#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $(uname -s) == Darwin ]] || { echo "请在 macOS 上执行"; exit 1; }
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.cargo/bin:$PATH"
PYTHON="${PYTHON:-python3.11}"
command -v "$PYTHON" >/dev/null || { echo "请先安装 Python 3.11"; exit 1; }
command -v npm >/dev/null || { echo "请先安装 Node.js 22 和 npm"; exit 1; }
"$PYTHON" -m venv .venv-macos
source .venv-macos/bin/activate
bash tools/packaging/macos/install-deps.sh
bash tools/packaging/macos/build.sh
open -R dist/DouyinSparkFlow.app
