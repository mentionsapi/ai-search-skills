#!/usr/bin/env python3
"""Copy shared/mentionsapi_client.py into every skill that uses it, as scripts/_mentionsapi.py.

A skill opts in by having a scripts/ folder. `--check` exits 1 if any copy is out of date (CI uses it).
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "shared" / "mentionsapi_client.py"
HEADER = "# GENERATED from shared/mentionsapi_client.py by tools/sync_client.py. Do not edit.\n"


def main():
    check = "--check" in sys.argv
    want = HEADER + SRC.read_text(encoding="utf-8")
    stale = []
    for scripts in sorted(ROOT.glob("skills/*/scripts")):
        dst = scripts / "_mentionsapi.py"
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
