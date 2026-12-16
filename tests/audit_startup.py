"""Imported only under a disposable test root for the supervisor and spawned Python processes."""

import sys
from pathlib import Path

EVENTS = Path(__file__).with_name("events.txt")


def record(message):
    with EVENTS.open("a", encoding="ascii") as stream:
        stream.write(message + "\n")


def guard(event, args):
    if event == "ctypes.dlsym":
        if not str(args[1]).startswith("MaaToolkitAdbDeviceFind"):
            return
    elif event == "socket.connect":
        address = args[1]
        if not isinstance(address, tuple) or (
            address[0] in {"::1", "127.0.0.1", "localhost"} and address[1] not in {5037, 5555}
        ):
            return
    elif event in {"subprocess.Popen", "os.system", "os.spawn", "os.exec", "os.rename", "os.remove", "open"}:
        target = str(args[:2]).lower()
        if not any(part in target for part in ("adb.exe", "adb ", "adbutils", "uiautomator", "maaframework")):
            return
    else:
        return
    record(event)
    raise PermissionError("Unexpected device or network operation during offline startup")


sys.addaudithook(guard)
record("attached")
