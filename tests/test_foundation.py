"""Checks for the pinned library, offline policies and phase boundaries."""

import ast
import hashlib
import importlib
import json
import platform
import shutil
import subprocess
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

import pytest
import yaml
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "module/config"


def test_install():
    """P0-01. Verify installed code as well as release labels and static assets."""
    lock = json.loads((ROOT / "toolchain.lock.json").read_text(encoding="utf8"))
    assert sysconfig.get_platform() == lock["platform"]
    assert platform.python_version() == lock["python"]
    from maa.library import Library

    assert Version(metadata.version("maafw")) == Version(lock["maafw"]["version"]) == Version("6.0.0")
    assert Library.version() == "v6.0.0"
    for line in (ROOT / "requirements.lock").read_text(encoding="utf8").splitlines():
        if line and not line.startswith("#"):
            package, version = line.split("==")
            assert Version(metadata.version(package)) == Version(version), package
    dist = metadata.distribution("alasio")
    assert dist.version == lock["alasio"]["version"]
    digest = hashlib.sha256()
    for path in sorted(dist.files):
        if path.parts[0] == "alasio" and "deploy_data" not in path.parts and path.suffix != ".pyc":
            digest.update(path.as_posix().encode() + b"\0" + hashlib.sha256(path.read_binary()).digest())
    assert digest.hexdigest() == lock["alasio"]["package_sha256"]
    for name in (
        "alasio.backend.backend",
        "alasio.backend.app.asgi",
        "alasio.config_dev.gen_index",
        "alasio.base.scheduler.scheduler",
        "alasio.device.base",
        "alasio.deploy_dev.wheel.cli",
        "msgspec",
        "msgspecerror",
        "cv2",
        "numpy",
        "sqlite3",
        "ssl",
        "ruff",
        "isort",
        "playwright.sync_api",
        "trio",
        "starlette",
        "hypercorn",
        "httpx2",
    ):
        importlib.import_module(name)

    from alasio.deploy.pack.decode_manifest import PackDecodeManifest

    manifest = PackDecodeManifest(dist.locate_file("alasio/deploy_data/frontend-manifest.pack").read_bytes())
    manifest.validate()
    assert "alasio/deploy_data/frontend/index.html" in manifest.files
    for name, ref in manifest.files.items():
        data = dist.locate_file(name).read_bytes()
        assert len(data) == ref.size and hashlib.sha1(data).digest() == ref.sha1, name
    print(f"Alasio {dist.version}, verified frontend files: {len(manifest.files)}")


def test_self_mod_contract():
    from alasio.base.scheduler.scheduler import AlasioScheduler
    from alasio.config.entry.loader import ModLoader
    from alasio.ext.path import PathStr

    from module.main import Scheduler

    loader = ModLoader(root=PathStr.new(str(ROOT)))
    assert loader.self_mod.name == "SWAS"
    assert issubclass(Scheduler, AlasioScheduler)
    assert "run" not in Scheduler.__dict__
    tasks = list(loader.self_mod.iter_task_scheduler_group())
    names = {name for name, _ in tasks}
    assert names == {
        "RestartDevice",
        "RestartGame",
        "FarmAmeriaLucky",
        "FarmDimension",
        "FarmEnergyDump",
        "IslandHarvest",
        "DailyFreebies",
        "ArenaNPC",
        "WorldBoss",
        "GuildMaze",
        "DailyMission",
        "FarmDailyGap",
        "MagicShopIsland",
        "MagicShopGuild",
        "ExchangeShopWeekly",
        "ExchangeShopMonthly",
        "WeeklyCraft",
        "ToA",
        "GuildNPC",
        "GuildSubjugation",
        "FarmSpecialMonster",
        "ScoutBattle",
    }
    assert all(callable(getattr(Scheduler, name)) for name in names | {"StopGame", "StopDevice", "GotoMain"})
    for path in CONFIG.rglob("*.json"):
        json.loads(path.read_text(encoding="utf8"))
    index = json.loads((CONFIG / "_index/task.index.json").read_text(encoding="utf8"))
    assert "Diagnostics" not in index["_global_bind"]["group"]
    assert index["_global_bind"]["group"]["GameDevice"]["task"] == "General"


def assert_phase_scope(root):
    assert not (root / "interface.json").exists()
    for path in (root / "assets").rglob("*"):
        if path.is_file():
            key = path.relative_to(root / "assets")
            assert (
                key.as_posix() in {"resource/default_pipeline.json", "resource/manifest.json"}
                or (key.is_relative_to("resource/manifest") and key.suffix == ".json")
                or (key.is_relative_to("resource/pipeline") and key.suffix == ".json")
                or (key.is_relative_to("resource/image") and key.suffix == ".png")
            ), "assets"


@pytest.mark.parametrize("filename", ["example.jsonc", "example.png", "example.onnx"])
def test_phase_guard_rejects_assets(tmp_path, filename):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / filename).touch()
    with pytest.raises(AssertionError, match="assets"):
        assert_phase_scope(tmp_path)


