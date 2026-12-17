"""Distribution guards. All controller calls use a memory double, never a device."""

import os
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from alasio.base.timer import getnow
from alasio.device.config import DeviceConfig
from maa.toolkit import AdbDevice, Toolkit
from msgspec.structs import replace

from module import device
from module.main import Scheduler
from sw_core.contracts import Takeover
from tests.memory import active_ticket
from tests.test_scheduler import scheduler as scheduler
from tools import package_release, platform_tools, portable

REAL_PATH = os.environ.get("PATH", "")


@pytest.fixture(autouse=True)
def adb(tmp_path, monkeypatch):
    """Never use the developer's Android SDK, network or native desktop."""
    monkeypatch.setattr(device, "ROOT", tmp_path)
    for key in ("SWAS_ADB_PATH", "SWAS_ADB_DOWNLOAD", "ANDROID_HOME", "ANDROID_SDK_ROOT", "LOCALAPPDATA"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "system"))
    local = Mock(wraps=platform_tools.local)
    monkeypatch.setattr(platform_tools, "local", local)
    monkeypatch.setattr(platform_tools, "_version", Mock(return_value=True))
    monkeypatch.setattr(platform_tools, "emulator", Mock(return_value=None))
    monkeypatch.setattr(platform_tools, "_consent", Mock(side_effect=AssertionError("real prompt")))
    monkeypatch.setattr(platform_tools, "_download", Mock(side_effect=AssertionError("real network")))
    find = Mock(return_value=[])
    monkeypatch.setattr(Toolkit, "find_adb_devices", find)
    monkeypatch.setattr("maa.controller.AdbController", Mock(side_effect=AssertionError("real controller")))
    return SimpleNamespace(find=find, local=local)


def binary(path):
    path.parent.mkdir(exist_ok=True)
    path.touch()
    return path


def online(address, path, name="Emulator"):
    return AdbDevice(name, path, address, 0, 0, {})


@pytest.fixture
def simulated(monkeypatch, tmp_path):
    calls = []
    result = SimpleNamespace(succeeded=True)
    resource = SimpleNamespace(post_ocr_model=lambda _: SimpleNamespace(wait=lambda: result))

    def factory(config, path, serial, *, discovered=None):
        calls.append((config, path, serial))
        worker = device.MaaDevice(config)
        worker.runtime = SimpleNamespace(resource=resource)
        return worker

    monkeypatch.setattr(device.MaaDevice, "from_adb", staticmethod(factory))
    monkeypatch.setattr(device, "checked_ocr", lambda root: tmp_path)
    return SimpleNamespace(calls=calls, result=result)


def test_worker_auto_connects_adb_on_start_even_when_no_game_tasks_enabled(
    scheduler, adb, simulated, tmp_path, monkeypatch
):
    monkeypatch.delenv("SWAS_DEV_OFFLINE", raising=False)
    exe = binary(tmp_path / "platform-tools/adb.exe")
    adb.find.return_value = [online("usb1", exe)]
    captured = []
    real_factory = device.MaaDevice.from_adb

    def factory(config, path, serial, *, discovered=None):
        worker = real_factory(config, path, serial, discovered=discovered)
        worker.runtime.capture = lambda: captured.append(serial)
        return worker

    monkeypatch.setattr(device.MaaDevice, "from_adb", staticmethod(factory))
    cfg = scheduler.config
    assert cfg.GameDevice.Serial == "auto" and cfg.GameDevice.AdbPath == ""
    scheduler._ensure_device()
    assert scheduler.device._bound_serial == "usb1"
    assert captured == ["usb1"]
    adb.find.assert_called_once_with(specified_adb=exe)


