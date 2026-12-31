#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
[[ $(uname -s) == Darwin ]] || { echo '需要 macOS 构建环境' >&2; exit 1; }
arch=$(uname -m)
if [[ $(python -c 'import platform; print(platform.machine())') != "$arch" ]]; then
  echo "当前 Python 与终端架构不同，请使用 $arch 版 Python。" >&2; exit 1
fi
# cryptography 50.0.1 不再提供 Intel Mac wheel，继续使用仓库锁定版本。
if [[ $arch == x86_64 ]]; then
  if [[ -z ${OPENSSL_DIR:-} ]] && command -v brew >/dev/null; then
    OPENSSL_DIR=$(brew --prefix openssl@3)
  fi
  if ! command -v cargo >/dev/null || ! command -v rustc >/dev/null ||
     [[ ! -f ${OPENSSL_DIR:-}/lib/libssl.a || ! -f ${OPENSSL_DIR:-}/lib/libcrypto.a ]]; then
    echo 'Intel Mac 需要 Rust 和 OpenSSL 3。可用 brew install openssl@3 rust 安装后重试。' >&2
    exit 1
  fi
  export OPENSSL_DIR OPENSSL_STATIC=1
fi
python -m pip install -r requirements.txt 'pyinstaller>=6.12,<7' "$@"
python -m pip check
python -c 'from cryptography.hazmat.bindings import _rust; from playwright.sync_api import sync_playwright'
