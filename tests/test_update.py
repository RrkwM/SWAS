"""Updater checks run entirely against memory releases and disposable Windows installations."""

import hashlib
import io
import json
import os
import subprocess
import zipfile
from pathlib import Path

import pytest

from tools import update

PAYLOAD = b"SWAS"
URL = update.ASSETS + "/v0.1.1/SWAS-v0.1.1-windows-x64.zip"


def release():
    return dict(
        tag_name="v0.1.1",
        draft=False,
        prerelease=False,
        assets=[
            dict(
                name=URL.split("/")[-1],
                state="uploaded",
                browser_download_url=URL,
                size=len(PAYLOAD),
                digest="sha256:" + hashlib.sha256(PAYLOAD).hexdigest(),
            )
        ],
    )


def serve(monkeypatch, data, payload=PAYLOAD):
    def request(url, timeout):
        if url == update.API:
            return io.BytesIO(json.dumps(data).encode())
        assert url == URL
        return io.BytesIO(payload)

    monkeypatch.setattr(update, "request", request)


@pytest.mark.parametrize("tag", ["v0.1.0", "v0.1.1", "v0.1.9"])
def test_no_downgrade_even_when_latest_points_back(monkeypatch, tag):
    serve(monkeypatch, {**release(), "tag_name": tag})
    assert update.latest("0.1.10") is None


@pytest.mark.parametrize(
    "key,value",
    [
        ("draft", True),
        ("prerelease", True),
        ("tag_name", "v0.1.2-rc1"),
        ("tag_name", "other"),
        ("tag_name", "v00.1.1"),
    ],
)
def test_only_stable_releases(monkeypatch, key, value):
    serve(monkeypatch, {**release(), key: value})
    with pytest.raises(ValueError):
        update.latest("0.1.0")


@pytest.mark.parametrize(
    "key,value",
    [
        ("digest", None),
        ("digest", "sha256:" + 64 * "x"),
        ("browser_download_url", URL.replace("RrkwM", "another")),
        ("state", "new"),
        ("size", 0),
        ("size", update.MAX_DOWNLOAD + 1),
        ("name", "other.zip"),
    ],
)
def test_wrong_asset_rejected(monkeypatch, key, value):
    data = release()
    data["assets"][0][key] = value
    serve(monkeypatch, data)
    with pytest.raises(ValueError):
        update.latest("0.1.0")


@pytest.mark.parametrize(
    "url", ["http://github.com/x", "https://github.com.example.com/", "https://github.com@localhost/"]
)
def test_redirects(url):
    with pytest.raises(ValueError):
        update.trusted(url)


@pytest.mark.parametrize("bad", [b"SW", b"SWAS!", b"TEST"])
def test_bad_data_cannot_reach_extraction(tmp_path, monkeypatch, bad):
    serve(monkeypatch, release(), bad)
    with pytest.raises(ValueError):
        update.download(tmp_path / "new.zip", *update.latest("0.1.0")[1:])


@pytest.mark.parametrize(
    "bad",
    [
        "SWAS/../outside",
        "../outside",
        "SWAS/dir/./bad",
        "SWAS/C:/bad",
        "SWAS/test:abc",
        r"SWAS/dir\bad",
        "SWAS/Config/user.db",
        "SWAS/RUNTIME/old",
        "SWAS/con.txt",
        "SWAS/platform-tools/adb.exe",
        "SWAS/test./file",
    ],
)
def test_archive_boundaries(tmp_path, bad):
    with zipfile.ZipFile(tmp_path / "archive", "w") as z:
        z.writestr(bad, PAYLOAD)
    if "\\" in bad:
        # Windows zipfile normalizes separators on write. Exercise raw archive names.
        file = tmp_path / "archive"
        file.write_bytes(file.read_bytes().replace(b"dir/bad", rb"dir\bad"))
    with pytest.raises(ValueError):
        update.extract(tmp_path / "archive", tmp_path / "candidate")
    assert not (tmp_path / "candidate").exists()


def test_daily_limit_manual_recheck_and_verified_preflight(tmp_path, monkeypatch):
    kit = tmp_path / "toolkit"
    kit.mkdir()
    stage = tmp_path / "stage"
    stage.mkdir()
    (tmp_path / "portable.lock.json").write_text('{"version":"0.1.0"}')
    (kit / "update.checked").touch()
    monkeypatch.setattr(update, "request", lambda *_: pytest.fail("network"))
    assert update.run(tmp_path, stage, False) == 0
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("SWAS/portable.lock.json", b'{"version":"0.1.1"}')
    payload = raw.getvalue()
    data = release()
    data["assets"][0].update(size=len(payload), digest="sha256:" + hashlib.sha256(payload).hexdigest())
    serve(monkeypatch, data, payload)
    called = []
    monkeypatch.setattr(update, "prepare", lambda *args: called.append(args))
    assert update.run(tmp_path, stage, True) == update.READY
    assert called == [(tmp_path, stage / "SWAS", "0.1.1")]
    assert not (stage / "release.zip").exists()


