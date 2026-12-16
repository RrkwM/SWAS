"""Distribution guards. All controller calls use a memory double, never a device."""

from types import SimpleNamespace

import pytest
from alasio.base.timer import getnow
from alasio.device.config import DeviceConfig
from msgspec.structs import replace

from module import device
from module.main import Scheduler
from sw_core.contracts import Takeover
from tests.memory import active_ticket
from tests.test_scheduler import scheduler as scheduler
from tools import portable


@pytest.mark.parametrize("serial", ["", " ", "Auto", "AUTO", "two devices", "-d", "x&y", "a\nb"])
def test_explicit_device_required(serial):
    shell = device.MaaDevice(DeviceConfig())
    with pytest.raises(Takeover, match="ExplicitDeviceRequired"):
        shell.for_task(serial)
    assert shell.runtime is None


def test_worker_connects_only_after_requirements_and_never_switches(tmp_path, monkeypatch):
    monkeypatch.setattr(device, "ROOT", tmp_path)
    monkeypatch.delenv("SWAS_ADB_PATH", raising=False)
    shell = device.MaaDevice(DeviceConfig())
    shell.handle_common_popups = True
    calls = []
    bound = device.MaaDevice(DeviceConfig())
    result = SimpleNamespace(succeeded=False)
    resource = SimpleNamespace(post_ocr_model=lambda _: SimpleNamespace(wait=lambda: result))
    bound.runtime = SimpleNamespace(resource=resource)

    def factory(config, path, serial):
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


def test_device_choice_is_specific_and_preserves_profile(scheduler, monkeypatch):
    calls = []

    def connect(self, address):
        calls.append(address)
        return self

    store = scheduler.state
    monkeypatch.setattr(device.MaaDevice, "for_task", connect)
    choose(scheduler, "first")
    receipt = store.save(replace(store.read(), crystal_refill_spent=15))
    restarted = Scheduler(scheduler.config_name)
    try:
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            choose(restarted, "other", "KeepCurrent")
        assert restarted.config.GameDevice.DeviceChange == "ChooseProfile"
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            choose(restarted, "third", "KeepCurrent")
        assert calls == ["first"]
        choose(restarted, "third", "KeepCurrent")
        assert calls == ["first", "third"]
        assert restarted.config.GameDevice.DeviceChange == "ChooseProfile"
        assert restarted.state.read() == receipt
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            choose(restarted, "first")
        assert calls == ["first", "third"]
    finally:
        restarted.config.release()


@pytest.mark.parametrize("bound", [True, False])
def test_unsettled_ticket_blocks_transfer(scheduler, monkeypatch, bound):
    if bound:
        monkeypatch.setattr(device.MaaDevice, "for_task", lambda self, _: self)
        choose(scheduler, "original")
    store = scheduler.state
    store.save(replace(store.read(), batch=active_ticket(getnow())))
    monkeypatch.setattr(device.MaaDevice, "for_task", lambda *_: pytest.fail("unexpected connection"))
    if bound:
        with pytest.raises(Takeover, match="ChooseDeviceProfile"):
            choose(scheduler, "other")
    with pytest.raises(Takeover, match="ResolveBatchBeforeDeviceChange"):
        choose(scheduler, "other", "KeepCurrent")
    assert store.read().batch is not None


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
