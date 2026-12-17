"""First-run installer for the portable Windows distribution. No device discovery or input."""

import argparse
import hashlib
import importlib
import json
import os
import platform
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "toolkit"
LOCK = json.loads((ROOT / "portable.lock.json").read_bytes())
BUILD = json.loads((ROOT / "toolchain.lock.json").read_bytes())
HOST = BUILD["alasio"]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(name, url, expected):
    """Cache only complete, verified upstream artifacts. Also accepts pre-positioned files."""
    folder = KIT / "downloads"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if path.is_file() and digest(path) == expected:
        return path
    print(f"Downloading {name} ...", flush=True)
    request = Request(url, headers={"User-Agent": "SWAS-Windows/" + LOCK["version"]})
    for attempt in range(3):
        try:
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                part = Path(tmp) / "payload"
                with urlopen(request, timeout=45) as response, part.open("wb") as target:
                    if not response.url.startswith("https://"):
                        raise ValueError("Expected HTTPS")
                    shutil.copyfileobj(response, target)
                if digest(part) != expected:
                    raise ValueError("SHA256 mismatch for " + name)
                part.replace(path)
                return path
        except OSError:
            if attempt == 2:
                print("Manual download:", url, "-> toolkit/downloads/" + name)
                raise


def unpack(archive, dest, prefix="", only=None):
    for member in archive.infolist():
        if member.is_dir() or not member.filename.startswith(prefix):
            continue
        name = member.filename[len(prefix) :]
        if only and not name.startswith(only):
            continue
        path = dest / name
        if not path.resolve().is_relative_to(dest.resolve()) or ":" in name or "\\" in name:
            raise ValueError("Invalid package path")
        path.parent.mkdir(exist_ok=True, parents=True)
        with archive.open(member) as source, path.open("xb") as target:
            shutil.copyfileobj(source, target)


def host_digest(root):
    result = hashlib.sha256()
    for path in sorted((root / "alasio").rglob("*")):
        name = path.relative_to(root)
        if not path.is_file() or "deploy_data" in name.parts or name.suffix == ".pyc":
            continue
        result.update(name.as_posix().encode() + b"\0" + bytes.fromhex(digest(path)))
    return result.hexdigest()


def prepare():
    version = LOCK["frontend"]["version"]
    name = f"alasio-{version}-py3-none-any.whl"
    frontend = fetch(
        name,
        f"https://github.com/LmeSzinc/Alasio/releases/download/v{version}/{name}",
        LOCK["frontend"]["sha256"],
    )
    commit = HOST["commit"]
    src = fetch(
        f"Alasio-{commit}.zip",
        f"https://codeload.github.com/LmeSzinc/Alasio/zip/{commit}",
        LOCK["host_archive"],
    )
    wheels = [fetch(url.rsplit("/", 1)[1], url, sha) for url, sha in LOCK["native"].items()]
    with tempfile.TemporaryDirectory(dir=KIT) as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(src) as archive:
            unpack(archive, root, f"Alasio-{commit}/", "alasio/")
        if host_digest(root) != HOST["package_sha256"]:
            raise ValueError("Alasio source does not match toolchain.lock.json")
        with zipfile.ZipFile(frontend) as archive:
            unpack(archive, root, only="alasio/deploy_data/frontend")
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as archive:
                unpack(archive, root)
        (root / "version").write_text(digest(ROOT / "portable.lock.json"), encoding="ascii")
        root.rename(KIT / "packages")


def models():
    folder = KIT / "ocr"
    folder.mkdir(parents=True, exist_ok=True)
    commit = LOCK["ocr"]["commit"]
    for name, sha in LOCK["ocr"]["files"].items():
        file = folder / name
        if file.is_file() and digest(file) == sha:
            continue
        url = f"https://raw.githubusercontent.com/MaaXYZ/MaaCommonAssets/{commit}/OCR/ppocr_v5/zh_cn/{name}"
        cached = fetch(name, url, sha)
        cached.replace(file)


def validate():
    from alasio.config.entry.loader import ModLoader
    from alasio.deploy.pack.decode_manifest import PackDecodeManifest
    from alasio.ext.path import PathStr
    from maa.define import LoggingLevelEnum
    from maa.library import Library
    from maa.resource import Resource
    from maa.tasker import Tasker

    from module.main import Scheduler

    location = KIT / "packages"
    if host_digest(location) != HOST["package_sha256"]:
        raise ValueError("Alasio source check failed")
    manifest = PackDecodeManifest((location / "alasio/deploy_data/frontend-manifest.pack").read_bytes())
    manifest.validate()
    for name, ref in manifest.files.items():
        body = (location / name).read_bytes()
        if len(body) != ref.size or hashlib.sha1(body).digest() != ref.sha1:
            raise ValueError("Alasio frontend check failed")
    if platform.python_version() != BUILD["python"] or Library.version() != "v" + BUILD["maafw"]["version"]:
        raise ValueError("Unexpected runtime")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir(ROOT / "runtime/maa")
    resource = Resource()
    if not resource.post_bundle(ROOT / "assets/resource").wait().succeeded:
        raise ValueError("Cannot load SWAS resources")
    if not resource.post_ocr_model(KIT / "ocr").wait().succeeded:
        raise ValueError("Cannot load OCR")
    loader = ModLoader(root=PathStr.new(str(ROOT)))
    entries = [k for k, _ in loader.self_mod.iter_task_scheduler_group()]
    if not all(callable(getattr(Scheduler, key)) for key in entries) or loader.self_mod.name != "SWAS":
        raise ValueError("Incomplete task index")
    print(
        f"SWAS {LOCK['version']} OK | Python {platform.python_version()} | Maa {Library.version()} | "
        f"{len(manifest.files)} frontend files | {len(resource.node_list)} pipeline nodes | "
        f"{len(entries)} scheduler entries | OCR OK",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--models-only", action="store_true", help="For development environments")
    args = parser.parse_args()
    os.chdir(ROOT)
    KIT.mkdir(exist_ok=True)
    if args.models_only:
        models()
        return
    marker = KIT / "packages/version"
    fresh = not marker.exists()
    if fresh:
        prepare()
    if marker.read_text(encoding="ascii") != digest(ROOT / "portable.lock.json"):
        raise ValueError("Different package version. Extract to a new folder.")
    models()
    # The embedded interpreter can cache a negative import before the first install.
    sys.path.insert(0, str(KIT / "packages"))
    importlib.invalidate_caches()
    validate()
    # Also reached in the same boot by the v0.1.1 launcher after an automatic upgrade.
    # The updater's staged --check must never prompt, download ADB or inspect profiles.
    if not args.check:
        from tools.platform_tools import prestart

        prestart(ROOT)


if __name__ == "__main__":
    main()