def test_release_package_excludes_dev_offline_checks(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", REAL_PATH)
    raw = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=package_release.ROOT,
    ).decode()
    paths = [p for p in raw.split("\0") if p and (package_release.ROOT / p).is_file()]
    dest = tmp_path / "SWAS"
    package_release.project(dest, paths=paths)
    packaged = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
    assert {
        "gui.py",
        "README.md",
        "START.md",
        "docs/images/logo.png",
        "portable.lock.json",
        "module/tasks/lifecycle.py",
        "module/config/_migrate/v2.py",
    } <= packaged
    assert not any(
        name.startswith(package_release.DEV_EXCLUDED_PREFIXES) or "probe" in name.lower() for name in packaged
    )
    with pytest.raises(ValueError, match="Dev-only asset"):
        package_release.project(tmp_path / "bad", paths=paths + ["module/tasks/probe.py"])


def test_prestart_respects_existing_profile_without_changing_it(scheduler, tmp_path, adb):
    exe = binary(tmp_path / "custom/adb.exe")
    cfg = scheduler.config
    cfg.cross_set("General", "GameDevice", "AdbPath", str(exe))
    cfg.release()
    platform_tools.prestart(tmp_path)
    platform_tools._version.assert_called_once_with(exe)
    platform_tools._consent.assert_not_called()
    adb.find.assert_not_called()
    cfg.init_task("IslandHarvest")
    assert cfg.GameDevice.AdbPath == str(exe)


def test_private_adb_does_not_suppress_setup_for_automatic_profile(scheduler, tmp_path, adb, monkeypatch):
    exe = binary(tmp_path / "custom/adb.exe")
    scheduler.config.cross_set("General", "GameDevice", "AdbPath", str(exe))
    scheduler.config.release()
    other = Scheduler("SecondProfile")
    try:
        other.config.cross_set("General", "ResourcePolicy", "ManaPercent", 25)
        other.config.release()
        install = Mock()
        monkeypatch.setattr(platform_tools, "acquire", install)
        platform_tools.prestart(tmp_path)
        install.assert_called_once_with(tmp_path)
        adb.find.assert_not_called()
        other.config.init_task("IslandHarvest")
        assert other.config.GameDevice.AdbPath == ""
    finally:
        other.config.release()


def test_emulator_fallback_reused_without_a_download(tmp_path, adb):
    exe = binary(tmp_path / "emulator/vendor-adb.exe")
    platform_tools.emulator.return_value = exe
    platform_tools.prestart(tmp_path)
    adb.find.assert_not_called()
    assert device._resolve_target("usb1", "") == (exe, "usb1", None)
    adb.find.side_effect = [[], [online("usb1", exe)]]
    assert device._resolve_target("auto", "")[0:2] == (exe, "usb1")
    adb.find.assert_called_with(specified_adb=exe)
    platform_tools._consent.assert_not_called()


@pytest.mark.parametrize("serial", ["two devices", "-d", "x&y", "a\nb", "a" * 256])
def test_invalid_manual_address_rejected(adb, serial):
    shell = device.MaaDevice(DeviceConfig())
    with pytest.raises(Takeover, match="ExplicitDeviceRequired"):
        shell.for_task(serial)
    assert shell.runtime is None
    adb.find.assert_not_called()


@pytest.mark.parametrize("serial", ["auto", " Auto ", "AUTO", "", " "])
def test_auto_resolves_once_and_rechecks_before_reuse(serial, adb, simulated, tmp_path):
    exe = binary(tmp_path / "platform-tools/adb.exe")
    adb.find.return_value = [online("usb1", tmp_path / "another.exe")]
    shell = device.MaaDevice(DeviceConfig())
    worker = shell.for_task(serial)
    adb.find.assert_called_once_with(specified_adb=exe)
    assert worker._bound_serial == "usb1" and simulated.calls == [(shell.config, exe, "usb1")]
    assert worker.for_task(serial) is worker
    assert worker.for_task("usb1") is worker
    assert adb.find.call_count == 2
    adb.find.return_value = [online("usb2", exe)]
    with pytest.raises(Takeover, match="DeviceChangedRestartWorker"):
        worker.for_task(serial)
    assert len(simulated.calls) == 1


