"""Main integrator only. Verify the SWAS working tree without staging any file."""

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDWRITTEN = ["gui.py", "module/main.py", "module/tasks", "module/config/gen.py", "tests", "tools"]


def run(*args, capture=False):
    return subprocess.run(args, cwd=ROOT, check=True, stdout=subprocess.PIPE if capture else None).stdout


def fingerprint(file):
    return hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None


def config_snapshot():
    return {
        path.relative_to(ROOT): fingerprint(path)
        for path in (ROOT / "module/config").rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def check_codegen(index, initial):
    before = config_snapshot()
    for n in (1, 2):
        run(sys.executable, "-m", "module.config.gen")
        if fingerprint(index) != initial:
            raise SystemExit(f"Generation {n} changed the Git index")
        after = config_snapshot()
        changed = [path for path in before.keys() | after.keys() if before.get(path) != after.get(path)]
        if changed:
            raise SystemExit(f"Generation {n} changed files: {sorted(map(str, changed))}")
        print(f"P0-03 generation {n}: {len(after)} files unchanged", flush=True)


def check_working_tree():
    run("git", "--no-optional-locks", "diff", "--check")
    run("git", "--no-optional-locks", "diff", "--cached", "--check")
    # git diff omits untracked files in a repository with an unborn HEAD.
    paths = run("git", "ls-files", "-z", "--others", "--exclude-standard", capture=True)
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        path = ROOT / raw.decode("utf8")
        if path.suffix not in {".py", ".md", ".yaml", ".json", ".lock", ".toml"} and path.name not in {
            ".gitattributes",
            ".gitignore",
        }:
            raise SystemExit(f"Review unexpected file before delivery: {path.name}")
        lines = path.read_text(encoding="utf8").splitlines()
        if not lines or not lines[-1] or any(line != line.rstrip() for line in lines):
            raise SystemExit(f"Check whitespace in {path.name}")


def main():
    path = run("git", "rev-parse", "--git-path", "index", capture=True).decode().strip()
    index = ROOT / path
    initial = fingerprint(index)
    try:
        run(sys.executable, "-m", "pip", "check")
        check_codegen(index, initial)
        run(sys.executable, "-m", "ruff", "check", *HANDWRITTEN)
        run(sys.executable, "-m", "ruff", "format", "--check", *HANDWRITTEN)
        run(sys.executable, "-m", "pytest", "-q", "--tb=short", "tests")
        check_working_tree()
    finally:
        if fingerprint(index) != initial:
            raise SystemExit("Git index changed during verification. Inspect separately.")
    print("Phase 0 verification passed. Git index unchanged. Game pipelines excluded.")


if __name__ == "__main__":
    main()
