"""Prepare ADB before the Windows launcher opens the WebUI. Never enumerate devices here."""

import hashlib
import io
import json
import os
import sqlite3
import stat
import subprocess
import tempfile
import time
import zipfile
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener
from uuid import uuid4

from sw_core.contracts import Takeover

SPEC = json.loads(Path(__file__).resolve().parents[1].joinpath("portable.lock.json").read_bytes())[
    "platform_tools"
]
LICENSE = "https://developer.android.com/studio/terms"
FILES = {"adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt", "source.properties"}


def _home(root):
    return root / "runtime/platform-tools"


def _direct(path):
    """Reject redirects even before creating a cache or opening its lock."""
    try:
        return not path.is_symlink() and not path.is_junction() and path.resolve() == path
    except (OSError, RuntimeError):
        return False


def _verified(folder):
    try:
        if folder.is_symlink() or folder.is_junction() or set(SPEC["files"]) != FILES:
            return False
        if {file.name for file in folder.iterdir()} != FILES:
            return False
        for name, digest in SPEC["files"].items():
            file = folder / name
            if file.is_symlink() or not file.is_file():
                return False
            with file.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    return False
        return True
    except OSError:
        return False


def _version(exe):
    # "version" is local to the client. Never use "devices" or start a server to test the binary.
    try:
        result = subprocess.run(
            [exe, "version"],
            cwd=exe.parent,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=4,
            check=False,
        )
        return result.returncode == 0 and b"android debug bridge version" in (result.stdout or b"").lower()
    except (OSError, subprocess.TimeoutExpired):
        return False


def usable(root, exe):
    try:
        if not exe.is_absolute() or exe.suffix.lower() != ".exe" or not exe.is_file():
            return False
        home = _home(root)
        if exe.is_relative_to(home) or exe.resolve().is_relative_to(home):
            if exe.name.lower() != "adb.exe" or not _direct(exe.parent) or not _verified(exe.parent):
                return False
        return _version(exe)
    except (OSError, RuntimeError):
        return False


def _installed(root):
    home = _home(root)
    if not _direct(home):
        return None
    for folder in home.glob(SPEC["version"] + "-*"):
        exe = folder / "adb.exe"
        if usable(root, exe):
            return exe
    return None


def local(root):
    """Skip broken implicit candidates. Do not use the working directory or run command scripts."""
    paths = [root / "platform-tools/adb.exe"]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        paths.append(Path(entry.strip('"')) / "adb.exe")
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT", "LOCALAPPDATA"):
        if folder := os.environ.get(var):
            sdk = Path(folder) / "Android/Sdk" if var == "LOCALAPPDATA" else Path(folder)
            paths.append(sdk / "platform-tools/adb.exe")
    for exe in dict.fromkeys(paths):
        if usable(root, exe):
            return exe
    return _installed(root)


def emulator(root):
    """Search installed emulator binaries without using the Maa device discovery API."""
    from alasio.device.search.windows import EmulatorSearchWindows

    try:
        for item in EmulatorSearchWindows().all_adb_binaries:
            path = Path(str(item))
            if usable(root, path):
                return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _configured(root):
    """Skip global setup only if every profile already has a working private override."""
    from msgspec import DecodeError
    from msgspec.msgpack import decode

    configured = False
    for db in (root / "config").glob("*.db"):
        if db.name.lower() == "gui.db" or not _direct(db):
            continue
        try:
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
                row = conn.execute(
                    'SELECT value FROM config WHERE task=? AND "group"=?', ("General", "GameDevice")
                ).fetchone()
            settings = decode(row[0]) if row else {}
            path = settings.get("AdbPath") if isinstance(settings, dict) else None
            if not isinstance(path, str) or not path.strip():
                return False
            exe = Path(path.strip())
            if exe.name.lower() != "adb.exe" or not usable(root, exe):
                return False
            configured = True
        except sqlite3.OperationalError:
            # Host databases without a config table are not game profiles.
            continue
        except (OSError, sqlite3.Error, DecodeError, ValueError, TypeError):
            return False
    return configured


def prestart(root):
    """Only normal SWAS.exe startup may request a download. Keep settings accessible on failure."""
    print("SWAS | 正在检查本机 ADB…", flush=True)
    explicit = os.environ.get("SWAS_ADB_PATH", "").strip()
    if explicit:
        path = Path(explicit)
        if path.name.lower() != "adb.exe" or not usable(root, path):
            print("SWAS_ADB_PATH 无效，请更正或清空后重新启动 SWAS。", flush=True)
            return
    elif not (local(root) or _configured(root) or emulator(root)):
        try:
            acquire(root)
        except Takeover:
            print("本次继续打开设置。游戏任务需要可用的 ADB，重启 SWAS 可重新检查。", flush=True)
        return
    print("SWAS | 检测到可用 ADB，直接复用。", flush=True)


