"""本地调试 Web 控制台。

用法：
    python scripts/dev_web.py            # 构建 web 前端并启动 http://127.0.0.1:8080
    python scripts/dev_web.py --no-build # 跳过前端构建（dist 已存在时）
    python scripts/dev_web.py --port 9090

默认使用独立的 .console-dev 数据目录，避免和桌面 app 的 profiles/.env 数据冲突。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "app" / "web" / "ui"
DIST_INDEX = ROOT / "app" / "web" / "dist" / "index.html"


def find_npm() -> str:
    for name in ("npm.cmd", "npm"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("未找到 npm，请先安装 Node.js（用于构建前端）")


def build_frontend() -> None:
    npm = find_npm()
    print(f"[dev-web] 构建前端：{UI_DIR}")
    proc = subprocess.run([npm, "run", "build:web"], cwd=UI_DIR)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    if not DIST_INDEX.is_file():
        raise SystemExit(f"前端构建完成但找不到产物：{DIST_INDEX}")


def main() -> int:
    parser = argparse.ArgumentParser(description="本地启动 DouYinSparkFlow Web 控制台")
    parser.add_argument("--no-build", action="store_true", help="跳过 npm run build:web")
    parser.add_argument("--port", type=int, default=None, help="控制台端口（默认 8080）")
    parser.add_argument("--data-dir", default=None, help="覆盖 APP_DATA_DIR")
    args = parser.parse_args()

    if not args.no_build:
        build_frontend()
    elif not DIST_INDEX.is_file():
        raise SystemExit(f"缺少前端产物：{DIST_INDEX}（去掉 --no-build 重新构建）")

    env = dict(os.environ)
    env.setdefault("CONSOLE_USER", "admin")
    env.setdefault("CONSOLE_TOKEN", "dev")
    env.setdefault("CONSOLE_PORT", str(args.port or 8080))
    env.setdefault("CONSOLE_HOST", "127.0.0.1")
    env.setdefault("APP_DATA_DIR", args.data_dir or str(ROOT / ".console-dev"))
    env.setdefault("PYTHONUNBUFFERED", "1")

    data_dir = Path(env["APP_DATA_DIR"])
    env.setdefault("CONSOLE_ENV_FILE", str(data_dir / ".env"))

    # 第一次启动把仓库根的 .env 复制到独立目录，避免调试保存时改到真实配置
    dev_env = Path(env["CONSOLE_ENV_FILE"])
    if not dev_env.exists() and (ROOT / ".env").is_file():
        dev_env.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / ".env", dev_env)

    port = env["CONSOLE_PORT"]
    token = env["CONSOLE_TOKEN"]
    print("[dev-web] 控制台地址: http://127.0.0.1:%s" % port)
    print("[dev-web] Basic Auth: 用户名 %s / 密码 %s" % (env["CONSOLE_USER"], token))
    print("[dev-web] 数据目录: %s" % env["APP_DATA_DIR"])
    print("[dev-web] 配置文件: %s" % env["CONSOLE_ENV_FILE"])
    print("[dev-web] 本地没有 cron；执行时间仅用于界面/配置调试。")

    return subprocess.run([sys.executable, str(ROOT / "main.py"), "web"], cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
