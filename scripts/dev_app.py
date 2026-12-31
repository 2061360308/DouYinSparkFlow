"""本地调试桌面 app。

用法：
    python scripts/dev_app.py                 # 构建桌面前端并启动 python main.py app
    python scripts/dev_app.py --no-build      # 跳过构建（dist 已存在时）
    python scripts/dev_app.py --data-dir DIR  # 覆盖 APP_DATA_DIR
    python scripts/dev_app.py --dev-url http://127.0.0.1:5173
                                              # 跳过构建，指向 Vite dev server（热更新）

注意：桌面构建会覆盖 app/web/dist，Web 控制台调试请用 scripts/dev_web.py。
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
    print(f"[dev-app] 构建桌面前端：{UI_DIR}")
    proc = subprocess.run([npm, "run", "build"], cwd=UI_DIR)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    if not DIST_INDEX.is_file():
        raise SystemExit(f"前端构建完成但找不到产物：{DIST_INDEX}")


def main() -> int:
    parser = argparse.ArgumentParser(description="本地启动 DouYinSparkFlow 桌面 app")
    parser.add_argument("--no-build", action="store_true", help="跳过 npm run build")
    parser.add_argument("--data-dir", default=None, help="覆盖 APP_DATA_DIR")
    parser.add_argument(
        "--dev-url",
        default=None,
        help="指向 Vite dev server（如 http://127.0.0.1:5173），跳过构建并启用热更新",
    )
    args = parser.parse_args()

    env = dict(os.environ)
    env.setdefault("PYTHONUNBUFFERED", "1")
    if args.data_dir:
        env["APP_DATA_DIR"] = args.data_dir

    if args.dev_url:
        env["APP_UI_URL"] = args.dev_url
        print(f"[dev-app] 使用 APP_UI_URL={args.dev_url}（跳过前端构建）")
    else:
        if not args.no_build:
            build_frontend()
        elif not DIST_INDEX.is_file():
            raise SystemExit(f"缺少前端产物：{DIST_INDEX}（去掉 --no-build 重新构建）")
        print("[dev-app] 注意：桌面构建会覆盖 app/web/dist；Web 控制台调试请用 dev_web.py")

    if sys.platform == "darwin" and not env.get("CLOAKBROWSER_BINARY_PATH"):
        sys.path.insert(0, str(ROOT))
        from app.paths import browser_binary

        binary = browser_binary()
        if not binary.is_file():
            from cloakbrowser import ensure_binary

            binary = ensure_binary()
        env["CLOAKBROWSER_BINARY_PATH"] = str(binary)

    print("[dev-app] 启动 python main.py app …")
    return subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "app"], cwd=ROOT, env=env
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
