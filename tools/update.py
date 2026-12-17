"""Stage a newer, digest-verified official Windows build. Only the launcher swaps files."""

import hashlib
import hmac
import json
import re
import shutil
import stat
import subprocess
import sys
import time
import zipfile
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPO = "RrkwM/SWAS"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSETS = f"https://github.com/{REPO}/releases/download"
MAX_DOWNLOAD = 256 * 1024**2
MAX_EXPANDED = 1536 * 1024**2
READY = 10
ALLOWED_HOSTS = {
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


def version(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", value
    ):
        raise ValueError("版本号无效")
    return tuple(map(int, value.split(".")))


def trusted(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in ALLOWED_HOSTS:
        raise ValueError("更新地址不受信任")
    return url


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, trusted(newurl))


def request(url, timeout):
    req = Request(trusted(url), headers={"User-Agent": "SWAS-Windows-Updater", "Cache-Control": "no-cache"})
    return build_opener(Redirects).open(req, timeout=timeout)


def chunks(source, limit, deadline):
    size = 0
    while block := source.read1(512 * 1024):
        size += len(block)
        if size > limit or time.monotonic() > deadline:
            raise ValueError("更新下载超出大小或时间限制")
        yield block


def latest(current):
    deadline = time.monotonic() + 12
    with request(API, 5) as response:
        data = json.loads(b"".join(chunks(response, 1024 * 1024, deadline)))
    tag = data["tag_name"]
    if data["draft"] is not False or data["prerelease"] is not False or not tag.startswith("v"):
        raise ValueError("仅支持正式发行版")
    if version(tag[1:]) <= version(current):
        return None
    name = f"SWAS-{tag}-windows-x64.zip"
    [asset] = [a for a in data["assets"] if a["name"] == name]
    url = f"{ASSETS}/{tag}/{name}"
    digest = asset.get("digest") or ""
    if (
        asset["state"] != "uploaded"
        or asset["browser_download_url"] != url
        or not re.fullmatch("sha256:[a-f0-9]{64}", digest)
        or type(asset["size"]) is not int
        or not 0 < asset["size"] <= MAX_DOWNLOAD
    ):
        raise ValueError("发行文件或 GitHub SHA-256 信息无效")
    return tag[1:], url, asset["size"], digest[7:]


def download(archive, url, size, expected):
    digest = hashlib.sha256()
    total = 0
    deadline = time.monotonic() + 600
    with request(url, 30) as source, archive.open("xb") as output:
        for chunk in chunks(source, size, deadline):
            total += len(chunk)
            digest.update(chunk)
            output.write(chunk)
    if total != size or not hmac.compare_digest(digest.hexdigest(), expected):
        raise ValueError("发行包长度或 SHA-256 校验失败")


def extract(archive, dest):
    total = 0
    with zipfile.ZipFile(archive) as bundle:
        if len(bundle.filelist) > 30000:
            raise ValueError("发行包文件过多")
        for entry in bundle.infolist():
            path = entry.orig_filename
            parts = path.rstrip("/").split("/")
            total += entry.file_size
            if (
                total > MAX_EXPANDED
                or path != entry.filename
                or parts[0] != "SWAS"
                or re.search(r'[\x00-\x1f\\:<>|"?*]', path)
                or any(
                    not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                    for part in parts
                )
                or stat.S_ISLNK(entry.external_attr >> 16)
                or (
                    len(parts) > 1
                    and parts[1].lower() in {"config", "runtime", "log", "logs", "platform-tools"}
                )
            ):
                raise ValueError("发行包路径或大小无效")
            if not entry.is_dir():
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)


def prepare(root, candidate, expected):
    lock = json.loads((candidate / "portable.lock.json").read_bytes())
    if lock["version"] != expected:
        raise ValueError("安装包与发布版本不符")
    # Copy only known, matching downloads. Never reuse executable site-packages.
    items = dict(lock["ocr"]["files"])
    items.update({url.rsplit("/", 1)[1]: digest for url, digest in lock["native"].items()})
    items[f"alasio-{lock['frontend']['version']}-py3-none-any.whl"] = lock["frontend"]["sha256"]
    host = json.loads((candidate / "toolchain.lock.json").read_bytes())["alasio"]
    items[f"Alasio-{host['commit']}.zip"] = lock["host_archive"]
    for name, expected_hash in items.items():
        if name != Path(name).name or ":" in name or name in ("", ".", ".."):
            raise ValueError("无效的缓存文件名")
        for folder in ("downloads", "ocr"):
            cached = root / "toolkit" / folder / name
            if not cached.is_file():
                continue
            with cached.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected_hash:
                    continue
            dst = candidate / "toolkit/downloads" / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cached, dst)
            break
    subprocess.run([candidate / "SWAS.exe", "--check"], cwd=candidate, check=True, timeout=600)
    (candidate / "toolkit/update.checked").touch()


def run(root, stage, force):
    current = json.loads((root / "portable.lock.json").read_bytes())["version"]
    version(current)
    checked = root / "toolkit/update.checked"
    if not force and checked.is_file() and 0 <= time.time() - checked.stat().st_mtime < 86400:
        return 0
    print("正在检查 SWAS 正式版更新…", flush=True)
    release = latest(current)
    if not release:
        checked.touch()
        print(f"当前版本 v{current}，没有可用更新。")
        return 0
    target, url, size, expected = release
    print(f"正在下载并校验 SWAS v{target}，请勿关闭窗口。", flush=True)
    archive = stage / "release.zip"
    download(archive, url, size, expected)
    extract(archive, stage)
    archive.unlink()
    prepare(root, stage / "SWAS", target)
    return READY


if __name__ == "__main__":
    try:
        workspace = Path(__file__).resolve().parent
        if workspace.parent != Path.cwd() or not re.fullmatch(r"\.swas-stage-[a-f0-9]{32}", workspace.name):
            raise ValueError("请通过 SWAS.exe 启动")
        result = run(Path.cwd(), workspace, "--force" in sys.argv)
    except Exception as exc:
        print("更新检查或安装包验证失败，保留原版本。", type(exc).__name__, flush=True)
        result = 1
    sys.exit(result)
