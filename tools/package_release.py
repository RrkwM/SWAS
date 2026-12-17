"""Build the Windows portable ZIP from Git files, a clean conda package cache and pinned wheels."""

import argparse
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import cv2
import numpy as np

from tools.portable import BUILD, LOCK, ROOT, digest, unpack

TOP = {
    "gui.py",
    "deploy.localhost.yaml",
    "toolchain.lock.json",
    "portable.lock.json",
    "requirements.lock",
    "README.md",
    "docs/images/logo.png",
    "tools/portable.py",
    "tools/platform_tools.py",
}
DEV_EXCLUDED_PREFIXES = (
    "tests/",
    "module/config/probe/",
    "module/tasks/probe.py",
    "tools/verify.py",
    "tools/check_pipeline.py",
    "tools/bootstrap.py",
    "tools/index_screenshots.py",
    "AGENTS.md",
    "docs/phase",
    "docs/unattended.md",
    "docs/live_calibration",
    "docs/offline_screenshot_index.md",
    "docs/legacy_maasw_migration.md",
    "docs/reference_maafw_pipeline_v6.md",
    "docs/architecture_and_resource_map.md",
)
RUNTIME = {
    "python",
    "libffi",
    "libzlib",
    "libsqlite",
    "openssl",
    "libexpat",
    "liblzma",
    "bzip2",
    "vc14_runtime",
}


def copy(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def project(root, paths=None):
    if paths is None:
        paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    registry = json.loads((ROOT / "tools/ui_templates.json").read_bytes())
    templates = {"assets/resource/image/" + k: v for k, v in registry.items()}
    for name in paths:
        if not name:
            continue
        path = Path(name)
        if name in templates:
            if digest(ROOT / path) != templates[name]:
                raise ValueError(name)
        elif name not in TOP and not (
            (name.startswith(("module/", "sw_core/")) and path.suffix in (".py", ".json", ".yaml"))
            or (name.startswith("assets/resource/") and path.suffix == ".json")
        ):
            continue
        if name.startswith(DEV_EXCLUDED_PREFIXES):
            raise ValueError("Dev-only asset cannot enter release: " + name)
        copy(ROOT / path, root / path)
    if not (templates.keys() | TOP) <= set(paths):
        raise ValueError("Missing tracked files")
    copy(ROOT / "docs/portable.md", root / "START.md")


def runtime(root):
    target = root / "toolkit/python"
    conda = {}
    for file in (Path(sys.prefix) / "conda-meta").glob("*.json"):
        record = json.loads(file.read_bytes())
        if record["name"] in RUNTIME:
            conda[record["name"]] = record
    if set(conda) != RUNTIME or platform.python_version() != BUILD["python"]:
        raise ValueError("Use the Windows prefix created by tools/bootstrap.py")
    sources = []
    for name, record in sorted(conda.items()):
        pkg = Path(record["link"]["source"])
        prefix = (
            "https://conda.anaconda.org/conda-forge/win-64/",
            "https://repo.anaconda.com/pkgs/main/win-64/",
        )
        if record["url"] not in {base + Path(record["fn"]).name for base in prefix}:
            raise ValueError("Unexpected conda origin for " + name)
        hashes = {
            item["_path"]: item["sha256"]
            for item in json.loads((pkg / "info/paths.json").read_bytes())["paths"]
        }
        if record["sha256"] != LOCK["conda"][name]:
            raise ValueError("Unexpected build for " + name)
        sources.append(f"{name} {record['version']} {record['url']} {record['sha256']}")
        licenses = pkg / "info/licenses"
        if licenses.exists():
            shutil.copytree(licenses, root / "toolkit/licenses" / name)
        for entry in record["files"]:
            path = Path(entry)
            if (
                name == "python"
                and entry.startswith("Lib/")
                and path.parts[1]
                not in {"site-packages", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv"}
                and path.suffix not in (".pyc", ".pyo")
            ):
                output = target / path
            elif (
                entry.startswith("DLLs/")
                and path.suffix == ".pyd"
                and not path.name.startswith(("_test", "_tkinter", "xxlimited", "_ctypes_test"))
            ):
                output = target / path
            elif entry in {"python.exe", "python3.dll", "python312.dll", "LICENSE_PYTHON.txt"} or (
                entry.startswith("Library/bin/") and path.suffix == ".dll"
            ):
                output = target / path.name
            else:
                continue
            copy(pkg / path, output)
            if digest(output) != hashes[entry]:
                raise ValueError("Damaged conda file " + entry)
    (root / "toolkit/licenses/SOURCES.txt").write_text("\n".join(sources) + "\n", encoding="utf8")
    (target / "python312._pth").write_text(
        ".\nDLLs\nLib\nLib/site-packages\n../packages\n../../.\nimport site\n", encoding="ascii"
    )


def dependencies(root, cache):
    cache.mkdir(exist_ok=True, parents=True)
    for name, expected in LOCK["wheels"].items():
        wheel = cache / name
        if not wheel.exists():
            requirement = "==".join(name.split("-")[:2])
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "download",
                    "--no-deps",
                    "--only-binary=:all:",
                    "-d",
                    cache,
                    requirement,
                ],
                check=True,
            )
        if digest(wheel) != expected:
            raise ValueError("Wheel digest mismatch: " + name)
        with zipfile.ZipFile(wheel) as archive:
            unpack(archive, root / "toolkit/python/Lib/site-packages")


def launcher(root, tmp):
    logo = cv2.imdecode(
        np.frombuffer((ROOT / "docs/images/logo.png").read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED
    )
    height, width = logo.shape[:2]
    side = max(width, height)
    square = np.zeros((side, side, 4), dtype=np.uint8)
    y, x = (side - height) // 2, (side - width) // 2
    square[y : y + height, x : x + width] = logo
    icon = tmp / "swas.ico"
    sizes = (16, 32, 48, 64, 128, 256)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    data = bytearray()
    for size in sizes:
        png = cv2.imencode(".png", cv2.resize(square, (size, size), interpolation=cv2.INTER_AREA))[
            1
        ].tobytes()
        header += struct.pack(
            "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), 6 + 16 * len(sizes) + len(data)
        )
        data.extend(png)
    icon.write_bytes(header + data)
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run(
        [
            csc,
            "/nologo",
            "/codepage:65001",
            "/optimize+",
            "/target:exe",
            "/platform:x64",
            "/win32icon:" + str(icon),
            "/out:" + str(root / "SWAS.exe"),
            "/resource:" + str(ROOT / "tools/update.py") + ",update.py",
            ROOT / "tools/launcher.cs",
            ROOT / "tools/upgrade.cs",
        ],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--wheels", type=Path, default=Path.home() / ".cache/SWAS/release-build/wheels")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    filename = f"SWAS-v{LOCK['version']}-windows-x64.zip"
    with tempfile.TemporaryDirectory(dir=args.output) as tmp:
        root = Path(tmp) / "SWAS"
        project(root)
        runtime(root)
        dependencies(root, args.wheels)
        launcher(root, Path(tmp))
        archive = Path(tmp) / filename
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as out:
            for file in sorted(root.rglob("*")):
                if file.is_file():
                    out.write(file, file.relative_to(root.parent))
        target = args.output / filename
        archive.replace(target)
        helper = args.output / "SWAS-Update.exe"
        copy(root / "SWAS.exe", helper)
    summary = "".join(f"{digest(asset)}  {asset.name}\n" for asset in (target, helper))
    (args.output / "SHA256SUMS.txt").write_text(summary, encoding="ascii", newline="\n")
    print(summary, end="")


if __name__ == "__main__":
    main()
