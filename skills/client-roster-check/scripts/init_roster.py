#!/usr/bin/env python3
"""Start or validate the client roster file for roster_check.py. Free: no key, no network.

--out FILE writes a starter CSV with the header client,brand,domain,question,region and three
made-up example rows to replace with your own clients. One row is one check: a client, the brand
name to look for, and one question a buyer would ask. Several rows for the same client are rolled
up into one line of the roster. domain and region are optional (region is a two-letter country
code; rows without one use --region, default us).

--check FILE validates a roster you have filled in and prints what a full check would cost.

The roster stays on this machine. Nothing in this script sends it anywhere.

Examples:
  init_roster.py --out clients.csv
  init_roster.py --check clients.csv
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _agency as a  # noqa: E402
import _mentionsapi as m  # noqa: E402
import _roster as roster  # noqa: E402

SKILL = "client-roster-check"


def say(msg):
    m.eprint(f"[{SKILL}] {msg}")


def write_template(path, force):
    if os.path.exists(path) and not force:
        say(f"{path} already exists. Use --check to validate it, or --force to overwrite it.")
        return 1
    a.write(path, roster.template())
    say(f"Wrote {path}: the header and {len(roster.EXAMPLE_ROWS)} made-up example rows.")
    say("Replace the examples with your own clients. One row is one check: the client, the brand name to "
        "look for, and one question a buyer would ask, in their words, without naming the brand.")
    say("domain and region are optional. Several rows for one client roll up into one line.")
    say(f"Then: init_roster.py --check {path}   (free: validates it and shows the cost)")
    say("The file stays on this machine. A check sends one question, one brand name and a country code. "
        "The file, the domain and the other columns are never sent.")
    print(path)
    return 0


def check(path):
    try:
        got = roster.read(path)
    except OSError as e:
        say(f"Can't read {path}: {e.strerror or e}.")
        return 1
    rows = got["rows"]
    for p in got["problems"][:20]:
        say(f"Fix: {p}")
    if len(got["problems"]) > 20:
        say(f"...and {len(got['problems']) - 20} more.")
    for n in got["notes"][:20]:
        say(f"Note: {n}")
    if got["ignored"]:
        say(f"Columns not used and never sent anywhere: {', '.join(got['ignored'])}.")
    if got["examples"]:
        say(f"{a.plural(got['examples'], 'row is', 'rows are')} still the template's examples; "
            "roster_check.py skips them.")
    if got["problems"]:
        return 1
    if not rows:
        say("No client rows yet. Add one row per check under the header.")
        return 1
    names = roster.clients(rows)
    total = len(rows) * a.CHECK
    say(f"{a.plural(len(rows), 'row')}, {a.plural(len(names), 'client')}: the file is ready.")
    say(f"The preview (the default run) checks row 1 only ({rows[0]['client']}): 1 check, {a.CHECK} credits.")
    say(f"The full roster: {a.plural(len(rows), 'check')}, {total:,} credits.")
    say(a.plan_advice(total))
    say(a.PLAN_NOTE)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", metavar="FILE", help="Write a starter roster here")
    ap.add_argument("--check", metavar="FILE", help="Validate a filled-in roster and show what a full check costs")
    ap.add_argument("--force", action="store_true", help="Overwrite --out when the file already exists")
    args = ap.parse_args(argv)
    if bool(args.out) == bool(args.check):
        ap.error("give --out FILE to start a roster, or --check FILE to validate one")
    return write_template(args.out, args.force) if args.out else check(args.check)


if __name__ == "__main__":
    sys.exit(main())
