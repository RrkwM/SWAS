"""DEV-ONLY (excluded from release packages). Verify the SWAS working tree without staging any file."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDWRITTEN = [
    "gui.py",
    "module/main.py",
    "module/device.py",
    "sw_core",
    "module/tasks",
    "module/config/gen.py",
    "module/config/_migrate",
    "tests",
    "tools",
]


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
    # git diff omits untracked files. Only audited, digest-matched PNGs are allowed.
    approved = json.loads((ROOT / "tools/ui_templates.json").read_bytes())
    paths = run("git", "ls-files", "-z", "--others", "--exclude-standard", capture=True)
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        path = ROOT / raw.decode("utf8")
        images = ROOT / "assets/resource/image"
        if (
            path.is_relative_to(images)
            and path.is_file()
            and fingerprint(path) == approved.get(path.relative_to(images).as_posix())
        ):
            continue
        if path.suffix not in {".py", ".md", ".yaml", ".json", ".lock", ".toml"} and path.name not in {
            ".gitattributes",
            ".gitignore",
        }:
            raise SystemExit(f"Review unexpected file before delivery: {path.name}")
        lines = path.read_text(encoding="utf8").splitlines()
        if not lines or not lines[-1] or any(line != line.rstrip() for line in lines):
            raise SystemExit(f"Check whitespace in {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay-root",
        type=Path,
        help="Opt into reviewed Phase 1–4 cohorts, with optional masked live samples",
    )
    args = parser.parse_args()
    path = run("git", "rev-parse", "--git-path", "index", capture=True).decode().strip()
    index = ROOT / path
    initial = fingerprint(index)
    try:
        run(sys.executable, "-m", "pip", "check")
        check_codegen(index, initial)
        run(sys.executable, "-m", "ruff", "check", *HANDWRITTEN)
        run(sys.executable, "-m", "ruff", "format", "--check", *HANDWRITTEN)
        run(sys.executable, "-m", "tools.check_pipeline")
        run(sys.executable, "-m", "pytest", "-q", "--tb=short", "tests")
        if args.replay_root:
            run(sys.executable, "-m", "tests.replay", str(args.replay_root.resolve()))
            run(sys.executable, "-m", "tests.farm_replay", str(args.replay_root.resolve()))
            run(sys.executable, "-m", "tests.front_replay", str(args.replay_root.resolve()))
            run(sys.executable, "-m", "tests.extension_replay", str(args.replay_root.resolve()))
        check_working_tree()
    finally:
        if fingerprint(index) != initial:
            raise SystemExit("Git index changed during verification. Inspect separately.")
    print(
        "Phase 4 offline verification passed. Git index unchanged. Private replay:",
        "passed" if args.replay_root else "not requested",
    )


if __name__ == "__main__":
    main()