def _consent():
    import ctypes

    message = (
        "此电脑未找到可用的 ADB。SWAS 需要它来连接安卓设备。\n\n"
        f"是否同意 Google 的 Android SDK 许可条款，并从 Google 下载 Platform-Tools "
        f"{SPEC['version']}（约 {SPEC['size'] / 1024**2:.1f} MB）？\n"
        "仅安装到 SWAS 目录，不修改系统设置。\n\n"
        "「是」我已阅读并同意，开始下载\n「否」在浏览器中查看许可条款\n「取消」跳过下载，打开设置\n\n"
        + LICENSE
    )
    # Yes / No / Cancel, default Cancel. Closing the window never implies consent.
    while True:
        choice = ctypes.windll.user32.MessageBoxW(None, message, "SWAS · 连接安卓设备", 0x10000 | 0x200 | 3)
        if choice != 7:
            return choice == 6
        os.startfile(LICENSE)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Unexpected redirect")


def _download():
    url = f"https://dl.google.com/android/repository/platform-tools_r{SPEC['version']}-win.zip"
    deadline = time.monotonic() + 90
    body = bytearray()
    with build_opener(_NoRedirect).open(url, timeout=20) as response:
        if response.status != 200 or response.url != url:
            raise ValueError("Unexpected download response")
        while chunk := response.read1(256 * 1024):
            if len(body) + len(chunk) > SPEC["size"] or time.monotonic() > deadline:
                raise ValueError("Download limit exceeded")
            body.extend(chunk)
    return body


def _install(home, body):
    if len(body) != SPEC["size"] or hashlib.sha256(body).hexdigest() != SPEC["sha256"]:
        raise ValueError("Invalid archive")
    # The destination names are constants. Never extract any other SDK utility or archive path.
    with tempfile.TemporaryDirectory(dir=home) as tmp, zipfile.ZipFile(io.BytesIO(body)) as bundle:
        stage = Path(tmp) / "bin"
        stage.mkdir()
        for name in FILES:
            [entry] = [i for i in bundle.infolist() if i.filename == "platform-tools/" + name]
            if stat.S_ISLNK(entry.external_attr >> 16) or entry.file_size > 16 * 1024**2:
                raise ValueError("Invalid component")
            (stage / name).write_bytes(bundle.read(entry))
        if not _verified(stage):
            raise ValueError("Invalid payload")
        target = home / (SPEC["version"] + "-" + uuid4().hex[:12])
        stage.rename(target)
        return target / "adb.exe"


def acquire(root):
    if os.name != "nt" or os.environ.get("SWAS_ADB_DOWNLOAD") == "0":
        print("未找到可用 ADB，自动下载已关闭。请在游戏设备中指定 adb.exe 路径。", flush=True)
        raise Takeover("MissingPlatformTools")
    import msvcrt

    try:
        home = _home(root)
        lockfile = home / ".install.lock"
        if not _direct(home.parent) or not _direct(home) or not _direct(lockfile):
            raise ValueError("Invalid cache path")
        home.mkdir(parents=True, exist_ok=True)
        with lockfile.open("a+b") as lock:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                print("另一个进程正在准备 ADB，请稍后重新启动 SWAS。", flush=True)
                raise Takeover("AdbInstallBusy") from exc
            if existing := _installed(root):
                return existing
            print("未找到可用 ADB，请在运行 SWAS 的电脑上确认 Google 许可条款。", flush=True)
            if not _consent():
                print("已取消下载。", flush=True)
                raise Takeover("AdbDownloadCancelled")
            print("正在从 Google 下载并校验 Android SDK Platform-Tools…", flush=True)
            path = _install(home, _download())
            if not usable(root, path):
                raise ValueError("Invalid ADB")
            print("SWAS | ADB 已就绪。", flush=True)
            return path
    except (OSError, ValueError, HTTPException, zipfile.BadZipFile) as exc:
        print(
            "ADB 下载、校验或安装失败。请检查 dl.google.com 网络连接及目录写入权限后重新启动 SWAS，"
            "也可在游戏设备中指定已有的 adb.exe 路径。",
            flush=True,
        )
        raise Takeover("AdbInstallFailed") from exc
