#!/usr/bin/env python3
"""Build dist/<skill>.zip for every skill (for Claude.ai: Settings > Capabilities > Skills > Upload).

Zips are reproducible: fixed timestamps, sorted entries, no caches or tests.
"""
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP_DIRS = {"__pycache__", "tests", ".mentionsapi-cache"}
SKIP_FILES = {".DS_Store"}


def main():
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    for skill in sorted(p for p in (ROOT / "skills").iterdir() if (p / "SKILL.md").exists()):
        files = sorted(f for f in skill.rglob("*") if f.is_file()
                       and not (set(f.relative_to(skill).parts) & SKIP_DIRS) and f.name not in SKIP_FILES)
        zpath = out / f"{skill.name}.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                info = zipfile.ZipInfo(f"{skill.name}/{f.relative_to(skill).as_posix()}", (2026, 1, 1, 0, 0, 0))
                info.external_attr = (0o755 if f.suffix == ".py" else 0o644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, f.read_bytes())
            if not (skill / "LICENSE").exists():
                info = zipfile.ZipInfo(f"{skill.name}/LICENSE", (2026, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, (ROOT / "LICENSE").read_bytes())
        print(f"{zpath.relative_to(ROOT)}  ({len(files)} files)")


if __name__ == "__main__":
    main()