@pytest.mark.parametrize("bundled", [True, False])
def test_only_auto_transfers_maa_methods_and_config(adb, tmp_path, monkeypatch, bundled):
    exe = binary(tmp_path / ("platform-tools" if bundled else "emulator") / "adb.exe")
    candidate = AdbDevice("Emulator", exe, "emulator-1001", 4, 8, {"extras": {"instance": 1}})
    adb.find.return_value = [candidate]
    controller = Mock()
    monkeypatch.setattr("maa.controller.AdbController", controller)
    monkeypatch.setattr("sw_core.maa.Runtime", Mock())
    monkeypatch.setattr(device, "checked_ocr", lambda root: tmp_path)
    shell = device.MaaDevice(DeviceConfig())
    shell.for_task("auto")
    controller.assert_called_once_with(
        exe, candidate.address, screencap_methods=4, input_methods=8, config=candidate.config
    )
    controller.reset_mock()
    shell.for_task(candidate.address)
    controller.assert_called_once_with(exe, candidate.address)
    controller.reset_mock()
    device.MaaDevice.from_adb(shell.config, exe, candidate.address)
    controller.assert_called_once_with(exe, candidate.address)
    assert adb.find.call_count == (1 if bundled else 2)


@pytest.mark.parametrize("serial", ["auto", "usb1"])
def test_bound_worker_refuses_changed_adb_path_even_for_same_address(adb, simulated, tmp_path, serial):
    first = binary(tmp_path / "platform-tools/adb.exe")
    other = binary(tmp_path / "custom/adb.exe")
    adb.find.return_value = [online("usb1", first)]
    shell = device.MaaDevice(DeviceConfig())
    worker = shell.for_task(serial)
    assert worker.for_task(serial, str(first)) is worker
    with pytest.raises(Takeover, match="AdbPathChangedRestartWorker"):
        worker.for_task(serial, str(other))
    assert simulated.calls == [(shell.config, first, "usb1")]
    restarted = device.MaaDevice(DeviceConfig())
    assert restarted.for_task(serial, str(other))._bound_serial == "usb1"
    assert simulated.calls[-1] == (restarted.config, other, "usb1")


def test_auto_refuses_none_or_multiple_and_lists_both_transports(adb, simulated, monkeypatch, tmp_path):
    logs = []
    monkeypatch.setattr(device, "logger", SimpleNamespace(warning=logs.append))
    shell = device.MaaDevice(DeviceConfig())
    system = binary(tmp_path / "system/adb.exe")
    with pytest.raises(Takeover, match="NoAdbDevice"):
        shell.for_task("auto")
    assert "USB" in logs[0] and "ADB" in logs[0] and "调试" in logs[0]
    logs.clear()
    system.unlink()
    exe = binary(tmp_path / "emulator/adb.exe")
    adb.find.return_value = [
        online("usb1", exe, "Phone"),
        online("192.0.2.1:4567", exe, "Phone"),
        online("emulator-101", exe, "Emulator"),
    ]
    with pytest.raises(Takeover, match="MultipleAdbDevices"):
        shell.for_task("")
    for item in adb.find.return_value:
        assert any(item.name in line and item.address in line for line in logs)
    assert not simulated.calls


def test_bad_discovery_never_reaches_controller(adb, simulated, tmp_path):
    shell = device.MaaDevice(DeviceConfig())
    exe = binary(tmp_path / "platform-tools/adb.exe")
    adb.find.return_value = [online("auto", exe)]
    with pytest.raises(Takeover, match="ExplicitDeviceRequired"):
        shell.for_task("auto")
    adb.find.side_effect = RuntimeError("unavailable")
    with pytest.raises(Takeover, match="AdbDiscoveryFailed"):
        shell.for_task("auto")
    assert not simulated.calls


