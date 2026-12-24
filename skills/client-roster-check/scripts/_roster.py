"""The client roster file: the starter template, and reading and checking a filled-in one.

Used by init_roster.py and roster_check.py. Nothing in here touches the network. The roster is read
from disk and stays there; roster_check.py sends one question, one brand name and a country code per
check, and never the file, the domain or any other column. (A row with no brand uses the client name
as the brand name.)
"""
import csv
import io
import re

import _agency as a
import _mentionsapi as m

COLUMNS = ["client", "brand", "domain", "question", "region"]
MAX_ROWS = 200
# Made-up businesses on reserved .example domains. roster_check.py skips them if they are left in.
EXAMPLE_ROWS = [
    ["Example Dental Studio", "Example Dental Studio", "example-dental-studio.example",
     "best dentist for nervous patients in Leeds", "gb"],
    ["Example Plumbing Co", "Example Plumbing Co", "example-plumbing.example",
     "emergency plumber open on sundays in Austin", "us"],
    ["Example Flower Shop", "Example Flower Shop", "example-flowers.example",
     "best florist for wedding flowers in Harrogate", "gb"],
]
_EXAMPLE_KEYS = {(m.norm(r[0]), m.norm(r[3])) for r in EXAMPLE_ROWS}


def template():
    return a.csv_text(COLUMNS, EXAMPLE_ROWS)


def client_key(name):
    return m.norm(name)


def clients(rows):
    """Client names in roster order, each once."""
    seen, out = set(), []
    for r in rows:
        k = client_key(r["client"])
        if k not in seen:
            seen.add(k)
            out.append(r["client"])
    return out


def read(path):
    """Read a roster file.

    Returns dict(rows, problems, notes, examples, ignored). rows are
    {line, client, brand, domain, question, region}; region is "" when the row leaves it to --region.
    problems stop a run; notes do not. Rows left over from the template are counted in `examples`
    and left out of rows.
    """
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    first = next((ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
    delimiter = max(",;\t", key=first.count)  # spreadsheets in some locales save with ; or tabs
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    out = {"rows": [], "problems": [], "notes": [], "examples": 0, "ignored": []}
    index, seen = None, {}
    try:
        for rec in reader:
            line = reader.line_num
            cells = [re.sub(r"\s+", " ", c or "").strip() for c in rec]
            if not any(cells) or cells[0].startswith("#"):
                continue
            if index is None:
                names = [c.lower() for c in cells]
                if "question" not in names or not ({"client", "brand"} & set(names)):
                    out["problems"].append(f"The first row must be the header {','.join(COLUMNS)}. "
                                           f"Found: {', '.join(cells)[:120]}")
                    return out
                index = {n: i for i, n in reversed(list(enumerate(names))) if n in COLUMNS}
                out["ignored"] = [c for c, n in zip(cells, names) if n and n not in COLUMNS]
                continue

            def get(name):
                i = index.get(name)
                return cells[i] if i is not None and i < len(cells) else ""

            client, brand = get("client") or get("brand"), get("brand") or get("client")
            question, region = get("question"), get("region").lower()
            if (m.norm(client), m.norm(question)) in _EXAMPLE_KEYS:
                out["examples"] += 1
                continue
            bad = []
            if not client:
                bad.append("no client or brand")
            if not question:
                bad.append("no question")
            if len(brand) > a.MAX_BRAND:
                bad.append(f"the brand is {len(brand)} characters; the limit is {a.MAX_BRAND}")
            bad += [f"the question {p}" for p in a.question_problems(question)]
            if region == "uk":
                bad.append("region uk is not a country code; use gb for the United Kingdom")
            elif region and not re.match(r"^[a-z]{2}$", region):
                bad.append(f"region {region!r} is not a two-letter country code (us, gb, de, ...)")
            if bad:
                out["problems"].append(f"line {line}: " + "; ".join(bad) + ".")
                continue
            key = (m.norm(brand), m.norm(question), region)
            if key in seen:
                out["notes"].append(f"line {line}: same brand, question and region as line {seen[key]}; skipped.")
                continue
            seen[key] = line
            for note in a.question_notes(question, brand):
                out["notes"].append(f"line {line}: the question {note}.")
            out["rows"].append({"line": line, "client": client, "brand": brand, "domain": m.host(get("domain")),
                                "question": question, "region": region})
    except csv.Error as e:
        out["problems"].append(f"line {reader.line_num}: not valid CSV ({e}).")
        return out
    if index is None:
        out["problems"].append(f"The file is empty. It needs the header {','.join(COLUMNS)} and one row per check.")
    elif len(out["rows"]) > MAX_ROWS:
        out["problems"].append(f"The roster has {len(out['rows'])} rows; one run takes up to {MAX_ROWS}. "
                               "Split it into two files.")
    return out
