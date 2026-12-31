"""macOS case coverage without changing real user LaunchAgents."""
import importlib.util
import plistlib
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from app import paths
from app.scheduler import api, backends, core, state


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


@pytest.fixture
def mac_scheduler(agent, tmp_path, monkeypatch):
    """Use the real plist writer, but never talk to the machine's launchd."""
    for key, dest in {"SCHEDULER_DIR": "scheduler", "SCHEDULER_INSTALL": "install.json",
                      "SCHEDULER_HISTORY": "history.json", "ENV_FILE": ".env"}.items():
        monkeypatch.setattr(paths, key, tmp_path / dest)
    monkeypatch.setattr(agent, "available", lambda: (True, ""))
    monkeypatch.setattr(api, "get_backend", lambda: agent)
    monkeypatch.setattr(core.Launcher, "detect", lambda: core.Launcher(
        "/Applications/测试.app/Contents/MacOS/Test", True, tmp_path))
    monkeypatch.setenv("APP_SCHEDULE_AUTOREGISTER", "1")
    loaded = set()

    def launchctl(argv):
        if argv[1] == "bootstrap":
            job = plistlib.loads(Path(argv[-1]).read_bytes())
            loaded.add(job["Label"])
        if argv[1] == "bootout":
            loaded.discard(argv[-1].split("/")[-1])
        missing = argv[1] == "print" and argv[-1].split("/")[-1] not in loaded
        return CompletedProcess(argv, int(missing), "", "")

    agent._run.side_effect = launchctl
    return agent


def test_saving_does_not_revive_cancelled_task(mac_scheduler):
    from app.web.service import ScheduleService

    service = ScheduleService(Mock())
    assert api.set_mode("scheduled", run_time="08:00")["installed"]
    assert not api.cancel()["installed"]
    assert service.resync_scheduled("09:05:00") == []
    assert not api.get_status()["installed"]
    assert not api.ensure_default_mode()["installed"]
    assert api.set_mode("scheduled", run_time="09:05")["installed"]


def test_uninstall_survives_relaunch(mac_scheduler):
    assert api.ensure_default_mode()["installed"]
    api.uninstall()
    assert not api.ensure_default_mode()["installed"]


def test_saving_only_reschedules_changed_times(mac_scheduler):
    from app.web.service import ScheduleService

    service = ScheduleService(Mock())
    api.set_mode("scheduled", run_time="08:00")
    mac_scheduler._run.reset_mock()
    assert not service.resync_scheduled("08:00:00")
    assert all(call.args[0][1] == "print" for call in mac_scheduler._run.call_args_list)
    assert not service.resync_scheduled("08:15:00")
    assert api.get_status()["run_time"] == "08:15"


def test_running_from_disk_image_preserves_existing_agent(mac_scheduler, tmp_path):
    api.set_mode("scheduled", run_time="08:00")
    launcher = core.Launcher("/Volumes/Test/Test.app/Contents/MacOS/Test", True, tmp_path)
    with pytest.raises(RuntimeError, match="应用程序"):
        api.set_mode("boot", launcher=launcher)
    assert api.get_status()["installed"]
    assert state.load_install()["mode"] == "scheduled"


def test_failed_mode_change_keeps_proxy(mac_scheduler, tmp_path, monkeypatch):
    from app.config import settings
    from app.web.service import ScheduleService

    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "local.json")
    settings.save_proxy({"enabled": True, "tunnel": "wss://example.invalid"})
    old = settings.proxy_config()
    monkeypatch.setattr(mac_scheduler, "available", lambda: (False, "test failure"))
    service = ScheduleService(Mock())
    with pytest.raises(RuntimeError, match="test failure"):
        service.set_mode({"mode": "scheduled"})
    assert settings.proxy_config() == old


def test_renaming_replaces_previous_agent(mac_scheduler, tmp_path):
    api.set_mode("scheduled", name="Before")
    api.set_mode("scheduled", name="After")
    assert [p.name for p in tmp_path.glob("*.plist")] == ["io.github.douyinsparkflow.After.plist"]
    assert api.get_status()["installed"]


def test_failed_switch_does_not_restore_cancelled_task(mac_scheduler, monkeypatch):
    api.set_mode("scheduled")
    api.cancel()
    install = Mock(side_effect=RuntimeError("bootstrap failed"))
    monkeypatch.setattr(mac_scheduler, "install", install)
    with pytest.raises(RuntimeError, match="bootstrap failed"):
        api.set_mode("boot")
    install.assert_called_once()
    assert not api.get_status()["installed"]


def test_pkg_metadata_rejects_relocation(tmp_path):
    import xml.etree.ElementTree as ET

    from tools.packaging.macos import build_pkg

    dist = tmp_path / "Distribution"
    dist.write_text('<installer-gui-script><options hostArchitectures="arm64"/></installer-gui-script>')
    build_pkg.set_product(dist, "DouyinSparkFlow", "4.1.0")
    xml = ET.parse(dist)
    assert xml.find("options").get("hostArchitectures") == "arm64"
    assert xml.find("product").get("version") == "4.1.0"
    info = tmp_path / "app.pkg" / "PackageInfo"
    info.parent.mkdir()
    info.write_text('<pkg-info install-location="/Applications"><relocate><bundle/></relocate></pkg-info>')
    with pytest.raises(ValueError, match="Applications"):
        build_pkg.verify(tmp_path, "DouyinSparkFlow")
    info.write_text('<pkg-info install-location="/Applications"><relocate/></pkg-info>')
    build_pkg.verify(tmp_path, "DouyinSparkFlow")