def test_adb_priority_and_manual_address(adb, simulated, tmp_path, monkeypatch):
    shell = device.MaaDevice(DeviceConfig())
    configured = binary(tmp_path / "user/adb.exe")
    env = binary(tmp_path / "env/adb.exe")
    bundled = binary(tmp_path / "platform-tools/adb.exe")
    system = binary(tmp_path / "system/adb.exe")
    emulator = binary(tmp_path / "emulator/vendor-adb.exe")
    monkeypatch.setenv("SWAS_ADB_PATH", str(env))
    address = "192.0.2.1:4567"
    shell.for_task(address, str(configured))
    shell.for_task(address)
    monkeypatch.delenv("SWAS_ADB_PATH")
    shell.for_task(address)
    adb.local.assert_called_once_with(tmp_path)
    bundled.unlink()
    shell.for_task(address)
    assert adb.local.call_count == 2
    adb.find.assert_not_called()
    system.unlink()
    adb.find.return_value = [online("other", env), online(address, emulator)]
    shell.for_task(address)
    adb.find.assert_called_once_with()
    paths = [configured, env, bundled, system, emulator]
    assert simulated.calls == [(shell.config, path, address) for path in paths]
    adb.find.return_value = [online(address, emulator)]
    assert shell.for_task("auto")._bound_serial == address
    assert simulated.calls[-1] == (shell.config, emulator, address)


@pytest.mark.parametrize("source", ["config", "env"])
def test_bad_explicit_path_never_falls_back(source, adb, simulated, tmp_path, monkeypatch):
    exe = binary(tmp_path / "platform-tools/adb.exe")
    for invalid in ("adb.exe", str(tmp_path / "missing/adb.exe"), str(binary(tmp_path / "other.exe"))):
        monkeypatch.setenv("SWAS_ADB_PATH", invalid if source == "env" else str(exe))
        with pytest.raises(Takeover, match="InvalidAdbPath"):
            device.MaaDevice(DeviceConfig()).for_task("auto", invalid if source == "config" else "")
    adb.find.assert_not_called()
    adb.local.assert_not_called()
    assert not simulated.calls


@pytest.mark.parametrize("key", ["ANDROID_HOME", "ANDROID_SDK_ROOT", "LOCALAPPDATA"])
def test_sdk_reused_after_broken_path_without_contacting_network(key, tmp_path, monkeypatch, adb):
    base = tmp_path / "Android/Sdk" if key == "LOCALAPPDATA" else tmp_path / "SDK"
    monkeypatch.setenv(key, str(tmp_path if key == "LOCALAPPDATA" else base))
    sdk = base / "platform-tools/adb.exe"
    sdk.parent.mkdir(parents=True)
    sdk.touch()
    broken = binary(tmp_path / "system/adb.exe")
    platform_tools._version.side_effect = lambda path: path != broken
    assert device._resolve_target("usb1", "") == (sdk, "usb1", None)
    with pytest.raises(Takeover, match="InvalidAdbPath"):
        device._resolve_target("usb1", str(broken))
    adb.find.assert_not_called()


@pytest.mark.parametrize("serial,code", [("auto", "NoAdbDevice"), ("usb1", "MissingPlatformTools")])
def test_task_never_prompts_or_installs_when_adb_missing(adb, simulated, serial, code):
    with pytest.raises(Takeover, match=code):
        device.MaaDevice(DeviceConfig()).for_task(serial)
    adb.find.assert_called_once_with()
    assert not simulated.calls


def test_worker_connects_only_after_requirements_and_never_switches(tmp_path, monkeypatch):
    shell = device.MaaDevice(DeviceConfig())
    shell.handle_common_popups = True
    calls = []
    bound = device.MaaDevice(DeviceConfig())
    result = SimpleNamespace(succeeded=False)
    resource = SimpleNamespace(post_ocr_model=lambda _: SimpleNamespace(wait=lambda: result))
    bound.runtime = SimpleNamespace(resource=resource)

    def factory(config, path, serial, *, discovered=None):
        calls.append((config, path, serial))
        return bound

    monkeypatch.setattr(shell, "from_adb", factory)
    address = "example:1234"
    with pytest.raises(Takeover, match="MissingPlatformTools"):
        shell.for_task(address)
    exe = tmp_path / "platform-tools/adb.exe"
    exe.parent.mkdir()
    exe.touch()
    (tmp_path / "portable.lock.json").write_bytes((portable.ROOT / "portable.lock.json").read_bytes())
    with pytest.raises(Takeover, match="MissingOrInvalidOCR"):
        shell.for_task(address)
    assert calls == []
    monkeypatch.setattr(device, "checked_ocr", lambda root: tmp_path)
    with pytest.raises(Takeover, match="OCRLoadFailed"):
        shell.for_task(address)
    assert shell.runtime is None
    result.succeeded = True
    worker = shell.for_task(address)
    assert calls[-1] == (shell.config, exe, address)
    assert worker is bound and worker.handle_common_popups
    assert worker.for_task(address) is worker
    with pytest.raises(Takeover, match="DeviceChangedRestartWorker"):
        worker.for_task("another")
    assert len(calls) == 2


