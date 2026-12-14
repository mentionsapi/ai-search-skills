#!/usr/bin/env python3
"""
recheck.py - did the rewrite win the citation? Re-run recon's three checks and compare with the baseline.

Re-runs Google AI Overview, Google AI Mode and ChatGPT for the baseline's question (85 credits, always
fresh: the local cache is ignored) and writes before_after.md: cited then vs now per surface, with dates.
Refuses to run until 7 days after the baseline unless --force: AI answers take time to pick up changes,
and a re-check the day after publishing mostly measures noise.

Requires a MentionsAPI key (new accounts get 300 free credits, no card):
  export MENTIONSAPI_KEY=lvk_live_...

Usage:
  python3 recheck.py --baseline runs/citation-heist/<slug>/baseline.json --dry-run
  python3 recheck.py --baseline runs/citation-heist/<slug>/baseline.json
  python3 recheck.py --baseline ... --force          # re-check before 7 days have passed

Writes to --out (default <baseline folder>/recheck-<date>): before_after.md, before_after.json,
recheck.json (this run's snapshot) and mentionsapi_raw.json.
"""
import argparse
import datetime
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402
import recon  # noqa: E402

SKILL = "citation-heist"
MIN_DAYS = 7


def parse_ts(text):
    return datetime.datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def days_since(baseline, now):
    return (now - parse_ts(baseline["created_at"])).total_seconds() / 86400


def domains(s):
    return [m.host(c["url"]) for c in s.get("citations", [])]


def verdict(before, after):
    """won | lost | kept | close | still not cited | no AI answer | no data | cited now / not cited (no baseline)"""
    if after["status"] == "failed":
        return "no data"
    if after["status"] == "no_ai_answer":
        return "no AI answer"
    if before["status"] == "failed":
        return "cited now (no baseline)" if after["cited_you"] else "not cited (no baseline)"
    if after["cited_you"]:
        return "kept" if before["cited_you"] else "won"
    if before["cited_you"]:
        return "lost"
    if after.get("yours_retrieved_not_cited"):
        return "close"
    return "still not cited"


def compare(baseline, after_surfaces):
    rows = []
    comp = recon.norm_url(baseline.get("top_competitor_url") or "")
    for name in recon.SLOT_ORDER:
        b = baseline["surfaces"].get(name)
        a = after_surfaces.get(name)
        if not b or not a:
            continue
        before_d, after_d = domains(b), domains(a)
        rows.append({
            "surface": name, "label": a["label"], "verdict": verdict(b, a),
            "status_then": b["status"], "status_now": a["status"],
            "cited_then": b["cited_you"], "cited_now": a["cited_you"],
            "your_urls_now": a["your_urls"],
            "competitor_cited_then": bool(comp) and comp in {recon.norm_url(c["url"]) for c in b["citations"]},
            "competitor_cited_now": bool(comp) and comp in {recon.norm_url(c["url"]) for c in a["citations"]},
            "new_domains": [d for d in dict.fromkeys(after_d) if d not in before_d],
            "dropped_domains": [d for d in dict.fromkeys(before_d) if d not in after_d],
            "error": a.get("error") or b.get("error"),
        })
    return rows


def headline(rows, then_date, now_date):
    now_ok = [r for r in rows if r["status_now"] == "answered"]
    then_ok = [r for r in rows if r["status_then"] == "answered"]
    if not now_ok:
        return "No surface returned an AI answer this time, so there is nothing to compare yet. Re-check later."
    text = (f"Cited on {sum(r['cited_now'] for r in now_ok)} of {len(now_ok)} surfaces on {now_date}, "
            f"{sum(r['cited_then'] for r in then_ok)} of {len(then_ok)} on {then_date}.")
    won = [r["label"] for r in rows if r["verdict"] in ("won", "cited now (no baseline)")]
    lost = [r["label"] for r in rows if r["verdict"] == "lost"]
    if won:
        text += " Now citing you: " + ", ".join(won) + "."
    if lost:
        text += " Stopped citing you: " + ", ".join(lost) + "."
    return text


def history(baseline_dir, exclude):
    """Earlier re-checks of the same baseline: [(date, cited count, answered count)]."""
    out = []
    for path in sorted(glob.glob(os.path.join(baseline_dir, "recheck-*", "recheck.json"))):
        if os.path.abspath(os.path.dirname(path)) == os.path.abspath(exclude):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                snap = json.load(f)
        except (OSError, ValueError):
            continue
        s = [x for x in snap.get("surfaces", {}).values() if x.get("status") == "answered"]
        out.append((snap.get("created_at", "?")[:10], sum(x.get("cited_you", False) for x in s), len(s)))
    return out


