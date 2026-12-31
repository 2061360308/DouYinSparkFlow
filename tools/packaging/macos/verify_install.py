"""Verify finished installers on an ephemeral GitHub-hosted Mac only."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile


NAME = "DouyinSparkFlow"
DIST = Path(__file__).resolve().parents[3] / "dist"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=180, **kwargs)


def launch(bundle, label, root):
    # Launch the installed executable with no mode argument, as on a normal first run.
    data = root / f"用户数据 {label}"
    run("codesign", "--verify", bundle)
    env = dict(os.environ, APP_DATA_DIR=str(data), APP_SCHEDULE_AUTOREGISTER="0",
               APP_SELFTEST_SECONDS="1")
    for key in ("APP_UI_URL", "RUN_MODE", "CLOAKBROWSER_BINARY_PATH", "CONSOLE_ENV_FILE"):
        env.pop(key, None)
    try:
        result = run(bundle / "Contents" / "MacOS" / NAME, cwd="/", env=env,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except subprocess.CalledProcessError as exc:
        print(exc.stdout[-3000:], flush=True)
        raise
    if "desktop self-test passed" not in result.stdout or not (data / ".ui-profile").is_dir():
        raise RuntimeError(f"{label} did not load the desktop with isolated data")
    if (data / ".scheduler" / "install.json").exists():
        raise RuntimeError(f"{label} unexpectedly registered a task")
    print(f"{label} OK: installed app, summary, desktop bridge, account screen", flush=True)


def main():
    if (platform.system() != "Darwin" or os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise SystemExit("This install test requires a disposable GitHub-hosted Mac.")
    arch = {"arm64": "arm64", "x86_64": "x64"}[platform.machine()]
    base = DIST / f"{NAME}-macos-{arch}"
    run("shasum", "-a", "256", "-c", base.with_suffix(".sha256"), cwd=DIST)
    installed = Path("/Applications") / f"{NAME}.app"
    if installed.exists() or installed.is_symlink():
        raise FileExistsError(installed)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run("sudo", "-n", "/usr/sbin/installer", "-pkg", base.with_suffix(".pkg"), "-target", "/")
        launch(installed, "PKG", root)

        mount = root / "image"
        mount.mkdir()
        run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount,
            base.with_suffix(".dmg"))
        copied = root / "拖放安装" / installed.name
        try:
            copied.parent.mkdir()
            if (mount / "Applications").resolve() != installed.parent.resolve():
                raise RuntimeError("Invalid Applications shortcut in DMG")
            run("ditto", mount / installed.name, copied)
        finally:
            run("hdiutil", "detach", mount)
        launch(copied, "DMG", root)

        unpacked = root / "app zip"
        run("ditto", "-x", "-k", base.with_suffix(".zip"), unpacked)
        launch(unpacked / installed.name, "ZIP", root)


if __name__ == "__main__":
    main()