def choose(host, address, option="ChooseProfile"):
    host.config.init_task("IslandHarvest")
    host.config.cross_set("General", "GameDevice", "Serial", address)
    host.config.cross_set("General", "GameDevice", "DeviceChange", option)
    host._connect_profile(host.state)


@pytest.mark.parametrize("auto", [False, True])
def test_device_choice_is_specific_and_preserves_profile(scheduler, adb, simulated, tmp_path, auto):
    exe = binary(tmp_path / "platform-tools/adb.exe")

    def select(host, serial, option="ChooseProfile"):
        adb.find.return_value = [online(serial, exe)]
        choose(host, "auto" if auto else serial, option)

    store = scheduler.state
    select(scheduler, "first")
    receipt = store.save(replace(store.read(), crystal_refill_spent=15))
    restarted = Scheduler(scheduler.config_name)
    try:
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            select(restarted, "other", "KeepCurrent")
        assert restarted.config.GameDevice.DeviceChange == "ChooseProfile"
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            select(restarted, "third", "KeepCurrent")
        assert [c[2] for c in simulated.calls] == ["first"]
        select(restarted, "third", "KeepCurrent")
        assert [c[2] for c in simulated.calls] == ["first", "third"]
        assert restarted.config.GameDevice.DeviceChange == "ChooseProfile"
        assert restarted.state.read() == receipt
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            select(restarted, "first")
        assert [c[2] for c in simulated.calls] == ["first", "third"]
    finally:
        restarted.config.release()


@pytest.mark.parametrize("bound", [True, False])
def test_unsettled_ticket_blocks_transfer(scheduler, simulated, tmp_path, bound):
    binary(tmp_path / "platform-tools/adb.exe")
    if bound:
        choose(scheduler, "original")
    store = scheduler.state
    store.save(replace(store.read(), batch=active_ticket(getnow())))
    if bound:
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            choose(scheduler, "other")
    with pytest.raises(Takeover, match="ResolveBatchBeforeDeviceChange"):
        choose(scheduler, "other", "KeepCurrent")
    assert store.read().batch is not None
    assert len(simulated.calls) == int(bound)


def test_profile_uses_custom_adb_and_binds_only_after_ocr(scheduler, adb, simulated, tmp_path):
    exe = binary(tmp_path / "custom/adb.exe")
    scheduler.config.cross_set("General", "GameDevice", "AdbPath", str(exe))
    adb.find.return_value = [online("first", exe)]
    simulated.result.succeeded = False
    with pytest.raises(Takeover, match="OCRLoadFailed"):
        choose(scheduler, "auto")
    adb.find.assert_called_once_with(specified_adb=exe)
    simulated.result.succeeded = True
    choose(scheduler, "second")
    assert scheduler.device._bound_serial == "second"


def test_download_cache_must_match_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(portable, "KIT", tmp_path)
    store = tmp_path / "downloads"
    store.mkdir()
    artifact = store / "component.zip"
    artifact.write_bytes(b"original")
    expected = portable.digest(artifact)
    assert portable.fetch(artifact.name, "", expected) == artifact
    monkeypatch.setattr(portable, "urlopen", lambda *_a, **_kw: pytest.fail("no network"))
    artifact.write_bytes(b"changed")
    with pytest.raises(pytest.fail.Exception, match="no network"):
        portable.fetch(artifact.name, "https://example.invalid/component.zip", expected)
