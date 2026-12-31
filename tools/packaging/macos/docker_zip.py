"""Create a Docker Desktop kit from tracked source files only, never local user data."""
import os
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOP_LEVEL = {
    "docker-macos.command", "compose.macos.yml", "Dockerfile", ".dockerignore",
    "VERSION", "LICENSE", "requirements.txt", "main.py",
}
PREFIXES = ("app/", "core/", "utils/", "docker/")


def create_kit(output: Path) -> None:
    # Windows 在环境恢复后可能丢失值为空的 Git 配置项，显式传递完整映射。
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT, env=os.environ.copy())
    selected = set(TOP_LEVEL)
    for item in files.decode("utf-8").split("\0"):
        if item.startswith(PREFIXES):
            selected.add(item)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name in sorted(selected):
            path = ROOT / name
            if path.is_symlink() or path.name == ".env":
                raise ValueError(f"Unexpected file: {name}")
            data = path.read_bytes()
            executable = name.endswith((".command", ".sh"))
            if executable:
                data = data.replace(b"\r\n", b"\n")
            entry = zipfile.ZipInfo("DouyinSparkFlow-Docker/" + name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if executable else 0o100644) << 16
            bundle.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(output) as bundle:
        if bundle.testzip() is not None:
            raise ValueError("Docker kit ZIP verification failed")


if __name__ == "__main__":
    create_kit(ROOT / "dist" / "DouyinSparkFlow-macos-docker.zip")
