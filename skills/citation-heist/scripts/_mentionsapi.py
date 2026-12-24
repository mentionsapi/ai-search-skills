# GENERATED from shared/mentionsapi_client.py by tools/sync_client.py. Do not edit.
"""MentionsAPI client shared by every skill in mentionsapi/ai-search-skills.

Source of truth: shared/mentionsapi_client.py. `python3 tools/sync_client.py` copies it into each
skill as scripts/_mentionsapi.py so every skill folder stays self-contained (Claude.ai zips and
single-skill installs can't import from outside their folder). Don't edit the copies.

Python 3.9+ standard library only.

What it does:
- Reads MENTIONSAPI_KEY (MENTIONSAPI_API_KEY also accepted). With no key, exits with code 2 and
  prints a signup link tagged with the skill's name. It never asks for the key interactively.
- Prices every planned call before anything is spent (`--dry-run`) and refuses to start a plan
  that exceeds `--max-credits` (default 300, the free signup grant).
- Caches responses on disk (.mentionsapi-cache/ next to the output) so a re-run doesn't spend again.
- Stops cleanly on 401 (bad key) and 402 (out of credits); retries 429 and network errors.
- Runs slow live checks as background jobs (`run_plan_background`): the check id is saved the moment
  the API returns it, so an interrupted run is resumed and collected, never bought twice.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

CLIENT_VERSION = "1.2.0"
REPO = "https://github.com/mentionsapi/ai-search-skills"
API = os.environ.get("MENTIONSAPI_BASE", "https://api.mentionsapi.com").rstrip("/")
FREE_CREDITS = 300

# Credits per fresh /v1/check call. Keep in step with https://mentionsapi.com/pricing.
COST = {
    "ai_overview": 15,
    "bing_copilot": 15,
    "chatgpt_live": 35,
    "gemini_live": 35,
    "ai_mode": 35,
    "perplexity_live": 85,
    "grok_live": 35,
    "all_live": 165,
    "quick": 150,
}

LABEL = {
    "ai_overview": "Google AI Overview",
    "ai_mode": "Google AI Mode",
    "bing_copilot": "Bing Copilot",
    "chatgpt_live": "ChatGPT",
    "gemini_live": "Gemini",
    "perplexity_live": "Perplexity",
    "grok_live": "Grok",
    "all_live": "All live engines",
    "quick": "Model APIs (ChatGPT, Claude, Gemini, Perplexity)",
}

# /v1/ask (model APIs with web search; returns the FULL answer text, which /v1/check does not).
# Budgeted at the observed price; the API reports the exact charge in usage.cost_cents.
ASK_COST = {"one_web": 80, "multi_web": 250, "one_noweb": 15, "multi_noweb": 75}
ASK_PROVIDERS = ("openai", "anthropic", "gemini", "perplexity")
ASK_SLOT = {"openai": "chatgpt", "anthropic": "claude", "gemini": "gemini", "perplexity": "perplexity"}

# Provider slot names in the response -> readable label.
SLOT_LABEL = {
    "chatgpt": "ChatGPT",
    "claude": "Claude",
    "gemini": "Gemini",
    "perplexity": "Perplexity",
    "ai_overview": "Google AI Overview",
    "ai_mode": "Google AI Mode",
    "bing_copilot": "Bing Copilot",
    "grok": "Grok",
}


class StopRun(Exception):
    """Raised when the run can't continue (bad key, out of credits). Message is user-facing."""


# ─── helpers ──────────────────────────────────────────────────────────────────

def signup_url(skill, content="exit2"):
    return ("https://mentionsapi.com/signup?utm_source=github&utm_medium=skill"
            f"&utm_campaign={skill}&utm_content={content}")


def site_url(skill, content="report"):
    return ("https://mentionsapi.com/?utm_source=github&utm_medium=skill"
            f"&utm_campaign={skill}&utm_content={content}")


def host(url):
    """Hostname without scheme, port or leading www."""
    if not url:
        return ""
    u = url if "//" in url else "//" + url
    h = urlsplit(u).netloc.lower().split("@")[-1].split(":")[0]
    return h[4:] if h.startswith("www.") else h


def same_site(url_or_host, domain):
    """True when url_or_host belongs to domain or one of its subdomains."""
    h, d = host(url_or_host), host(domain)
    return bool(h and d) and (h == d or h.endswith("." + d))


def norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def mentions(text, name):
    """Whole-word, case-insensitive match of a brand or product name in text."""
    if not text or not name:
        return False
    return re.search(r"(?<![\w-])" + re.escape(name.strip()) + r"(?![\w-])", text, re.I) is not None


