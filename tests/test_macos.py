"""macOS case coverage without changing real user LaunchAgents."""
import importlib.util
import plistlib
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from app import paths
from app.scheduler import backends, core


@pytest.mark.parametrize("machine,arch", [("arm64", "arm64"), ("x86_64", "x64")])
def test_app_layout(tmp_path, monkeypatch, machine, arch):
    monkeypatch.setattr(paths.sys, "platform", "darwin")
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "executable", str(tmp_path / "Contents/MacOS/Test"))
    monkeypatch.setattr(paths.platform, "machine", lambda: machine)
    monkeypatch.delenv("APP_DATA_DIR", raising=False)
    monkeypatch.delenv("CLOAKBROWSER_BINARY_PATH", raising=False)
    spec = importlib.util.spec_from_file_location("test_paths", paths.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.ENV_FILE == paths.Path.home() / "Library/Application Support/DouyinSparkFlow/.env"
    binary = mod.BUNDLE_DIR / ("cloakbrowser-darwin-" + arch) / "Chromium.app/Contents/MacOS/Chromium"
    binary.parent.mkdir(parents=True)
    binary.touch()
    assert mod.browser_binary() == binary
    helper = mod.BUNDLE_DIR.parent / "Helpers/Chromium.app/Contents/MacOS/Chromium"
    helper.parent.mkdir(parents=True)
    helper.touch()
    assert mod.browser_binary() == helper
    gost = mod.BUNDLE_DIR / "gost"
    gost.touch()
    assert mod.gost_binary() == gost
    monkeypatch.setenv("CLOAKBROWSER_BINARY_PATH", str(tmp_path / "custom"))
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    assert mod.browser_binary() == tmp_path / "custom"
    assert mod._data_dir() == tmp_path


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ensure_dirs", lambda: None)
    runner = Mock(return_value=CompletedProcess([], 0, "", ""))
    return backends.MacOSBackend(runner, directory=tmp_path, uid=501)


def test_dispatch(monkeypatch):
    monkeypatch.delenv("SCHEDULER_BACKEND", raising=False)
    monkeypatch.setattr(backends.sys, "platform", "darwin")
    assert isinstance(backends.get_backend(), backends.MacOSBackend)
    monkeypatch.setenv("SCHEDULER_BACKEND", "noop")
    assert isinstance(backends.get_backend(), backends.NoopBackend)


def test_daily_schedule(agent, tmp_path):
    launcher = core.Launcher("/Applications/测试 & A.app/Contents/MacOS/A", True, tmp_path)
    agent.install(name="Daily", mode="scheduled", run_time="08:05", launcher=launcher)
    path = next(tmp_path.glob("*.plist"))
    job = plistlib.loads(path.read_bytes())
    assert job["StartCalendarInterval"] == {"Hour": 8, "Minute": 5}
    assert job["ProgramArguments"] == [launcher.exe, "scheduler", "run-if-due", "--force"]
    agent._run.assert_called_once_with(["/bin/launchctl", "bootstrap", "gui/501", str(path)])
    assert agent.status(name="Daily", mode="scheduled")["installed"]
    assert agent.uninstall(name="Daily")
    assert not path.exists()
    assert agent._run.call_args.args[0][1] == "bootout"


def test_login_does_not_execute_on_install(agent, tmp_path):
    launcher = core.Launcher("/Users/test/venv/bin/python", False, tmp_path)
    agent.install(name="Login", mode="boot", run_time="", launcher=launcher)
    job = plistlib.loads(next(tmp_path.glob("*.plist")).read_bytes())
    assert job["RunAtLoad"] and "StartCalendarInterval" not in job
    assert job["ProgramArguments"] == launcher.scheduler_argv("run-if-due")
    assert agent.status(name="Login", mode="boot")["installed"]
    agent._run.assert_not_called()


def test_failed_registration_and_invalid_inputs(agent, tmp_path):
    agent._run.return_value = CompletedProcess([], 5, "", "failed")
    launcher = core.Launcher("/test", True, tmp_path)
    with pytest.raises(RuntimeError, match="failed"):
        agent.install(name="Test", mode="scheduled", run_time="10:00", launcher=launcher)
    with pytest.raises(ValueError):
        agent.install(name="Test", mode="scheduled", run_time="24:00", launcher=launcher)
    with pytest.raises(ValueError):
        agent.uninstall(name="../Test")
    assert not list(tmp_path.iterdir())