def test_prepare_copies_only_recognized_intact_downloads(tmp_path, monkeypatch):
    candidate = tmp_path / "stage" / "SWAS"
    kit = tmp_path / "toolkit"
    (kit / "ocr").mkdir(parents=True)
    (kit / "downloads").mkdir()
    (kit / "ocr/a").write_bytes(PAYLOAD)
    (kit / "downloads/b").write_bytes(b"changed")
    (kit / "downloads/unknown").write_bytes(PAYLOAD)
    (candidate / "toolkit").mkdir(parents=True)
    sha = hashlib.sha256(PAYLOAD).hexdigest()
    lock = dict(
        version="0.1.1",
        ocr={"files": {"a": sha, "b": sha}},
        native={},
        frontend={"version": "2", "sha256": sha},
        host_archive=sha,
    )
    (candidate / "portable.lock.json").write_text(json.dumps(lock))
    (candidate / "toolchain.lock.json").write_text('{"alasio":{"commit":"abc"}}')
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    with pytest.raises(ValueError):
        update.prepare(tmp_path, candidate, "0.1.2")
    assert not calls
    update.prepare(tmp_path, candidate, "0.1.1")
    assert [p.name for p in (candidate / "toolkit/downloads").iterdir()] == ["a"]
    assert calls[0][0] == [candidate / "SWAS.exe", "--check"] and calls[0][1]["check"]


@pytest.mark.skipif(os.name != "nt", reason="Windows launcher transaction")
def test_native_recovery_and_install_preserve_database_file_identity(tmp_path):
    """Exercise the actual .NET swap, including a locked path after the first rename."""
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    test = tmp_path / "Test.cs"
    test.write_text(r"""
using System;
using System.IO;
class Test {
    public static void Main(string[] args) {
        var root=args[0];
        var stage=Path.Combine(root,"stage");
        using (Upgrade.Lock(root)) {
            bool blocked = false;
            try { using (Upgrade.Lock(root)) {} }
            catch (InvalidOperationException) { blocked = true; }
            if (!blocked) throw new Exception("lock");
            if (args[1]=="rollback") {
                using(File.Open(Path.Combine(root,"gui.py"),FileMode.Open,FileAccess.Read,FileShare.None)) {
                    try { Upgrade.Install(root,stage); }
                    catch(IOException) { return; }
                    throw new Exception("missing rollback");
                }
            }
            if (args[1].StartsWith("recover")) Upgrade.Recover(root);
            else Upgrade.Install(root,stage);
        }
    }
}
""")
    exe = tmp_path / "Test.exe"
    subprocess.run(
        [
            csc,
            "/nologo",
            "/codepage:65001",
            "/out:" + str(exe),
            test,
            Path(__file__).resolve().parents[1] / "tools/upgrade.cs",
        ],
        check=True,
    )
    root = tmp_path / "SWAS"
    folders = ("assets", "docs", "module", "sw_core", "tools", "toolkit")
    files = (
        "AGENTS.md",
        "README.md",
        "START.md",
        "deploy.localhost.yaml",
        "gui.py",
        "portable.lock.json",
        "requirements.lock",
        "toolchain.lock.json",
        "SWAS.exe",
        "toolkit/python/python.exe",
    )

    def create(dst, data):
        for name in folders:
            (dst / name).mkdir(parents=True)
            (dst / name / "marker").write_bytes(data)
        (dst / "toolkit/python").mkdir()
        for name in files:
            (dst / name).write_bytes(data)

    create(root, b"old")
    userfiles = {}
    for name in (
        "config/Profile.db",
        "runtime/account/state.json",
        "platform-tools/adb.exe",
        "log/file",
        "personal.txt",
    ):
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(PAYLOAD)
        userfiles[file] = file.stat().st_ino
    for action in ("rollback", "recover", "recover1177", "install"):
        if action.startswith("recover"):
            pending = root / ".swas-pending"
            (pending / "previous").mkdir(parents=True)
            (pending / "SWAS").mkdir()
            (pending / "SWAS/SWAS.exe").write_bytes(b"new")
            if action == "recover1177":
                (root / "SWAS.exe").rename(pending / "previous/SWAS.exe")
            (root / "assets").rename(pending / "previous/assets")
            (root / "assets").mkdir()
        else:
            create(root / "stage/SWAS", b"new")
        subprocess.run([exe, root, action], check=True, timeout=15)
        expected = b"new" if action == "install" else b"old"
        assert all((root / name).read_bytes() == expected for name in files)
        assert all((root / name / "marker").read_bytes() == expected for name in folders)
        assert all(f.stat().st_ino == ino and f.read_bytes() == PAYLOAD for f, ino in userfiles.items())
        assert not (root / ".swas-pending").exists()


def test_stalled_transfer_stops_even_when_packets_keep_arriving():
    with pytest.raises(ValueError):
        list(update.chunks(io.BytesIO(PAYLOAD), len(PAYLOAD), 0))