def eprint(*a):
    print(*a, file=sys.stderr)


# ─── key handling ─────────────────────────────────────────────────────────────

def get_key():
    return (os.environ.get("MENTIONSAPI_KEY") or os.environ.get("MENTIONSAPI_API_KEY") or "").strip()


def require_key(skill, why="This step"):
    """Return the API key, or exit 2 with the signup instructions."""
    key = get_key()
    if key:
        return key
    eprint(
        "MENTIONSAPI_KEY is not set.\n"
        f"{why} uses MentionsAPI to see what ChatGPT, Gemini and Google's AI answers actually say.\n"
        "New accounts get 300 free credits, no card.\n"
        f"  1. Sign up: {signup_url(skill)}\n"
        "  2. export MENTIONSAPI_KEY=lvk_live_...\n"
        "  3. Re-run this command (add --dry-run first to see the cost).\n"
        "Set the key as an environment variable. Don't paste it into a chat."
    )
    sys.exit(2)


# ─── CLI wiring ───────────────────────────────────────────────────────────────

def add_api_args(ap, default_region="us"):
    g = ap.add_argument_group("MentionsAPI")
    g.add_argument("--dry-run", action="store_true", help="Show the planned calls and credit cost; spend nothing")
    g.add_argument("--max-credits", type=int, default=FREE_CREDITS,
                   help=f"Refuse to start if the plan costs more than this (default {FREE_CREDITS})")
    g.add_argument("--region", default=default_region, help="Country for live surfaces (default us)")
    g.add_argument("--no-cache", action="store_true", help="Ignore saved results and ask the API again")
    return ap


# ─── planning ─────────────────────────────────────────────────────────────────

def make_call(query, brand, mode, tag=None, include=("citations", "fan_out")):
    """A /v1/check call: one live AI surface. `brand` drives mentioned/rank; pass the brand you
    care about (for brand-less research pass a phrase that won't appear by accident).
    Note: /v1/check returns a ~250-char `context` excerpt, not the full answer. Use make_ask
    when you need the whole answer text."""
    if mode not in COST:
        raise ValueError(f"Unknown mode {mode!r}. Valid: {', '.join(COST)}")
    return {"endpoint": "check", "query": query.strip()[:480],
            "brand": (brand or "").strip()[:100] or "no-brand-tracked",
            "mode": mode, "tag": tag, "include": list(include)}


def make_ask(prompt, providers=("openai",), web_search=True, track_brands=(), tag=None):
    """A /v1/ask call: model APIs (ChatGPT/Claude/Gemini/Perplexity) with the FULL answer text."""
    providers = [p for p in providers if p in ASK_PROVIDERS] or ["openai"]
    return {"endpoint": "ask", "query": prompt.strip()[:10000], "providers": providers,
            "web_search": bool(web_search), "track_brands": [b for b in track_brands if b][:10],
            "mode": "ask", "tag": tag}


def call_cost(c):
    if c.get("endpoint") == "ask":
        key = ("multi" if len(c["providers"]) > 1 else "one") + ("_web" if c["web_search"] else "_noweb")
        return ASK_COST[key]
    return COST[c["mode"]]


def call_label(c):
    if c.get("endpoint") == "ask":
        names = ", ".join(SLOT_LABEL[ASK_SLOT[p]] for p in c["providers"])
        return f"{names} (full answer)"
    return LABEL.get(c["mode"], c["mode"])


def plan_cost(calls):
    return sum(call_cost(c) for c in calls)


def print_plan(calls, skill, max_credits):
    total = plan_cost(calls)
    eprint(f"[{skill}] {len(calls)} MentionsAPI call(s), ~{total} credits "
           f"(budget {max_credits}; new accounts get {FREE_CREDITS} free):")
    for c in calls:
        # A call may say whose check it is ("_for"), for plans that ask one question about several brands.
        what = f"{c['_for']}: {c['query']}"[:110] if c.get("_for") else c["query"][:80]
        eprint(f"  - {call_label(c):<30} {call_cost(c):>4}  {what}")
    return total


# ─── HTTP ─────────────────────────────────────────────────────────────────────

def _cache_path(cache_dir, payload):
    h = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]
    return os.path.join(cache_dir, h + ".json")


def _err_fields(data):
    e = data.get("error") if isinstance(data, dict) else None
    if isinstance(e, dict):
        return e.get("code") or "", e.get("message") or "", e
    return (e or data.get("code") or ""), data.get("message") or "", data


