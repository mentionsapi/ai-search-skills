#!/usr/bin/env python3
"""Run every skill's offline tests. Exit 1 if any fail. Usage: python3 tools/run_tests.py [skill ...]"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    names = sys.argv[1:]
    skills = [p for p in sorted((ROOT / "skills").iterdir()) if (p / "tests").is_dir() and (not names or p.name in names)]
    failed = []
    for skill in skills:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test*.py"],
                           cwd=skill, capture_output=True, text=True)
        last = (r.stderr.strip().splitlines() or ["(no output)"])[-1]
        print(f"{'ok  ' if r.returncode == 0 else 'FAIL'} {skill.name:<28} {last}")
        if r.returncode != 0:
            failed.append(skill.name)
            print(r.stderr[-4000:])
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
