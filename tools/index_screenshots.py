"""DEV-ONLY (excluded from release packages). Print redacted counts only without decoding files."""

import argparse
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff", ".avif"}
LABELS = ("P1", "P2", "P3", "P4", "待核", "隔离", "旁路")
ALBUMS = {
    "maple-*": (
        (
            "afterannouncement afterbanner afterreset backmain backmap close edge fromcorner fromgate "
            "fromwest gate home island isle lateisland main map nav north notify pan pinch pivot portalopen "
            "promoclose resume return selectportal south towardmain wifi"
        ),
        "bag sell energy giant endgiant cairo luckten lucky rllucky reviewbatch reviewluck",
        (
            "arena boss wb claim collect daily dark freshclaim freshscan freshsummon freshtasks friend gift "
            "inbox latescan luck mail maze npc posttasks pray resnpc sign social story summon survey task wish rune guildsign"
        ),
        "",
    ),
    "channel-check": ("gate home map", "rb", "", "shopg shopm tow"),
    "phase4-*": (
        "bootstage coldcheck gate launch playtitle resume title",
        "farmguard full",
        "aftermaze colddaily mail npc wish",
        "",
    ),
    "local/debug": ("nav_pause backtoisland", "giant runebag rb_", "daily island maze mail quest", ""),
}


def filenames(root):
    # os.walk follows Windows directory junctions unless explicitly pruned.
    def fail(exc):
        raise SystemExit("Directory scan failed. Check access to the supplied root.") from exc

    for directory, subdirs, names in os.walk(root, followlinks=False, onerror=fail):
        here = Path(directory)
        subdirs[:] = [
            d for d in subdirs if d != ".git" and not (here / d).is_junction() and not (here / d).is_symlink()
        ]
        for name in names:
            file = here / name
            if file.suffix.lower() in EXTENSIONS and not file.is_symlink():
                yield file.relative_to(root)


def classify(path, files):
    # Return only allowlisted directory aliases. All identities, timestamps and suffixes stay local.
    parts = path.parts
    if parts[0] != "debug" or len(parts) < 3:
        return "其他目录", "旁路"
    folder, name = parts[1], path.stem.lower()
    album = next(
        (
            key + "-*"
            for key in ("maple", "daily", "tower", "phase4", "synthetic")
            if folder.startswith(key + "-")
        ),
        folder,
    )
    if album in {"synthetic-*", "island-templates"}:
        return album, "旁路"
    default = "待核"
    if parts[1:3] == ("review-local", "check"):
        album, default = "review-local/check", "P2"
    elif parts[1:3] == ("local", "debug"):
        album = "local/debug"
    elif len(parts) > 3:
        if album == "tower-*" and parts[2] in ("hard_end", "hard_seg", "normal_seg"):
            album, default = album + "/" + parts[2], "P4"
        elif parts[2] == "probe-runtime":
            return "maple-*/probe-runtime", "旁路"
        else:
            album = "其他子目录"
    elif album not in {*ALBUMS, "daily-*", "tower-*"}:
        album = "其他子目录"
    if path.suffix.lower() == ".jpg" and path.with_suffix(".png") in files:
        return album, "旁路"
    if name in {"latest", "preview", "daily_rows_contact.local"} or name.startswith("cache-"):
        return album, "旁路"
    if name.endswith(".view"):
        original = path.with_name(name.removesuffix(".view") + ".png")
        nested = path.parent / original.name.replace("-", "/", 1)
        return album, "旁路" if original in files or nested in files else "待核"
    if re.search(r"pvp|(?:^|[_-])(?:rta|gw)|siege|challenge|competitors|arenaweek|arenaother", name):
        return album, "隔离"
    if album == "local/debug":
        name = name.partition("_sw_")[-1]
    if album == "daily-*":
        if name.startswith(("060_", "061_", "062_", "063_", "076_", "078_", "131_", "132_")):
            return album, "P4"
        if re.match(r"\d+_(refill|dhole|dimraid)", name):
            return album, "P2"
        if re.match(r"\d+_(home|map|wake|portal|backmap|world|gate|resume|pinch|zoomout|jump|edge)", name):
            return album, "P1"
        return album, "P3" if re.match(r"\d{3}_", name) else "待核"
    if album == "tower-*" and re.match(r"\d{3}_", name):
        number = int(name[:3])
        if 5 <= number <= 109:
            return album, "P4"
        if 111 <= number <= 121 or 126 <= number <= 134:
            return album, "P2"
        if 1 <= number <= 4 or number in {110, 122, 123, 124, 125, 135}:
            return album, "P1"
    for phase, keywords in enumerate(ALBUMS.get(album, ()), 1):
        if name.startswith(tuple(keywords.split())):
            return album, f"P{phase}"
    return album, default


def report(root):
    files = set(filenames(root))
    summary = defaultdict(Counter)
    for path in files:
        album, phase = classify(path, files)
        summary[album][phase] += 1
    if not files:
        raise SystemExit("No matching files")
    print("| 目录别名 | " + " | ".join(LABELS) + " | 合计 |")
    print("|---|" + "---:|" * (len(LABELS) + 1))
    for album, counts in [*sorted(summary.items()), ("总计", sum(summary.values(), Counter()))]:
        print(f"| `{album}` | " + " | ".join(str(counts[k]) for k in LABELS) + f" | {counts.total()} |")
    print(dict(sorted(Counter(f.suffix.lower() for f in files).items())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Old project root (never executed)")
    report(parser.parse_args().root)