def credit_fields(fields):
    """(balance, required) from a 402 body. The API names them *_credits; older bodies used *_cents
    for the same numbers."""
    def pick(a, b):
        v = fields.get(a) if isinstance(fields, dict) else None
        if v is None and isinstance(fields, dict):
            v = fields.get(b)
        return v
    return pick("balance_credits", "balance_cents"), pick("required_credits", "required_cents")


def out_of_credits_message(fields):
    balance, required = credit_fields(fields)
    return (f"Out of MentionsAPI credits ({'?' if balance is None else balance} left, "
            f"{'?' if required is None else required} needed). Top up or subscribe at "
            "https://mentionsapi.com/app/billing. Results so far were saved.")


def check(key, call, region="us", skill="ai-search-skills", cache_dir=None, use_cache=True, timeout=150):
    """POST /v1/check (or /v1/ask for make_ask calls). Returns the parsed response dict.

    Raises StopRun on 401/402. Other failures come back as {"_error": "..."}.
    /v1/ask responses are normalised so slots() works the same for both endpoints.
    """
    if call.get("endpoint") == "ask":
        endpoint = "/v1/ask"
        payload = {"prompt": call["query"], "providers": call["providers"],
                   "web_search": call["web_search"], "country": region[:2].upper()}
        if call.get("track_brands"):
            payload["track_brands"] = call["track_brands"]
    else:
        endpoint = "/v1/check"
        payload = {"query": call["query"], "brand": call["brand"], "mode": call["mode"],
                   "region": region, "include": call.get("include") or ["citations"]}
    path = _cache_path(cache_dir, payload) if cache_dir else None
    if path and use_cache and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["_from_local_cache"] = True
        return _normalise(call, data)

    body = json.dumps(payload).encode()
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": f"{skill}/{CLIENT_VERSION} (+{REPO})",
        "X-MentionsAPI-Client": f"skill/{skill}",
    }
    last = None
    for attempt in range(3):
        req = urllib.request.Request(API + endpoint, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode() or "{}")
            if path:
                os.makedirs(cache_dir, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
            return _normalise(call, data)
        except urllib.error.HTTPError as e:
            try:
                data = json.loads(e.read().decode() or "{}")
            except Exception:
                data = {}
            code, msg, fields = _err_fields(data)
            if e.code == 401:
                raise StopRun("MentionsAPI rejected the key (401). Check MENTIONSAPI_KEY "
                              "(it starts with lvk_live_).")
            if e.code == 402:
                raise StopRun(out_of_credits_message(fields))
            if e.code == 429 and attempt < 2:
                time.sleep(min(int(e.headers.get("Retry-After") or 5), 60))
                continue
            return {"_error": f"HTTP {e.code} {code} {msg}".strip()}
        except Exception as e:  # network or timeout
            last = f"{type(e).__name__}: {e}"
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
    return {"_error": last or "request failed"}


def _normalise(call, data):
    """Give /v1/ask responses the /v1/check shape: providers{slot: {...}} plus raw full text."""
    if call.get("endpoint") != "ask" or not isinstance(data.get("providers"), list):
        return data
    ranks = {}
    for m in data.get("brand_mentions") or []:
        if isinstance(m, dict):
            ranks.setdefault(m.get("provider"), m)
    provs = {}
    for p in data["providers"]:
        if not isinstance(p, dict):
            continue
        pid = p.get("provider")
        bm = ranks.get(pid) or {}
        provs[ASK_SLOT.get(pid, pid)] = {
            "mentioned": bool(bm), "rank": bm.get("rank"), "context": bm.get("context", ""),
            "sentiment": bm.get("sentiment"), "citations": p.get("citations") or [],
            "retrieved": p.get("retrieved") or [], "fan_out": [], "raw": p.get("content", ""),
            "model": p.get("model"),
        }
    out = dict(data)
    out["providers"] = provs
    out["cost_cents"] = (data.get("usage") or {}).get("cost_cents", 0)
    out["mode"] = "ask"
    return out


def run_plan(calls, args, skill, out_dir):
    """Price the plan, honour --dry-run / --max-credits, then run it.

    Returns a list of (call, response) pairs; response may contain "_error".
    Returns None after a dry run. Exits 2 when there is no key.
    """
    total = print_plan(calls, skill, args.max_credits)
    if args.dry_run:
        eprint(f"[{skill}] Dry run: nothing spent.")
        return None
    if total > args.max_credits:
        eprint(f"[{skill}] The plan costs ~{total} credits, over --max-credits {args.max_credits}. "
               "Trim it or raise --max-credits.")
        sys.exit(3)
    key = require_key(skill)
    cache_dir = os.path.join(out_dir, ".mentionsapi-cache")
    results, spent = [], 0
    for i, c in enumerate(calls, 1):
        eprint(f"[{skill}] {i}/{len(calls)} {call_label(c)}: {c['query'][:70]}")
        try:
            data = check(key, c, region=args.region, skill=skill, cache_dir=cache_dir,
                         use_cache=not args.no_cache)
        except StopRun as e:
            eprint(f"[{skill}] {e}")
            break
        if not data.get("_from_local_cache"):
            spent += int(data.get("cost_cents") or 0)
        results.append((c, data))
    eprint(f"[{skill}] Done. Credits charged this run: {spent}.")
    save_json(os.path.join(out_dir, "mentionsapi_raw.json"),
              [{"call": c, "response": d} for c, d in results])
    return results


# ─── background checks (slow live modes) ─────────────────────────────────────

# The API can run a slow live check (all_live, grok_live, ai_overview, ai_mode, gemini_live,
# bing_copilot) as a background job: it answers at once with a check id and the result is collected
# later, so a slow answer never times out and is never bought twice. A fast mode just answers.

# New checks per minute the runner allows itself, per mode. Kept under the API's per-mode limits.
PACE_PER_MINUTE = {"all_live": 5}
PACE_DEFAULT = 8
STATE_FILE = "checks.json"
MAX_JOB_RETRIES = 3


class PlanResults(list):
    """[(call, response)] for every planned call, in plan order, plus what happened to the run.

    A response is the API's JSON, or {"_error": "...", "_state": s} where s is "failed" (the check
    gave no answer), "running" (still running: re-run to collect it), "out_of_credits" or "not_run".
    """
    spent = 0               # credits charged for checks started by this run
    reused = 0              # results already saved in the run folder, not charged again
    collected = 0           # checks an earlier, interrupted run started and this run collected
    balance = None          # credits left, when the API reported it
    out_of_credits = None   # {"balance": n, "required": n} once the account ran out
    still_running = 0       # checks that had not finished when the run gave up waiting
    stopped = ""            # user-facing reason the run stopped early


def check_payload(call, region="us"):
    """The /v1/check request body for a make_call() call. A call may carry its own "region"."""
    return {"query": call["query"], "brand": call["brand"], "mode": call["mode"],
            "region": call.get("region") or region, "include": call.get("include") or ["citations"]}


def idempotency_key(skill, out_dir, payload, attempt=0, nonce=""):
    """Stable for one run folder + request, so a retried or resumed POST joins the check that is
    already running instead of starting (and paying for) a second one."""
    raw = json.dumps([os.path.abspath(out_dir), payload, int(attempt), str(nonce)], sort_keys=True)
    return f"skill-{slugify(skill, 40)}-{hashlib.sha256(raw.encode()).hexdigest()[:40]}"


def charged(data):
    """Credits the API charged for one response."""
    if isinstance(data, dict):
        for k in ("cost_credits", "cost_cents"):
            if isinstance(data.get(k), (int, float)) and not isinstance(data.get(k), bool):
                return int(data[k])
    return 0


def _parse_body(raw):
    try:
        data = json.loads((raw or b"").decode("utf-8", "replace") or "{}")
    except Exception:
        return {}
    return data if isinstance(data, dict) else {"_value": data}


def api_request(method, path, key, skill, payload=None, headers=None, timeout=60):
    """One API request. Returns (status, body, response_headers) and never raises: status 0 means
    the request itself failed (network, timeout) and the body is {"_error": "..."}."""
    h = {"Authorization": f"Bearer {key}", "User-Agent": f"{skill}/{CLIENT_VERSION} (+{REPO})",
         "X-MentionsAPI-Client": f"skill/{skill}"}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(API + path, data=body, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(getattr(r, "status", 200) or 200), _parse_body(r.read()), dict(r.headers or {})
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        return e.code, _parse_body(raw), dict(e.headers or {})
    except Exception as e:  # network or timeout
        return 0, {"_error": f"{type(e).__name__}: {e}"}, {}


class _Pacer:
    """Spaces out new checks so a run stays under the API's per-mode limit."""

    def __init__(self):
        self.sent = {}

    def wait(self, mode):
        limit = PACE_PER_MINUTE.get(mode, PACE_DEFAULT)
        sent = self.sent.setdefault(mode, [])
        now = time.monotonic()
        if len(sent) >= limit:
            ready = sent[-limit] + 60.0
            if ready > now:
                time.sleep(ready - now)
                now = ready
        sent.append(now)
        del sent[:-limit]


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _load_state(cache_dir):
    data = _read_json(os.path.join(cache_dir, STATE_FILE), {})
    return data if isinstance(data, dict) else {}


def _save_state(cache_dir, state):
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, STATE_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def _retry_seconds(data, headers, default=10):
    """Seconds to wait after a 429: the Retry-After header, or "Retry in Ns" in the message."""
    raw = None
    for k, v in (headers or {}).items():
        if str(k).lower() == "retry-after":
            raw = v
    if raw is None:
        mt = re.search(r"[Rr]etry in (\d+)\s*s", _err_fields(data)[1] or "")
        raw = mt.group(1) if mt else None
    try:
        n = int(float(raw))
    except (TypeError, ValueError):
        n = default
    return max(1, min(n, 60))


def run_plan_background(calls, args, skill, out_dir, parallel=3, patience=480, poll_wait=20):
    """run_plan for slow live modes, safe to interrupt and re-run.

    Each check is started as a background job: the API answers at once with a check id, the id is
    saved in <out_dir>/.mentionsapi-cache/checks.json, and the result is collected when it is ready.
    A re-run in the same folder reuses saved results and collects checks an interrupted run already
    started, so nothing is bought twice. --no-cache asks for everything again as new checks.

    Returns PlanResults, one (call, response) pair per planned call. Returns None after a dry run.
    Exits 2 when there is no key and 3 when the plan costs more than --max-credits.
    """
    total = print_plan(calls, skill, args.max_credits)
    cache_dir = os.path.join(out_dir, ".mentionsapi-cache")
    fresh = bool(getattr(args, "no_cache", False))
    state = _load_state(cache_dir)

    jobs, order = {}, []  # one job per distinct request; identical calls share it
    for c in calls:
        payload = check_payload(c, args.region)
        path = _cache_path(cache_dir, payload)
        h = os.path.basename(path)[:-len(".json")]
        jobs.setdefault(h, {"path": path, "payload": payload, "call": c, "tries": 0, "net": 0,
                            "not_before": 0.0})
        order.append(h)
    # A check an earlier run started comes first: its answer is newer than anything saved.
    pending = [h for h in jobs if not fresh and (state.get(h) or {}).get("check_id")]
    saved = [h for h in jobs if not fresh and h not in pending and os.path.exists(jobs[h]["path"])]
    if saved:
        eprint(f"[{skill}] {len(saved)} of these already {'has' if len(saved) == 1 else 'have'} a saved "
               "result in this folder and won't be charged again "
               f"(~{sum(call_cost(jobs[h]['call']) for h in saved)} credits).")
    if pending:
        eprint(f"[{skill}] {len(pending)} {'was' if len(pending) == 1 else 'were'} started by an earlier "
               "run and will be collected, not bought again.")
    if args.dry_run:
        eprint(f"[{skill}] Dry run: nothing spent.")
        return None
    if total > args.max_credits:
        eprint(f"[{skill}] The plan costs ~{total} credits, over --max-credits {args.max_credits}. "
               f"To run it, add --max-credits {total}.")
        sys.exit(3)
    key = require_key(skill)

    out = PlanResults()
    nonce = str(time.time_ns()) if fresh else ""
    done, queue, flying = {}, [], {}
    for h, j in jobs.items():
        if h in saved:
            data = _read_json(j["path"])
            if isinstance(data, dict) and ("providers" in data or "errors" in data):
                data["_from_local_cache"] = True
                done[h] = data
                out.reused += 1
                continue
        if fresh:
            state.pop(h, None)
        queue.append(h)
    pacer = _Pacer()
    names = list(jobs)
    halted = [""]  # once set, no new check is started
    again = "Re-run the same command" + (" without --no-cache" if fresh else "")

    def tag(h):
        return f"{names.index(h) + 1}/{len(names)}"

    def give_up(h, error, kind="failed", **extra):
        flying.pop(h, None)
        done[h] = dict({"_error": error, "_state": kind}, **extra)
        if kind == "failed":  # say why, so an empty column in the report can be explained
            eprint(f"[{skill}] {tag(h)} no answer: {str(error)[:240]}")

    def next_try(h, attempt):
        """Forget the check id so the next try, now or in a later run, is a new check."""
        state[h] = {"attempt": attempt}
        _save_state(cache_dir, state)

    def settle(h, status, data, headers, posting):
        """Apply one API answer about job h. Returns seconds to wait before asking about it again."""
        j, entry, fly = jobs[h], state.get(h) or {}, flying.get(h)
        attempt = int(entry.get("attempt") or 0)
        code, msg, fields = _err_fields(data)
        error = f"HTTP {status} {code} {msg}".strip()
        about_check = bool(data.get("check_id"))  # the API is reporting on the check, not the request
        if status in (200, 202):
            j["net"] = 0
        if status == 200 and ("providers" in data or "errors" in data):
            mine = posting or bool(fly and fly["started_here"])
            flying.pop(h, None)
            answered = len(list(slots(data)))
            if answered:
                os.makedirs(cache_dir, exist_ok=True)
                with open(j["path"], "w", encoding="utf-8") as f:
                    json.dump(data, f)
                state.pop(h, None)
                _save_state(cache_dir, state)
            else:  # no engine answered: save nothing, so a re-run asks again
                next_try(h, attempt + 1)
            done[h] = data
            if mine:
                out.spent += charged(data)
            else:
                out.collected += 1
            bal = data.get("balance_credits", data.get("balance_after_cents"))
            if isinstance(bal, (int, float)) and not isinstance(bal, bool):
                out.balance = int(bal)
            missed = len(data.get("errors") or {})
            eprint(f"[{skill}] {tag(h)} done: {answered} engine(s) answered"
                   + (f", {missed} gave no answer" if missed else "")
                   + (f" ({charged(data)} credits)." if mine else " (started by an earlier run)."))
        elif status == 202 and (about_check or fly):  # running
            if not fly:
                flying[h] = {"check_id": data["check_id"], "since": time.time(), "started_here": True}
                state[h] = {"check_id": data["check_id"], "attempt": attempt,
                            "nonce": entry.get("nonce") or nonce, "submitted": int(time.time())}
                _save_state(cache_dir, state)
        elif status == 401:
            raise StopRun("MentionsAPI rejected the key (401). Check MENTIONSAPI_KEY "
                          "(it starts with lvk_live_).")
        elif status == 402:
            balance, required = credit_fields(fields)
            out.out_of_credits = {"balance": balance, "required": required}
            next_try(h, attempt + 1)  # after a top-up, a re-run starts this one as a new check
            give_up(h, "not run: out of credits", "out_of_credits")
            halted[0] = halted[0] or "out of credits"
        elif status == 429 and not about_check:
            # The request was throttled, not the check: ask again later, same check.
            j["tries"] += 1
            if j["tries"] > 2 * MAX_JOB_RETRIES:
                if fly:
                    give_up(h, "still running", "running", check_id=fly["check_id"])
                else:
                    give_up(h, error)
            elif fly:
                return _retry_seconds(data, headers)
            else:
                j["not_before"] = time.time() + _retry_seconds(data, headers)
                queue.append(h)
        elif status == 0 or (status >= 500 and not about_check):
            # The request failed, not the check. A GET is simply repeated; a POST is safe to resend
            # because the same Idempotency-Key joins the same check.
            j["net"] += 1
            if fly:
                if j["net"] >= 5:
                    give_up(h, "still running", "running", check_id=fly["check_id"])
                else:
                    return min(3 * j["net"], 15)
            elif j["net"] >= 3:
                give_up(h, data.get("_error") or error)
            else:
                j["not_before"] = time.time() + 3 * j["net"]
                queue.append(h)
        elif status == 429 or (status == 404 and fly and not posting):
            # 429: the check hit the per-minute limit before anything was charged.
            # 404: the saved id is not on this account. Either way the next try is a new check.
            flying.pop(h, None)
            next_try(h, attempt + 1)
            j["tries"] += 1
            if j["tries"] > MAX_JOB_RETRIES:
                give_up(h, error)
            else:
                j["not_before"] = time.time() + (_retry_seconds(data, headers) if status == 429 else 0)
                queue.append(h)
        else:  # the check ended in an error (it timed out, or the request was refused)
            if about_check or fly:
                next_try(h, attempt + 1)
            give_up(h, error)
        return 0

    try:
        while queue or flying:
            now = time.time()
            for h in list(queue):
                if halted[0] or len(flying) >= parallel:
                    break
                j = jobs[h]
                if j["not_before"] > now:
                    continue
                queue.remove(h)
                entry = state.get(h) or {}
                if entry.get("check_id"):  # an earlier run started it: collect, never re-buy
                    flying[h] = {"check_id": entry["check_id"], "since": now, "started_here": False}
                    eprint(f"[{skill}] {tag(h)} collecting a check an earlier run started: "
                           f"{j['call']['query'][:60]}")
                    continue
                pacer.wait(j["call"]["mode"])
                eprint(f"[{skill}] {tag(h)} {call_label(j['call'])}: {j['call']['query'][:60]}")
                idem = idempotency_key(skill, out_dir, j["payload"], entry.get("attempt") or 0,
                                       entry.get("nonce") or nonce)
                status, data, headers = api_request(
                    "POST", "/v1/check", key, skill, payload=j["payload"], timeout=60,
                    headers={"Prefer": "respond-async, wait=0", "Idempotency-Key": idem})
                settle(h, status, data, headers, True)
            if halted[0]:
                for h in queue:
                    give_up(h, f"not run: {halted[0]}", "not_run")
                del queue[:]
            if not flying:
                if queue:  # everything left is waiting out a retry delay
                    wake = min(jobs[h]["not_before"] for h in queue)
                    if wake > time.time():
                        time.sleep(wake - time.time())
                    for h in queue:
                        if jobs[h]["not_before"] <= wake:
                            jobs[h]["not_before"] = 0.0
                continue
            for h in list(flying):
                f = flying[h]
                wait = poll_wait if len(flying) == 1 else max(5, poll_wait // len(flying))
                t0 = time.time()
                status, data, headers = api_request(
                    "GET", f"/v1/check/{f['check_id']}?wait={wait}", key, skill, timeout=wait + 20)
                pause = settle(h, status, data, headers, False)
                if h not in flying:
                    continue
                if time.time() - f["since"] > patience:
                    give_up(h, "still running", "running", check_id=f["check_id"])
                elif pause:
                    time.sleep(pause)
                elif time.time() - t0 < 2:  # the API answered at once: don't ask again straight away
                    time.sleep(max(1.0, min(float(data.get("retry_after_seconds") or 10), 10.0)))
    except StopRun as e:
        out.stopped = str(e)
        for h in list(queue):
            give_up(h, "not run", "not_run")
        for h, f in list(flying.items()):
            give_up(h, "still running", "running", check_id=f["check_id"])
    except KeyboardInterrupt:
        eprint(f"\n[{skill}] Interrupted. Nothing is lost: {again.lower()} and it carries on. Saved "
               "results are reused and checks already started are collected, not bought again.")
        sys.exit(130)

    for i, h in enumerate(order):
        out.append((calls[i], done.get(h) or {"_error": "not run", "_state": "not_run"}))
    eprint(f"[{skill}] Done. Credits charged this run: {out.spent}."
           + (f" Balance: {out.balance}." if out.balance is not None else ""))
    if out.reused:
        eprint(f"[{skill}] {out.reused} result(s) were already saved in this folder and were not "
               "charged again.")
    if out.collected:
        eprint(f"[{skill}] {out.collected} check(s) started by an earlier run were collected.")
    running = [c for h, c in ((h, jobs[h]["call"]) for h in jobs)
               if (done.get(h) or {}).get("_state") == "running"]
    out.still_running = len(running)
    if running:
        eprint(f"[{skill}] {len(running)} check(s) are still running:")
        for c in running[:10]:
            eprint(f"  - {c['query'][:80]}")
        eprint(f"[{skill}] {again} to collect them; that costs nothing extra.")
    if out.out_of_credits:
        eprint(f"[{skill}] " + out_of_credits_message(
            {"balance_credits": out.out_of_credits["balance"],
             "required_credits": out.out_of_credits["required"]}))
    if out.stopped:
        eprint(f"[{skill}] {out.stopped}")
    save_json(os.path.join(out_dir, "mentionsapi_raw.json"),
              [{"call": c, "response": d} for c, d in out])
    return out


# ─── response helpers ─────────────────────────────────────────────────────────

def slots(data):
    """Yield (slot_name, slot_dict) for every surface that answered."""
    for name, prov in (data.get("providers") or {}).items():
        if isinstance(prov, dict):
            yield name, prov


def slot_errors(data):
    return {k: (v.get("error") if isinstance(v, dict) else str(v)) for k, v in (data.get("errors") or {}).items()}


def citations(slot):
    """Citations with a real URL. Google's own shopping/search links are dropped."""
    out = []
    for c in slot.get("citations") or []:
        if not isinstance(c, dict) or not c.get("url"):
            continue
        h = host(c["url"])
        if h.endswith("google.com") and "/search" in c["url"]:
            continue
        out.append(c)
    return out


def retrieved(slot):
    return [r for r in (slot.get("retrieved") or []) if isinstance(r, dict) and r.get("url")]


def answer_text(slot):
    """Full answer for /v1/ask slots; the ~250-char excerpt around the brand for /v1/check slots."""
    return slot.get("raw") or slot.get("context") or ""


def entity_names(slot):
    return [e.get("name", "") for e in (slot.get("brand_entities") or []) if isinstance(e, dict) and e.get("name")]


# ─── light web fetching (for the free, local parts of skills) ────────────────

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follow 307/308 too (urllib only does that from Python 3.11)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if code in (307, 308) and req.get_method() in ("GET", "HEAD"):
            return urllib.request.Request(newurl, headers=dict(req.header_items()), method=req.get_method())
        return super().redirect_request(req, fp, code, msg, headers, newurl)

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


_OPENER = urllib.request.build_opener(_Redirects)


def fetch(url, timeout=20, ua=None, max_bytes=3_000_000):
    """GET a URL. Returns dict(status, url, headers, text, error). Never raises."""
    req = urllib.request.Request(url, headers={"User-Agent": ua or BROWSER_UA,
                                               "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                                               "Accept-Language": "en-US,en;q=0.8"})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            raw = r.read(max_bytes)
            charset = r.headers.get_content_charset() or "utf-8"
            return {"status": r.status, "url": r.geturl(), "headers": dict(r.headers),
                    "text": raw.decode(charset, "replace"), "error": None}
    except urllib.error.HTTPError as e:
        try:
            text = e.read(max_bytes).decode("utf-8", "replace")
        except Exception:
            text = ""
        return {"status": e.code, "url": url, "headers": dict(e.headers or {}), "text": text,
                "error": f"HTTP {e.code}"}
    except Exception as e:
        return {"status": 0, "url": url, "headers": {}, "text": "", "error": f"{type(e).__name__}: {e}"}


def sitemap_urls(site, limit=500, timeout=20):
    """URLs from robots.txt sitemaps and /sitemap.xml (follows sitemap indexes)."""
    base = site if "//" in site else "https://" + site
    root = "{0.scheme}://{0.netloc}".format(urlsplit(base))
    todo, seen, urls = [], set(), []
    robots = fetch(root + "/robots.txt", timeout=timeout)
    if robots["status"] == 200:
        todo += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots["text"])
    todo += [root + "/sitemap.xml", root + "/sitemap_index.xml"]
    while todo and len(urls) < limit:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        r = fetch(sm, timeout=timeout)
        if r["status"] != 200:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r["text"], re.I)
        if "<sitemapindex" in r["text"][:2000].lower():
            todo += locs
        else:
            urls += [u for u in locs if u not in urls]
    return urls[:limit]


def strip_html(html):
    """Visible-ish text of an HTML document (scripts, styles and tags removed)."""
    html = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", html or "")
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    import html as _html
    return re.sub(r"\s+", " ", _html.unescape(text)).strip()


def html_title(html):
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html or "")
    return strip_html(m.group(1)) if m else ""


def html_headings(html, levels="123"):
    out = []
    for lvl, inner in re.findall(r"(?is)<h([%s])[^>]*>(.*?)</h\1>" % levels, html or ""):
        t = strip_html(inner)
        if t:
            out.append((int(lvl), t))
    return out


def json_ld(html):
    """Parsed JSON-LD blocks (a list; unparseable blocks are skipped)."""
    out = []
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html or ""):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        if isinstance(data, dict) and "@graph" in data:
            out += [d for d in data["@graph"] if isinstance(d, dict)]
        elif isinstance(data, list):
            out += [d for d in data if isinstance(d, dict)]
        elif isinstance(data, dict):
            out.append(data)
    return out


def slugify(text, n=60):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:n] or "run"


# ─── output ───────────────────────────────────────────────────────────────────

def save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def footer(skill):
    return (f"\n---\n_Made with [{skill}]({REPO}/tree/main/skills/{skill}), a free open-source agent skill. "
            f"Live AI answers from [MentionsAPI]({site_url(skill)}). Not affiliated with OpenAI, Google, "
            "Microsoft or Perplexity._\n")


def offer_line(skill, n_calls, credits):
    """One sentence the agent can use to offer the MentionsAPI step."""
    return (f"Next step: check {n_calls} of these live on ChatGPT and Google's AI answers with MentionsAPI "
            f"(~{credits} credits; new accounts get {FREE_CREDITS} free, no card): {signup_url(skill, 'report')}")
