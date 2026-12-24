"""A pretend MentionsAPI for tests. It replaces urllib.request.urlopen, so nothing opens a socket.

It behaves like the background-check contract the skills rely on:
- POST /v1/check with `Prefer: respond-async` answers 202 with a check id;
- GET /v1/check/{id} answers 200 with the result, or the check's own failure (402 when the
  account could not pay for it);
- the same Idempotency-Key always joins the same check.

Answers come from fixture files, looked up by (query, brand, mode). `balance` makes the account
finite: a check needs its full price to start and is then charged what the fixture says.

The same file is kept in each agency skill's tests folder.
"""
import contextlib
import email.message
import io
import json
import os
import urllib.error
from html.parser import HTMLParser
from unittest import mock

BASE = "http://127.0.0.1:9"
PRICE = {"all_live": 165, "grok_live": 35}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def fixture(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        return json.load(f)


class _Resp:
    def __init__(self, status, body, headers):
        self.status, self._body, self.headers = status, body, headers

    def read(self):
        return json.dumps(self._body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeAPI:
    def __init__(self, bodies=(), balance=None):
        self.answers = {}
        self.balance = balance
        self.jobs = {}       # check id -> (status, body)
        self.by_key = {}     # Idempotency-Key -> check id
        self.posts, self.gets = [], []
        for b in bodies:
            self.add(b)

    def add(self, body):
        self.answers[(body["query"], body["brand"], body["mode"])] = body
        return self

    def asked(self):
        """[(query, brand, mode)] of every check started, in order."""
        return [(p["query"], p["brand"], p["mode"]) for p in self.posts]

    def _start(self, payload, key):
        if key in self.by_key:
            return self.by_key[key]
        body = self.answers.get((payload["query"], payload["brand"], payload["mode"]))
        if body is None:
            raise AssertionError(f"no fixture for {payload['query']!r} / {payload['brand']!r} / {payload['mode']}")
        check_id = f"chk_{len(self.jobs):026d}"
        price = PRICE[payload["mode"]]
        if self.balance is not None and self.balance < price:
            self.jobs[check_id] = (402, {
                "error": "insufficient_balance", "message": "Not enough credits for this check.",
                "balance_cents": self.balance, "required_cents": price,
                "balance_credits": self.balance, "required_credits": price,
                "top_up_url": "https://mentionsapi.com/app/billing", "check_id": check_id})
        else:
            result = dict(body, id=check_id)
            result.pop("_note", None)
            if self.balance is not None:
                self.balance -= result.get("cost_credits", price)
                result["balance_credits"] = result["balance_after_cents"] = self.balance
            self.jobs[check_id] = (200, result)
        self.by_key[key] = check_id
        self.posts.append(dict(payload))
        return check_id

    def __call__(self, req, timeout=None):
        url = req.full_url
        if not url.startswith(BASE + "/v1/check"):
            raise AssertionError(f"test tried to reach {url}")
        headers = {k.lower(): v for k, v in req.header_items()}
        if not headers.get("authorization", "").startswith("Bearer "):
            raise AssertionError("request without a key")
        if req.get_method() == "POST":
            if "respond-async" not in headers.get("prefer", ""):
                raise AssertionError("slow checks must be started as background checks")
            check_id = self._start(json.loads(req.data.decode()), headers["idempotency-key"])
            return _Resp(202, {"status": "running", "check_id": check_id, "retry_after_seconds": 10,
                               "result_url": f"/v1/check/{check_id}"}, email.message.Message())
        check_id = url.split("/v1/check/")[1].split("?")[0]
        self.gets.append(check_id)
        status, body = self.jobs[check_id]
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "error", email.message.Message(),
                                         io.BytesIO(json.dumps(body).encode()))
        return _Resp(200, body, email.message.Message())


@contextlib.contextmanager
def offline(module, api, key="lvk_test_not_a_real_key"):
    """Run code against `api` instead of the network. `module` is the skill's _mentionsapi."""
    env = {"MENTIONSAPI_KEY": key} if key else {"MENTIONSAPI_KEY": "", "MENTIONSAPI_API_KEY": ""}
    with mock.patch.object(module, "API", BASE), \
            mock.patch.object(module.urllib.request, "urlopen", api), \
            mock.patch.object(module.time, "sleep", lambda s: None), \
            mock.patch.dict(os.environ, env):
        yield api


def run_main(main, argv):
    """Call a script's main(argv). Returns (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv) or 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    return code, out.getvalue(), err.getvalue()


class _Checker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.hrefs, self.doctype, self.tags, self.attrs = [], [], [], False, set(), []

    def handle_decl(self, decl):
        self.doctype = decl.lower() == "doctype html"

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        self.attrs += [(tag, k, v) for k, v in attrs]
        if tag == "a":
            self.hrefs.append(dict(attrs).get("href"))
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags.add(tag)
        self.attrs += [(tag, k, v) for k, v in attrs]

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}>, open: {self.stack[-3:]}")
            return
        self.stack.pop()


def check_html(test, page):
    """One self-contained page: well formed, no script, nothing loaded from elsewhere."""
    c = _Checker()
    c.feed(page)
    c.close()
    test.assertTrue(c.doctype, "missing <!doctype html>")
    test.assertEqual(c.errors, [])
    test.assertEqual(c.stack, [], "unclosed tags")
    for banned in ("script", "iframe", "img", "link", "object", "embed", "form", "video", "audio"):
        test.assertNotIn(banned, c.tags)
    for tag, name, value in c.attrs:
        test.assertFalse(name.startswith("on"), f"event handler {name} on <{tag}>")
        test.assertNotIn(name, ("src", "srcset", "style"), f"{name} on <{tag}>")
        if name == "href":
            test.assertEqual(tag, "a")
            test.assertRegex(value or "", r"^https?://")
    test.assertNotIn("@import", page)
    test.assertNotIn("url(", page)
    return c