def write_outputs(baseline, after, rows, out, baseline_dir):
    os.makedirs(out, exist_ok=True)
    then_date, now_date = baseline["created_at"][:10], after["created_at"][:10]
    m.save_json(os.path.join(out, "recheck.json"), after)
    m.save_json(os.path.join(out, "before_after.json"),
                {"question": baseline["question"], "domain": baseline["domain"], "then": baseline["created_at"],
                 "now": after["created_at"], "headline": headline(rows, then_date, now_date), "surfaces": rows})
    L = [f"# Before / after: \"{baseline['question']}\"", "", f"**{headline(rows, then_date, now_date)}**", "",
         f"Baseline {baseline['created_at']} · re-check {after['created_at']} · domain `{baseline['domain']}` · "
         f"region `{baseline['region']}`", "",
         f"| Surface | Cited {then_date} | Cited {now_date} | Result | Competitor page cited (then / now) |",
         "|---|---|---|---|---|"]
    for r in rows:
        then = "no data" if r["status_then"] == "failed" else ("yes" if r["cited_then"] else "no")
        now = "no data" if r["status_now"] == "failed" else ("yes" if r["cited_now"] else "no")
        c_then = "n/a" if r["status_then"] != "answered" else ("yes" if r["competitor_cited_then"] else "no")
        c_now = "n/a" if r["status_now"] != "answered" else ("yes" if r["competitor_cited_now"] else "no")
        L.append(f"| {r['label']} | {then} | {now} | {r['verdict']} | {c_then} / {c_now} |")
    L += ["", "## Changes per surface", ""]
    for r in rows:
        L.append(f"### {r['label']}: {r['verdict']}")
        L.append("")
        if r["verdict"] == "no data":
            L += [f"No answer captured this time ({r['error'] or 'no answer'}). Re-check later.", ""]
            continue
        if r["status_then"] == "failed":
            L.append("- No baseline answer for this surface (it failed on the baseline date), so this is today's "
                     "state only.")
        if r["your_urls_now"]:
            L.append("- Your cited page now: " + ", ".join(r["your_urls_now"]))
        if r["verdict"] == "close":
            L.append("- ChatGPT found your page while searching but didn't cite it: close.")
        if r["status_then"] != "failed":
            L.append("- Newly cited domains: " + (", ".join(r["new_domains"]) or "none"))
            L.append("- No longer cited: " + (", ".join(r["dropped_domains"]) or "none"))
        L.append("")
    past = history(baseline_dir, out)
    if past:
        L += ["## Earlier re-checks", ""]
        L += [f"- {d}: cited on {c} of {n} answering surfaces" for d, c, n in past] + [""]
    L += ["## How to read this", "",
          "- AI answers vary from run to run, even minutes apart. One re-check is a signal, not proof. "
          "Re-check again in a few days; a result that holds twice is worth acting on.",
          "- A citation can change for reasons unrelated to your page (the engine updated, a competitor "
          "changed, a different region or user context).",
          "- \"No data\" means a surface didn't return an answer on one of the dates; failed calls are refunded."]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "before_after.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline", required=True, help="baseline.json written by recon.py")
    ap.add_argument("--force", action="store_true", help=f"Re-check before {MIN_DAYS} days have passed")
    ap.add_argument("--out", help="Output folder (default <baseline folder>/recheck-<date>)")
    m.add_api_args(ap)
    args = ap.parse_args()
    with open(args.baseline, encoding="utf-8") as f:
        baseline = json.load(f)
    now = datetime.datetime.now(datetime.timezone.utc)
    age = days_since(baseline, now)
    if age < MIN_DAYS and not args.force:
        ready = (parse_ts(baseline["created_at"]) + datetime.timedelta(days=MIN_DAYS)).date().isoformat()
        msg = (f"[{SKILL}] The baseline is {age:.1f} days old ({baseline['created_at'][:10]}). AI answers take "
               f"time to pick up page changes, so a re-check now mostly measures noise. Re-check on or after "
               f"{ready}, or pass --force.")
        if not args.dry_run:
            m.eprint(msg)
            sys.exit(1)
        m.eprint(msg + " (Dry run: showing the cost anyway.)")
    baseline_dir = os.path.dirname(os.path.abspath(args.baseline))
    out = args.out or os.path.join(baseline_dir, "recheck-" + now.date().isoformat())
    if args.region != baseline.get("region", args.region):
        m.eprint(f"[{SKILL}] Using the baseline's region `{baseline['region']}` so the results are comparable.")
    args.region = baseline.get("region", args.region)
    args.no_cache = True  # always fresh: the point is to see today's answer
    results = m.run_plan(recon.build_calls(baseline["question"], baseline["brand"]), args, SKILL, out)
    if results is None:
        return
    surfaces = recon.fill_missing(recon.summarise(results, baseline["domain"]))
    after = recon.snapshot(baseline["question"], baseline["domain"], baseline["brand"], baseline["region"],
                           surfaces, now=now, page=baseline.get("page"))
    rows = compare(baseline, surfaces)
    path = write_outputs(baseline, after, rows, out, baseline_dir)
    m.eprint(f"[{SKILL}] {headline(rows, baseline['created_at'][:10], after['created_at'][:10])}")
    print(path)


if __name__ == "__main__":
    main()
