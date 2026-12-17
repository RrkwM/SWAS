"""Exercise the actual Windows installer with synthetic ZIPs and a stubbed local version command."""

import hashlib
import io
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from sw_core.contracts import Takeover
from tools import package_release, portable
from tools import platform_tools as pt


def digest(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture
def sdk(monkeypatch):
    files = {name: name.encode() for name in pt.FILES}
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in files.items():
            archive.writestr("platform-tools/" + name, data)
        archive.writestr("platform-tools/other.exe", b"not required")
        archive.writestr("platform-tools/../../escape.txt", b"never extract this")
    body = stream.getvalue()
    monkeypatch.setattr(
        pt,
        "SPEC",
        dict(
            version="37.0.3",
            size=len(body),
            sha256=digest(body),
            files={k: digest(v) for k, v in files.items()},
        ),
    )
    monkeypatch.delenv("SWAS_ADB_DOWNLOAD", raising=False)
    monkeypatch.delenv("SWAS_ADB_PATH", raising=False)
    monkeypatch.setattr(pt, "emulator", Mock(return_value=None))
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT", "LOCALAPPDATA", "PATH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(pt, "_consent", Mock(return_value=True))
    version = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"Android Debug Bridge version 1.0.41"))
    monkeypatch.setattr(
        pt,
        "subprocess",
        SimpleNamespace(
            CREATE_NO_WINDOW=subprocess.CREATE_NO_WINDOW,
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
            run=version,
        ),
    )
    url = f"https://dl.google.com/android/repository/platform-tools_r{pt.SPEC['version']}-win.zip"
    response = io.BytesIO(body)
    response.status, response.url = 200, url
    http = Mock()
    http.open.return_value = response
    monkeypatch.setattr(pt, "build_opener", lambda *_: http)
    return SimpleNamespace(http=http, body=body, url=url, version=version, response=response)


def test_lock_and_packaging():
    assert set(pt.SPEC["files"]) == pt.FILES
    assert "tools/platform_tools.py" in package_release.TOP
    assert all(len(bytes.fromhex(value)) == 32 for value in [pt.SPEC["sha256"], *pt.SPEC["files"].values()])
    assert not any("platform-tools" in k for k in package_release.LOCK["native"])


@pytest.mark.parametrize("mode", ["normal", "--check", "--models-only"])
def test_launcher_prepares_adb_only_on_normal_start(tmp_path, sdk, monkeypatch, mode):
    monkeypatch.setattr(portable, "ROOT", tmp_path)
    monkeypatch.setattr(portable, "KIT", tmp_path / "toolkit")
    monkeypatch.setattr(portable, "validate", Mock())
    monkeypatch.setattr(portable, "models", Mock())
    monkeypatch.setattr(sys, "argv", ["tools/portable.py"] + ([] if mode == "normal" else [mode]))
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.chdir(tmp_path)
    lock = tmp_path / "portable.lock.json"
    lock.write_bytes(b"stand-in")
    folder = tmp_path / "toolkit/packages"
    folder.mkdir(parents=True)
    (folder / "version").write_text(portable.digest(lock), encoding="ascii")
    portable.main()
    if mode == "normal":
        assert pt.local(tmp_path) is not None
        portable.main()
        sdk.http.open.assert_called_once()
        pt._consent.assert_called_once()
    else:
        sdk.http.open.assert_not_called()
        pt._consent.assert_not_called()
        sdk.version.assert_not_called()
        pt.emulator.assert_not_called()


@pytest.mark.parametrize("kind", ["PATH", "SWAS_ADB_PATH", "bundled", "sdk"])
def test_prestart_reuses_existing_binary_before_any_network(tmp_path, sdk, monkeypatch, kind):
    exe = (
        tmp_path / "platform-tools/adb.exe"
        if kind == "bundled"
        else tmp_path / "existing/platform-tools/adb.exe"
    )
    exe.parent.mkdir(parents=True)
    exe.touch()
    if kind == "PATH":
        monkeypatch.setenv(kind, str(exe.parent))
    elif kind == "SWAS_ADB_PATH":
        monkeypatch.setenv(kind, str(exe))
    elif kind == "sdk":
        monkeypatch.setenv("ANDROID_HOME", str(exe.parent.parent))
    pt.prestart(tmp_path)
    sdk.version.assert_called_once()
    assert sdk.version.call_args.args == ([exe, "version"],)
    pt._consent.assert_not_called()
    sdk.http.open.assert_not_called()


@pytest.mark.parametrize("condition", ["cancel", "offline", "disabled", "invalid_override"])
def test_prestart_can_still_open_settings(tmp_path, sdk, monkeypatch, condition):
    if condition == "disabled":
        monkeypatch.setenv("SWAS_ADB_DOWNLOAD", "0")
    elif condition == "invalid_override":
        monkeypatch.setenv("SWAS_ADB_PATH", "invalid")
    elif condition == "offline":
        sdk.http.open.side_effect = TimeoutError()
    else:
        pt._consent.return_value = False
    pt.prestart(tmp_path)
    if condition != "offline":
        sdk.http.open.assert_not_called()
    if condition in {"disabled", "invalid_override"}:
        pt._consent.assert_not_called()
    assert not list(tmp_path.rglob("*.exe"))


