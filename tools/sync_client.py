#!/usr/bin/env python3
"""Copy the shared modules into every skill that uses them.

- shared/mentionsapi_client.py -> scripts/_mentionsapi.py in every skill that has a scripts/ folder.
- shared/agency_kit.py -> scripts/_agency.py in the agency skills (listed below).

Each skill folder has to stay self-contained (Claude.ai zips and single-skill installs can't import
from outside it), so the copies are committed. `--check` exits 1 if any copy is out of date (CI uses it).
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENCY_SKILLS = ("ai-visibility-report", "client-roster-check", "pitch-check")
# (file in shared/, name inside <skill>/scripts/, skills that get it; None = every skill with scripts/)
SHARED = [
    ("mentionsapi_client.py", "_mentionsapi.py", None),
    ("agency_kit.py", "_agency.py", AGENCY_SKILLS),
]


def main():
    check = "--check" in sys.argv
    stale = []
    for src, name, only in SHARED:
        want = (f"# GENERATED from shared/{src} by tools/sync_client.py. Do not edit.\n"
                + (ROOT / "shared" / src).read_text(encoding="utf-8"))
        for scripts in sorted(ROOT.glob("skills/*/scripts")):
            if only is not None and scripts.parent.name not in only:
                continue
            dst = scripts / name
            if dst.exists() and dst.read_text(encoding="utf-8") == want:
                continue
            stale.append(str(dst.relative_to(ROOT)))
            if not check:
                dst.write_text(want, encoding="utf-8")
    if check and stale:
        print("Out of date (run python3 tools/sync_client.py):\n  " + "\n  ".join(stale))
        sys.exit(1)
    print("Up to date." if check else f"Synced {len(stale)} file(s).")


if __name__ == "__main__":
    main()
