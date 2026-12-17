"""DEV-ONLY (excluded from release packages). Install the pinned WebUI host and offline Maa runtime in a fresh Windows prefix."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "toolchain.lock.json").read_text(encoding="utf8"))
HOST = LOCK["alasio"]
CACHE = Path.home() / ".cache/SWAS"


def run(*args, cwd=ROOT, capture=False):
    command = [str(part) for part in args]
    result = subprocess.run(
        command, cwd=cwd, check=True, text=True, stdout=subprocess.PIPE if capture else None
    )
    if capture:
        return result.stdout.strip()


def checkout():
    sha = HOST["commit"]
    repo = CACHE / f"Alasio-{sha[:8]}"
    if not repo.exists():
        run("git", "init", "--quiet", repo)
        run("git", "remote", "add", "origin", HOST["repository"], cwd=repo)
    if run("git", "remote", "get-url", "origin", cwd=repo, capture=True) != HOST["repository"]:
        raise SystemExit(f"Unexpected upstream repository at {repo}")
    if not (repo / "pyproject.toml").exists():
        run("git", "fetch", "--depth=1", "origin", sha, cwd=repo)
        run("git", "-c", "core.autocrlf=false", "checkout", "--detach", sha, cwd=repo)
    if run("git", "rev-parse", "HEAD", cwd=repo, capture=True) != sha or run(
        "git", "status", "--porcelain", cwd=repo, capture=True
    ):
        raise SystemExit(f"Wrong revision or modified files in {repo}. Preserve it and use a fresh cache.")
    lock = repo / "frontend/pnpm-lock.yaml"
    if hashlib.sha256(lock.read_bytes()).hexdigest() != HOST["frontend_lock_sha256"]:
        raise SystemExit("Unexpected pnpm lockfile")
    return repo


def build_host(python):
    repo = checkout()
    if run("node", "--version", capture=True) != "v" + LOCK["node"]:
        raise SystemExit("Use the Node.js release in toolchain.lock.json")
    tools = CACHE / "tools"
    pnpm = tools / "node_modules/.bin/pnpm.cmd"
    if not pnpm.exists():
        run("npm.cmd", "install", "--prefix", tools, "--no-audit", "--no-fund", "pnpm@" + LOCK["pnpm"])
    if run(pnpm, "--version", capture=True) != LOCK["pnpm"]:
        raise SystemExit("Wrong pnpm version in local tool cache")
    os.environ["CI"] = "true"
    run(pnpm, "install", "--frozen-lockfile", "--config.node-linker=hoisted", cwd=repo / "frontend")
    run(pnpm, "run", "build", cwd=repo / "frontend")
    checkout()
    run(python, "-m", "alasio.deploy_dev.wheel", "build", "--root", repo, cwd=repo)
    return repo / "dist" / f"alasio-{HOST['version']}-py3-none-any.whl"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=ROOT / ".venv")
    args = parser.parse_args()
    prefix = args.prefix.resolve()
    if prefix.exists():
        parser.error("Choose a new prefix. Existing environments are never overwritten.")
    if not shutil.which("conda"):
        parser.error("Install Conda or Miniconda first.")
    CACHE.mkdir(parents=True, exist_ok=True)
    run(
        "conda",
        "create",
        "--yes",
        "--prefix",
        prefix,
        "--override-channels",
        "-c",
        "conda-forge",
        "python=" + LOCK["python"],
        "pip=26.3",
    )
    python = prefix / "python.exe"
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONNOUSERSITE"] = "1"
    os.environ["PATH"] = os.pathsep.join(
        [str(prefix), str(prefix / "Scripts"), str(prefix / "Library/bin"), os.environ["PATH"]]
    )
    pip = (python, "-m", "pip")
    run(*pip, "install", "--only-binary=:all:", "-r", ROOT / "requirements.lock")
    # Check the actual DLL before the more expensive frontend build. No controller is created.
    native = run(python, "-c", "from maa.library import Library; print(Library.version())", capture=True)
    if native != "v" + LOCK["maafw"]["version"]:
        raise SystemExit("Unexpected MaaFramework native library")
    wheel = build_host(python)
    run(*pip, "install", "--no-deps", wheel)
    run(*pip, "check")
    run(python, "-m", "pytest", "-q", "tests/test_foundation.py::test_install")
    print(f"SWAS ready: {python} gui.py")


if __name__ == "__main__":
    main()
