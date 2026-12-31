"""Check the distributed Docker kit using Compose's offline model resolution."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

import pytest

from tools.packaging.macos.docker_zip import create_kit


@pytest.fixture(scope="module")
def kit(tmp_path_factory):
    if not (Path(__file__).resolve().parents[1] / ".git").exists():
        pytest.skip("kit creation requires the tracked Git file list")
    directory = tmp_path_factory.mktemp("mac docker")
    archive = directory / "docker.zip"
    create_kit(archive)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(directory)
    return directory / "DouyinSparkFlow-Docker", archive


def test_macos_kit_files(kit):
    root, archive = kit
    with zipfile.ZipFile(archive) as bundle:
        entry = bundle.getinfo("DouyinSparkFlow-Docker/docker-macos.command")
        assert (entry.external_attr >> 16) & 0o111
        assert not any(name.endswith(("/.env", "/docker.env", "/profiles.json")) for name in bundle.namelist())
    for name in ("Dockerfile", "docker-macos.command", "app/web/login.html",
                 "app/web/ui/.env.web", "app/logo.png", "app/web/ui/package-lock.json",
                 "docker/apply-config.sh", "app/web/ui/src/main.js", "VERSION"):
        assert (root / name).is_file()
    for script in [root / "docker-macos.command", *root.glob("docker/*.sh")]:
        assert b"\r" not in script.read_bytes()


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
@pytest.mark.skipif(not shutil.which("docker"), reason="requires Docker Compose CLI")
def test_compose_macos(kit, arch, tmp_path):
    root, _ = kit
    home = tmp_path / "Application Support" / "测试"
    env = dict(os.environ, SPARK_PLATFORM="linux/" + arch, SPARK_HOME=str(home),
               SPARK_CONSOLE_TOKEN="console-test", SPARK_GOST_TOKEN="tunnel-test",
               SPARK_CONSOLE_PORT="18101", SPARK_GOST_PORT="19101")
    env.pop("COMPOSE_PROFILES", None)
    cmd = ["docker", "compose", "-f", "compose.macos.yml"]
    default = subprocess.check_output(cmd + ["config", "--services"], cwd=root, env=env)
    assert default.strip() == b"douyin-spark-flow"
    services = json.loads(subprocess.check_output(
        cmd + ["--profile", "tunnel", "config", "--format", "json"], cwd=root, env=env,
    ))["services"]
    app = services["douyin-spark-flow"]
    gost = services["gost"]
    for service in (app, gost):
        assert service["platform"] == "linux/" + arch
        assert service["ports"][0]["host_ip"] == "127.0.0.1"
    assert app["ports"][0]["published"] == "18101"
    assert gost["ports"][0]["published"] == "19101"
    assert app["environment"]["CONSOLE_TOKEN"] == "console-test"
    assert "spark:tunnel-test@" in gost["command"][-1]
    assert {v["target"] for v in app["volumes"]} == {"/app/config", "/app/data"}
    assert all(Path(v["source"]).parent == home for v in app["volumes"])
    assert "/login" in app["healthcheck"]["test"][-1]
    assert Path(app["build"]["context"]).resolve() == root.resolve()