def test_real_extraction_and_offline_reuse(tmp_path, sdk):
    custom = tmp_path / "platform-tools/custom.txt"
    custom.parent.mkdir()
    custom.write_bytes(b"keep")
    path = pt.acquire(tmp_path)
    sdk.http.open.assert_called_once_with(sdk.url, timeout=20)
    assert path.is_relative_to(tmp_path / "runtime/platform-tools")
    assert {p.name for p in path.parent.iterdir()} == pt.FILES
    assert custom.read_bytes() == b"keep"
    assert not list(tmp_path.rglob("escape.txt"))
    assert pt.local(tmp_path) == path == pt.acquire(tmp_path)
    pt._consent.assert_called_once_with()
    sdk.http.open.assert_called_once()
    for invocation in sdk.version.call_args_list:
        assert invocation.args == ([path, "version"],)
        assert invocation.kwargs["cwd"] == path.parent and not invocation.kwargs.get("shell")


@pytest.mark.parametrize("component", ["adb.exe", "AdbWinUsbApi.dll", "AdbWinApi.dll", "extra.dll"])
def test_cache_tamper_rejected_before_execution_and_repaired(tmp_path, sdk, component, monkeypatch):
    path = pt.acquire(tmp_path)
    (path.parent / component).write_bytes(b"bad")
    sdk.version.reset_mock()
    monkeypatch.setenv("PATH", str(path.parent))
    assert not pt.usable(tmp_path, path)
    assert pt.local(tmp_path) is None
    sdk.version.assert_not_called()
    monkeypatch.setattr(pt, "_download", lambda: sdk.body)
    fixed = pt.acquire(tmp_path)
    assert path != fixed and pt.local(tmp_path) == fixed


@pytest.mark.parametrize(
    "fault", ["short", "long", "digest", "file", "url", "invalid_zip", "timeout", "http"]
)
def test_bad_download_never_publishes_or_executes(tmp_path, sdk, fault):
    if fault == "short":
        sdk.response.truncate(23)
    elif fault == "long":
        pt.SPEC["size"] -= 1
    elif fault == "digest":
        pt.SPEC["sha256"] = "0" * 64
    elif fault == "file":
        pt.SPEC["files"]["AdbWinApi.dll"] = "0" * 64
    elif fault == "url":
        sdk.response.url = "http://dl.google.com/android"
    elif fault == "invalid_zip":
        body = b"no" * (len(sdk.body) // 2)
        pt.SPEC.update(size=len(body), sha256=digest(body))
        sdk.response.truncate(0)
        sdk.response.write(body)
        sdk.response.seek(0)
    elif fault == "timeout":
        sdk.http.open.side_effect = TimeoutError()
    elif fault == "http":
        sdk.response.status = 206
    with pytest.raises(Takeover, match="AdbInstallFailed"):
        pt.acquire(tmp_path)
    assert not list(tmp_path.rglob("*.exe"))
    sdk.version.assert_not_called()


def test_never_follow_redirects():
    with pytest.raises(ValueError, match="redirect"):
        pt._NoRedirect().redirect_request(None, None, 302, "", None, "https://example.invalid/sdk")


def test_inaccessible_path_skipped_for_installed_sdk(tmp_path, sdk, monkeypatch):
    good = tmp_path / "good/adb.exe"
    good.parent.mkdir()
    good.touch()
    original = Path.is_file

    def checked(path):
        if path.parent.name == "denied":
            raise PermissionError
        return original(path)

    monkeypatch.setattr(Path, "is_file", checked)
    monkeypatch.setenv("PATH", f"{tmp_path / 'denied'};{good.parent}")
    assert pt.local(tmp_path) == good
    sdk.version.assert_called_once()
    sdk.http.open.assert_not_called()


@pytest.mark.parametrize("part", ["runtime", "platform-tools", ".install.lock"])
def test_redirected_cache_rejected_before_write(tmp_path, sdk, monkeypatch, part):
    monkeypatch.setattr(Path, "is_junction", lambda path: path.name == part)
    with pytest.raises(Takeover, match="AdbInstallFailed"):
        pt.acquire(tmp_path)
    assert not (tmp_path / "runtime").exists()
    sdk.http.open.assert_not_called()


def test_concurrent_worker_cannot_install_or_prompt_twice(tmp_path, sdk):
    import msvcrt

    home = pt._home(tmp_path)
    home.mkdir(parents=True)
    with (home / ".install.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        with pytest.raises(Takeover, match="AdbInstallBusy"):
            pt.acquire(tmp_path)
    pt._consent.assert_not_called()
    sdk.http.open.assert_not_called()


@pytest.mark.parametrize("fault", ["timeout", "exit", "other"])
def test_local_version_probe_rejects_unusable_executable(tmp_path, sdk, fault):
    path = tmp_path / "adb.exe"
    path.touch()
    if fault == "timeout":
        sdk.version.side_effect = subprocess.TimeoutExpired("version", 4)
    elif fault == "exit":
        sdk.version.return_value.returncode = 1
    else:
        sdk.version.return_value.stdout = b"something else"
    assert not pt.usable(tmp_path, path)
    sdk.version.assert_called_once()
    sdk.http.open.assert_not_called()


@pytest.mark.parametrize(
    ("choices", "approved"), [([1], False), ([2], False), ([7, 2], False), ([7, 6], True)]
)
def test_explicit_consent_or_cancel(monkeypatch, choices, approved):
    dialog = Mock(side_effect=choices)
    browser = Mock()
    monkeypatch.setattr("ctypes.windll.user32.MessageBoxW", dialog)
    monkeypatch.setattr(pt.os, "startfile", browser)
    assert pt._consent() is approved
    assert pt.LICENSE in dialog.call_args.args[1]
    assert dialog.call_args.args[3] & 0x200
    if 7 in choices:
        browser.assert_called_once_with(pt.LICENSE)
    else:
        browser.assert_not_called()