def test_offline_boundaries(tmp_path, monkeypatch):
    from alasio.ext import env
    from alasio.ext.path import PathStr

    from module.main import Scheduler

    monkeypatch.setattr(env, "PROJECT_ROOT", PathStr.new(str(tmp_path)))
    assert_phase_scope(ROOT)
    assert Scheduler("Boundary").device.runtime is None
    for file in (ROOT / "gui.py", *(ROOT / "module").rglob("*.py"), *(ROOT / "sw_core").rglob("*.py")):
        assert_offline_source(file.read_bytes(), file.relative_to(ROOT).as_posix())


def assert_offline_source(source, filename):
    core = filename.startswith("sw_core/")
    blocked = ("adb", "subprocess", "socket", "time.sleep", "os.system")
    if core:
        blocked += ("alasio", "module")
    elif filename not in {"module/main.py", "module/device.py"}:
        blocked += ("alasio.device",)
    if filename not in {"sw_core/maa.py", "module/device.py"}:
        blocked += ("maa",)
    for node in ast.walk(ast.parse(source, filename=filename)):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            prefix = node.module + "." if isinstance(node, ast.ImportFrom) and node.module else ""
            for alias in node.names:
                assert not (prefix + alias.name).startswith(blocked), filename
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if filename != "module/device.py":
            assert name not in {"from_adb", "AdbController", "find_adb_devices"}, filename
        assert name not in {"sleep", "system", "connect", "screencap", "click", "swipe"}, filename
        if name == "task_call":
            assert any(
                k.arg == "force_call" and isinstance(k.value, ast.Constant) and k.value.value is False
                for k in node.keywords
            ), filename


@pytest.mark.parametrize(
    "source",
    [
        "from alasio import device as adapter",
        "from time import sleep as pause\npause(5)",
        "config.task_call('ArenaNPC')",
    ],
)
def test_phase_guard_rejects_indirect_calls(source):
    with pytest.raises(AssertionError, match="example"):
        assert_offline_source(source, "example")


@pytest.mark.parametrize("source", ["from alasio import logger", "from module.device import MaaDevice"])
def test_core_never_imports_host(source):
    with pytest.raises(AssertionError, match="sw_core"):
        assert_offline_source(source, "sw_core/sample.py")


@pytest.mark.parametrize(
    "section, field, value",
    [
        ("Adb", "AutoConnect", True),
        ("Adb", "ReplaceAdb", True),
        ("Adb", "InstallUiautomator2", True),
        ("Ocr", "UseOcrServer", True),
        ("Ocr", "StartOcrServer", True),
        ("Misc", "DiscordRichPresence", True),
        ("RemoteAccess", "EnableRemoteAccess", True),
        ("Update", "AutoUpdate", True),
        ("Update", "AutoRestartTime", "03:50"),
        ("Backend", "Host", "0.0.0.0"),
        ("Backend", "Password", ""),
    ],
)
def test_deploy_rejects_unsafe_changes(tmp_path, section, field, value):
    # Importing gui patches process-wide settings, so exercise it in a subprocess.
    shutil.copy2(ROOT / "deploy.localhost.yaml", tmp_path)
    check = [
        sys.executable,
        "-c",
        "import gui,sys,pathlib; gui.check_offline(pathlib.Path(sys.argv[1]))",
        str(tmp_path),
    ]
    subprocess.run(check, cwd=ROOT, check=True)
    file = tmp_path / "config/deploy.yaml"
    previous = file.read_bytes()
    subprocess.run(check, cwd=ROOT, check=True)
    assert file.read_bytes() == previous
    data = yaml.safe_load(previous)
    data[section][field] = value
    file.write_text(yaml.safe_dump(data), encoding="utf8")
    result = subprocess.run(check, cwd=ROOT, capture_output=True, check=False)
    assert result.returncode != 0 and b"README.md" in result.stderr


def test_gui_rejects_root_and_host_overrides(tmp_path):
    for arg in ("--host", "--root"):
        result = subprocess.run(
            [sys.executable, str(ROOT / "gui.py"), arg, "invalid"],
            cwd=tmp_path,
            capture_output=True,
            check=False,
            timeout=8,
        )
        assert result.returncode == 2 and b"unrecognized arguments" in result.stderr
    assert not (tmp_path / "config").exists()


def test_index_uses_names_only(tmp_path, capsys, monkeypatch):
    from tools.index_screenshots import classify, report

    album = tmp_path / "debug/daily-not-for-publication"
    album.mkdir(parents=True)
    for name in ("001_rta.png", "011_gw.png", "127_refill.png", "127_refill.jpg", "060_tower.png"):
        (album / name).touch()
    for file in album.glob("*.png"):
        if file.stem.endswith(("rta", "gw")):
            assert classify(file.relative_to(tmp_path), set())[1] == "隔离"
    for folder in ("tower-example/hard_seg", "review-local/check", "unknown-example"):
        assert classify(Path("debug", folder, "001_rta.png"), set())[1] == "隔离"
    monkeypatch.setattr(Path, "open", lambda *a, **kw: pytest.fail("opened image file"))
    report(tmp_path)
    output = capsys.readouterr().out
    assert "not-for-publication" not in output and "refill" not in output
    assert "| `daily-*` | 0 | 1 | 0 | 1 | 0 | 2 | 1 | 5 |" in output
