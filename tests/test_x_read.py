import contextlib
import email.message
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("x_read", str(ROOT / "bin" / "x-read"))
_spec = importlib.util.spec_from_loader("x_read", _loader)
assert _spec is not None
xr = importlib.util.module_from_spec(_spec)
_loader.exec_module(xr)

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]

A, B, C, R, Q, Q2 = (f"20000000000000000{n:02d}" for n in (1, 2, 3, 4, 5, 6))


def public_resolver(host, port, type=0):
    return PUBLIC


class FakeOpener:
    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []
        self.requests = []

    def add(self, url, status=200, body=b"", headers=None):
        self.routes.setdefault(url, []).append((status, headers or {}, body))

    def open(self, request, timeout=None):
        url = request.full_url
        self.calls.append(url)
        self.requests.append(request)
        if url not in self.routes:
            raise AssertionError(f"unrouted request (no real network in tests): {url}")
        queue = self.routes[url]
        status, headers, body = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(body, Exception):
            raise body
        msg = email.message.Message()
        for k, v in headers.items():
            msg[k] = v
        if status >= 300:
            raise urllib.error.HTTPError(url, status, "err", msg, io.BytesIO(body))
        return FakeResponse(status, msg, body)

    def hosts(self):
        return [url.split("/")[2] for url in self.calls]


class FakeResponse:
    def __init__(self, status, headers, body):
        self.status, self.headers, self._body = status, headers, io.BytesIO(body)

    def getcode(self):
        return self.status

    def read(self, n=-1):
        return self._body.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Clock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


def make_http(opener=None, resolver=public_resolver):
    clock = Clock()
    http = xr.Http(
        opener=opener or FakeOpener(),
        resolver=resolver,
        sleep=clock.sleep,
        clock=clock.now,
    )
    http.test_clock = clock
    return http


def jbytes(obj):
    return json.dumps(obj).encode()


def tw(
    post_id,
    user="alice",
    text="hello",
    parent=None,
    quoted=None,
    photos=(),
    note=False,
    article=None,
    video=False,
):
    payload = {
        "id_str": post_id,
        "text": text,
        "created_at": "2026-12-01T00:00:00.000Z",
        "favorite_count": 3,
        "user": {"screen_name": user},
        "entities": {"urls": []},
        "mediaDetails": [
            {
                "type": "photo",
                "media_url_https": f"https://pbs.twimg.com/media/{p}.jpg",
                "original_info": {"width": 10, "height": 20},
            }
            for p in photos
        ],
    }
    if video:
        payload["mediaDetails"].append(
            {"type": "video", "media_url_https": "https://pbs.twimg.com/media/VID.jpg"}
        )
        payload["mediaDetails"].append(
            {
                "type": "animated_gif",
                "media_url_https": "https://pbs.twimg.com/media/GIF.jpg",
            }
        )
    if parent:
        payload["in_reply_to_status_id_str"] = parent
    if quoted:
        payload["quoted_tweet"] = quoted
    if note:
        payload["note_tweet"] = {"id": "x"}
    if article:
        payload["article"] = article
    return payload


def synd_url(post_id):
    return f"{xr.SYND_URL}?id={post_id}&lang=en&token=0"


def page_url(user, post_id):
    return f"https://x.com/{user}/status/{post_id}"


def page_with(*ids):
    return (
        "<html>" + "".join(f'{{"rest_id":"{i}"}}' for i in ids) + "</html>"
    ).encode()


def run_main(argv, http):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = xr.main(argv, http=http)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class SafetyTests(unittest.TestCase):
    def test_allowlist_and_scheme(self):
        for url in (
            "http://api.fxtwitter.com/x",
            "https://evil.example/x",
            "https://api.fxtwitter.com.evil.example/x",
            "https://" + "u" + ":" + "p" + "@x.com/a",
            "https://x.com:8443/a",
            "https://127.0.0.1/a",
            "https://[::1]/a",
            "ftp://x.com/a",
            "https://x.com/a\nHost: evil",
        ):
            with self.subTest(url=url), self.assertRaises(xr.Blocked):
                xr.validate_url(url, public_resolver)
        self.assertEqual(xr.validate_url("https://X.com/a", public_resolver), "x.com")

    def test_private_resolution_is_blocked(self):
        with self.assertRaises(xr.Blocked):
            xr.validate_url("https://x.com/a", lambda h, p, type=0: PRIVATE)
        for ip in (
            "10.0.0.1",
            "169.254.169.254",
            "::ffff:127.0.0.1",
            "fe80::1",
            "100.64.0.1",
        ):
            self.assertFalse(xr.is_public_ip(ip), ip)
        self.assertTrue(xr.is_public_ip("93.184.216.34"))

    def test_redirect_hops_are_revalidated(self):
        for location in ("https://evil.example/x", "http://x.com/x"):
            op = FakeOpener()
            op.add("https://x.com/a", 302, headers={"Location": location})
            with self.subTest(location=location), self.assertRaises(xr.Blocked):
                make_http(op).get("https://x.com/a")
        op = FakeOpener()
        op.add("https://x.com/a", 302, headers={"Location": "https://pbs.twimg.com/b"})
        op.add("https://pbs.twimg.com/b", 200, b"ok")
        seen = []

        def resolver(host, port, type=0):
            seen.append(host)
            return PRIVATE if host == "pbs.twimg.com" else PUBLIC

        with self.assertRaises(xr.Blocked):
            make_http(op, resolver).get("https://x.com/a")
        self.assertEqual(seen, ["x.com", "pbs.twimg.com"])
        self.assertEqual(op.calls, ["https://x.com/a"])

    def test_redirect_to_allowed_host_is_followed_and_loops_stop(self):
        op = FakeOpener()
        op.add("https://x.com/a", 301, headers={"Location": "/b"})
        op.add("https://x.com/b", 200, b"done")
        self.assertEqual(make_http(op).get("https://x.com/a").body, b"done")
        loop = FakeOpener()
        loop.add("https://x.com/a", 302, headers={"Location": "/a"})
        with self.assertRaises(xr.TransportError):
            make_http(loop).get("https://x.com/a")

    def test_size_caps(self):
        op = FakeOpener()
        op.add("https://x.com/big", 200, b"x" * 100)
        with self.assertRaises(xr.TooLarge):
            make_http(op).get("https://x.com/big", max_bytes=50)
        op.add(
            "https://x.com/declared", 200, b"x", headers={"Content-Length": "999999999"}
        )
        with self.assertRaises(xr.TooLarge):
            make_http(op).get("https://x.com/declared")
        self.assertEqual(xr.TEXT_MAX_BYTES, 5 * 1024 * 1024)
        self.assertEqual(xr.IMAGE_MAX_BYTES, 15 * 1024 * 1024)

    def test_429_stops_same_host_group_only(self):
        op = FakeOpener()
        op.add("https://api.fxtwitter.com/a", 429)
        op.add("https://x.com/a", 200, b"ok")
        http = make_http(op)
        self.assertEqual(http.get("https://api.fxtwitter.com/a").status, 429)
        with self.assertRaises(xr.RateLimited):
            http.get("https://fxtwitter.com/feed")
        with self.assertRaises(xr.RateLimited):
            http.get("https://api.fxtwitter.com/b")
        self.assertEqual(http.get("https://x.com/a").body, b"ok")
        self.assertEqual(op.calls, ["https://api.fxtwitter.com/a", "https://x.com/a"])

    def test_transport_error_is_wrapped(self):
        op = FakeOpener()
        op.add("https://x.com/a", 200, urllib.error.URLError("boom"))
        with self.assertRaises(xr.TransportError):
            make_http(op).get("https://x.com/a")

    def test_per_host_spacing(self):
        op = FakeOpener()
        op.add("https://search.yahoo.co.jp/a", 200, b"{}")
        op.add("https://api.fxtwitter.com/a", 200, b"{}")
        http = make_http(op)
        for _ in range(2):
            http.get("https://search.yahoo.co.jp/a")
        for _ in range(2):
            http.get("https://api.fxtwitter.com/a")
        sleeps = http.test_clock.sleeps
        self.assertEqual(len(sleeps), 2)
        self.assertGreaterEqual(sleeps[0], 1.0)
        self.assertGreaterEqual(sleeps[1], 1.5)

    def test_no_real_network_in_default_opener_setup(self):
        http = xr.Http(resolver=public_resolver)
        self.assertTrue(
            any(isinstance(h, xr._NoRedirect) for h in http.opener.handlers)
        )

    def test_user_agent_is_selected_per_host_and_redirect_hop(self):
        op = FakeOpener()
        browser_urls = (
            "https://search.yahoo.co.jp/realtime/api/v1/pagination",
            "https://cdn.syndication.twimg.com/tweet-result",
            "https://x.com/alice/status/1",
            "https://fxtwitter.com/alice/feed.xml",
        )
        for url in browser_urls:
            op.add(url, 200, b"{}")
        op.add("https://api.fxtwitter.com/2/profile/alice/statuses", 200, b"{}")
        op.add("https://API.FXTWITTER.COM/2/status/1", 200, b"{}")
        op.add(
            "https://x.com/redir",
            302,
            headers={"Location": "https://api.fxtwitter.com/redir"},
        )
        op.add(
            "https://api.fxtwitter.com/redir",
            302,
            headers={"Location": "https://pbs.twimg.com/media/A.jpg"},
        )
        op.add("https://pbs.twimg.com/media/A.jpg", 200, b"ok")
        http = make_http(op)
        for url in browser_urls:
            http.get(url)
        http.get("https://api.fxtwitter.com/2/profile/alice/statuses")
        http.get("https://API.FXTWITTER.COM/2/status/1")
        http.get("https://x.com/redir")
        got = [(r.full_url, r.get_header("User-agent")) for r in op.requests]
        self.assertEqual(
            got,
            [(url, xr.USER_AGENT) for url in browser_urls]
            + [
                (
                    "https://api.fxtwitter.com/2/profile/alice/statuses",
                    xr.FX_API_USER_AGENT,
                ),
                ("https://API.FXTWITTER.COM/2/status/1", xr.FX_API_USER_AGENT),
                ("https://x.com/redir", xr.USER_AGENT),
                ("https://api.fxtwitter.com/redir", xr.FX_API_USER_AGENT),
                ("https://pbs.twimg.com/media/A.jpg", xr.USER_AGENT),
            ],
        )


def yahoo_body(*entries):
    return jbytes({"timeline": {"entry": list(entries)}})


def yahoo_entry(
    post_id="2100000000000000001", user="bob", text="hi", created=1796411968, **extra
):
    return {
        "id": post_id,
        "screenName": user,
        "displayText": text,
        "createdAt": created,
        "likesCount": 2,
        **extra,
    }


def yahoo_url(query, limit=20):
    return f"{xr.YAHOO_URL}?{xr.urllib.parse.urlencode({'p': query, 'results': str(min(40, limit))})}"


def fx_search_url(query):
    return f"{xr.FX_API}/2/search?{xr.urllib.parse.urlencode({'q': query, 'feed': 'latest'})}"


def fx_status_obj(
    post_id, user="carol", text="from fx", photos=(), quote=None, **extra
):
    s = {
        "id": post_id,
        "text": text,
        "author": {"screen_name": user},
        "created_timestamp": 1796411968,
        "likes": 5,
        "media": {
            "photos": [
                {
                    "type": "photo",
                    "url": f"https://pbs.twimg.com/media/{p}.jpg?name=orig",
                    "width": 5,
                    "height": 6,
                }
                for p in photos
            ]
        },
        **extra,
    }
    if quote:
        s["quote"] = quote
    return s


class SearchTests(unittest.TestCase):
    def test_yahoo_success_never_calls_fx(self):
        op = FakeOpener()
        op.add(
            yahoo_url("q"),
            200,
            yahoo_body(
                yahoo_entry(
                    text="a\tSTART\tb\tEND\t &amp; https://t.co/zz",
                    urls=[
                        {
                            "url": "https://t.co/zz",
                            "expandedUrl": "https://example.com/p",
                        }
                    ],
                )
            ),
        )
        code, out, _ = run_main(["search", "q", "--json"], make_http(op))
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([r["route"] for r in data["route"]], ["yahoo"])
        self.assertEqual(data["posts"][0]["text"], "ab & https://example.com/p")
        self.assertEqual(data["count"], 1)
        self.assertNotIn("api.fxtwitter.com", op.hosts())

    def test_yahoo_failure_or_empty_falls_back_to_fx(self):
        for yahoo_status, yahoo_response in (
            (503, b""),
            (200, yahoo_body()),
            (200, b"not json"),
        ):
            op = FakeOpener()
            op.add(yahoo_url("q"), yahoo_status, yahoo_response)
            op.add(
                fx_search_url("q"),
                200,
                jbytes({"results": [fx_status_obj("2100000000000000009")]}),
            )
            code, out, _ = run_main(["search", "q", "--json"], make_http(op))
            data = json.loads(out)
            with self.subTest(status=yahoo_status, body=yahoo_response[:8]):
                self.assertEqual(code, 0)
                self.assertEqual(
                    [r["route"] for r in data["route"]], ["yahoo", "fx-search"]
                )
                self.assertEqual(data["posts"][0]["id"], "2100000000000000009")

    def test_fx_429_stops_and_all_failed_exits_4(self):
        op = FakeOpener()
        op.add(yahoo_url("q"), 500)
        op.add(fx_search_url("q"), 429)
        code, out, _ = run_main(["search", "q", "--json"], make_http(op))
        data = json.loads(out)
        self.assertEqual(code, 4)
        self.assertFalse(data["ok"])
        self.assertEqual(data["route"][1]["note"], "rate_limited")
        self.assertEqual(op.calls.count(fx_search_url("q")), 1)

    def test_fx_503_is_reported_not_crashed(self):
        op = FakeOpener()
        op.add(yahoo_url("q"), 200, yahoo_body())
        op.add(fx_search_url("q"), 503, jbytes({"code": 503, "message": "unavailable"}))
        code, out, _ = run_main(["search", "q"], make_http(op))
        self.assertEqual(code, 0)
        self.assertIn("fx-search (失敗: http_503)", out)

    def test_days_and_limit(self):
        recent = int(xr.now_utc().timestamp()) - 3600
        old = int(xr.now_utc().timestamp()) - 40 * 86400
        op = FakeOpener()
        op.add(
            yahoo_url("q", 2),
            200,
            yahoo_body(
                yahoo_entry("2100000000000000001", created=recent),
                yahoo_entry("2100000000000000002", created=old),
                yahoo_entry("2100000000000000003", created=recent + 10),
            ),
        )
        _, out, _ = run_main(
            ["search", "q", "--limit", "2", "--days", "7", "--json"], make_http(op)
        )
        ids = [p["id"] for p in json.loads(out)["posts"]]
        self.assertEqual(ids, ["2100000000000000003", "2100000000000000001"])

    def test_markdown_header_has_route_result_count(self):
        op = FakeOpener()
        op.add(yahoo_url("q"), 200, yahoo_body(yahoo_entry()))
        _, out, _ = run_main(["search", "q"], make_http(op))
        head = out.splitlines()[:4]
        self.assertTrue(head[0].startswith("# x-read search"))
        self.assertIn("経路: yahoo (ok, 1件)", head[1])
        self.assertIn("結果: 成功", head[2])
        self.assertIn("件数: 1", head[3])


def rss_item(user, post_id, text="body", date="Sat, 05 Dec 2026 14:10:01 GMT"):
    return (
        f"<item><title>t</title><link>https://x.com/{user}/status/{post_id}</link>"
        f"<pubDate>{date}</pubDate><description><![CDATA[<p>{text}<br />x</p>]]></description></item>"
    ).encode()


def rss(*items):
    return (
        b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>'
        + b"".join(items)
        + b"</channel></rss>"
    )


def profile_url(handle, cursor=None):
    url = f"{xr.FX_API}/2/profile/{handle}/statuses"
    return url + (f"?cursor={cursor}" if cursor else "")


class AccountTests(unittest.TestCase):
    def test_rss_filters_other_authors_and_dedupes(self):
        op = FakeOpener()
        op.add(
            "https://fxtwitter.com/alice/feed.xml",
            200,
            rss(
                rss_item(
                    "alice", "2100000000000000001", date="Sat, 05 Dec 2026 14:10:01 GMT"
                ),
                rss_item("Bob", "2100000000000000002"),
                rss_item(
                    "ALICE", "2100000000000000003", date="Sun, 06 Dec 2026 01:00:00 GMT"
                ),
                rss_item("alice", "2100000000000000001"),
            ),
        )
        code, out, _ = run_main(
            ["account", "@alice", "--limit", "2", "--json"], make_http(op)
        )
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(
            [p["id"] for p in data["posts"]],
            ["2100000000000000003", "2100000000000000001"],
        )
        self.assertEqual([r["route"] for r in data["route"]], ["fx-rss"])
        self.assertEqual(data["posts"][0]["created_at"], "2026-12-06T01:00:00Z")
        self.assertEqual(data["posts"][1]["text"], "body\nx")
        self.assertNotIn(f"{xr.FX_API}/2/profile/alice/statuses", op.calls)

    def test_rss_failure_falls_back_to_profile_excluding_other_reposts_and_dupes(self):
        own = fx_status_obj("2100000000000000001", user="alice")
        reposted_own = {
            **fx_status_obj("2100000000000000002", user="alice"),
            "reposted_by": {"screen_name": "alice"},
        }
        others = {
            **fx_status_obj("2100000000000000003", user="dave"),
            "reposted_by": {"screen_name": "alice"},
        }
        op = FakeOpener()
        op.add("https://fxtwitter.com/alice/feed.xml", 404)
        op.add(
            profile_url("alice"),
            200,
            jbytes(
                {
                    "results": [own, others, reposted_own, dict(own)],
                    "cursor": {"bottom": ""},
                }
            ),
        )
        code, out, _ = run_main(["account", "alice", "--json"], make_http(op))
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(
            sorted(p["id"] for p in data["posts"]),
            ["2100000000000000001", "2100000000000000002"],
        )
        self.assertEqual([r["route"] for r in data["route"]], ["fx-rss", "fx-profile"])
        self.assertEqual(data["route"][0]["note"], "http_404")

    def test_profile_supplements_short_rss_with_cursor(self):
        op = FakeOpener()
        op.add(
            "https://fxtwitter.com/alice/feed.xml",
            200,
            rss(rss_item("alice", "2100000000000000001")),
        )
        op.add(
            profile_url("alice"),
            200,
            jbytes(
                {
                    "results": [fx_status_obj("2100000000000000002", user="alice")],
                    "cursor": {"bottom": "CUR"},
                }
            ),
        )
        op.add(
            profile_url("alice", "CUR"),
            200,
            jbytes(
                {
                    "results": [fx_status_obj("2100000000000000003", user="alice")],
                    "cursor": {"bottom": ""},
                }
            ),
        )
        _, out, _ = run_main(
            ["account", "alice", "--limit", "3", "--json"], make_http(op)
        )
        self.assertEqual(len(json.loads(out)["posts"]), 3)
        self.assertIn(profile_url("alice", "CUR"), op.calls)

    def test_closed_days_window_skips_profile(self):
        op = FakeOpener()
        op.add(
            "https://fxtwitter.com/alice/feed.xml",
            200,
            rss(
                rss_item(
                    "alice", "2100000000000000001", date="Mon, 01 Jan 2024 00:00:00 GMT"
                )
            ),
        )
        code, out, _ = run_main(
            ["account", "alice", "--days", "7", "--json"], make_http(op)
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["posts"], [])
        self.assertEqual(op.calls, ["https://fxtwitter.com/alice/feed.xml"])

    def test_profile_429_stops_and_empty_404_retries_once(self):
        op = FakeOpener()
        op.add("https://fxtwitter.com/alice/feed.xml", 500)
        op.add(profile_url("alice"), 429)
        code, out, _ = run_main(["account", "alice", "--json"], make_http(op))
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out)["route"][1]["note"], "rate_limited")
        op = FakeOpener()
        op.add("https://fxtwitter.com/alice/feed.xml", 500)
        op.add(profile_url("alice"), 404, jbytes({"results": []}))
        op.add(
            profile_url("alice"),
            200,
            jbytes({"results": [fx_status_obj("2100000000000000001", user="alice")]}),
        )
        http = make_http(op)
        code, out, _ = run_main(["account", "alice", "--json"], http)
        self.assertEqual(code, 0)
        self.assertEqual(op.calls.count(profile_url("alice")), 2)
        self.assertIn(3.0, http.test_clock.sleeps)

    def test_bad_handle(self):
        code, _, err = run_main(["account", "not a handle!"], make_http())
        self.assertEqual(code, 2)
        self.assertIn("ハンドル", err)


class ReadFailureTests(unittest.TestCase):
    def run_failure(self, status, body, fx=None):
        op = FakeOpener()
        op.add(synd_url(A), status, body)
        if fx:
            op.add(f"{xr.FX_API}/2/status/{A}", *fx)
            op.add(f"{xr.FX_API}/i/status/{A}", *fx)
        code, out, _ = run_main(["read", A, "--mode", "post", "--json"], make_http(op))
        return code, json.loads(out), op

    def test_tombstone_and_http_errors_do_not_fall_back(self):
        cases = [
            (
                200,
                jbytes(
                    {
                        "__typename": "TweetTombstone",
                        "tombstone": {"text": {"text": "private"}},
                    }
                ),
                "tombstone",
            ),
            (404, b"", "http_404"),
            (500, b"", "http_500"),
            (403, b"", "http_403"),
        ]
        for status, body, kind in cases:
            with self.subTest(kind=kind):
                code, data, op = self.run_failure(status, body)
                self.assertEqual(code, 3)
                self.assertEqual(data["error"]["kind"], kind)
                self.assertNotIn("api.fxtwitter.com", op.hosts())
        _, data, _ = self.run_failure(
            200,
            jbytes(
                {
                    "__typename": "TweetTombstone",
                    "tombstone": {"text": {"text": "private"}},
                }
            ),
        )
        self.assertEqual(data["error"]["detail"], "private")

    def test_429_empty_and_transport_fall_back_to_fx(self):
        fx_ok = (200, jbytes({"code": 200, "status": fx_status_obj(A, text="via fx")}))
        for status, body, kind in (
            (429, b"", "http_429"),
            (200, b"{}", "empty"),
            (200, urllib.error.URLError("x"), "transport"),
        ):
            with self.subTest(kind=kind):
                code, data, _ = self.run_failure(status, body, fx=fx_ok)
                self.assertEqual(code, 0)
                self.assertEqual(
                    [r["route"] for r in data["route"]], ["syndication", "fx-status"]
                )
                self.assertEqual(data["route"][0]["note"], kind)
                self.assertEqual(data["source"], "fxtwitter")
                self.assertEqual(data["posts"][0]["text"], "via fx")

    def test_all_routes_failed_reports_reason_and_exit(self):
        op_v1 = FakeOpener()
        op_v1.add(synd_url(A), 429)
        op_v1.add(f"{xr.FX_API}/2/status/{A}", 404, b"{}")
        op_v1.add(f"{xr.FX_API}/i/status/{A}", 404, b"{}")
        code, out, _ = run_main(
            ["read", A, "--mode", "post", "--json"], make_http(op_v1)
        )
        data = json.loads(out)
        self.assertEqual(code, 3)
        self.assertEqual(data["error"]["kind"], "http_404")
        code, data, _ = self.run_failure(
            200, urllib.error.URLError("x"), fx=(200, urllib.error.URLError("y"))
        )
        self.assertEqual(code, 4)
        self.assertEqual(data["error"]["kind"], "transport")

    def test_fx_429_stops_without_trying_v1(self):
        op = FakeOpener()
        op.add(synd_url(A), 429)
        op.add(f"{xr.FX_API}/2/status/{A}", 429)
        code, _, _ = run_main(["read", A, "--json"], make_http(op))
        self.assertEqual(code, 3)
        self.assertNotIn(f"{xr.FX_API}/i/status/{A}", op.calls)

    def test_fx_v1_used_when_v2_missing(self):
        op = FakeOpener()
        op.add(synd_url(A), 500 if False else 429)
        op.add(f"{xr.FX_API}/2/status/{A}", 404, b"{}")
        op.add(
            f"{xr.FX_API}/i/status/{A}",
            200,
            jbytes({"tweet": fx_status_obj(A, text="v1")}),
        )
        code, out, _ = run_main(["read", A, "--json"], make_http(op))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["posts"][0]["text"], "v1")

    def test_markdown_failure_output_names_reason(self):
        op = FakeOpener()
        op.add(synd_url(A), 404)
        code, out, _ = run_main(["read", A], make_http(op))
        self.assertEqual(code, 3)
        self.assertIn("結果: 失敗", out)
        self.assertIn("http_404", out)

    def test_bad_target(self):
        for target in (
            "hello",
            "https://evil.example/alice/status/2000000000000000001",
            "12",
        ):
            with self.subTest(target=target):
                code, _, _ = run_main(["read", target], make_http())
                self.assertEqual(code, 2)


class ReadThreadTests(unittest.TestCase):
    def setUp(self):
        self.op = FakeOpener()

    def synd(self, payload):
        self.op.add(synd_url(payload["id_str"]), 200, jbytes(payload))

    def page(self, user, post_id, *ids):
        self.op.add(
            page_url(user, post_id),
            200,
            page_with(*ids),
            headers={"Content-Type": "text/html"},
        )

    def test_thread_restoration_up_down_replies(self):
        for payload in (
            tw(A, text="one"),
            tw(B, text="two", parent=A),
            tw(C, text="three", parent=B),
            tw(R, user="bob", text="reply", parent=B),
        ):
            self.synd(payload)
        self.page("alice", B, B, C, R)
        self.op.add(page_url("alice", C), 404)
        code, out, _ = run_main(
            ["read", f"https://x.com/alice/status/{B}", "--json"], make_http(self.op)
        )
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([p["id"] for p in data["posts"]], [A, B, C])
        self.assertEqual([p["id"] for p in data["replies"]], [R])
        self.assertTrue(data["diagnostics"]["chain_ok"])
        self.assertEqual(data["root_id"], A)

    def test_start_path_by_other_authors_is_separated_from_root_thread(self):
        for payload in (
            tw(A, user="bob", text="root"),
            tw(B, user="alice", text="mine", parent=A),
        ):
            self.synd(payload)
        self.op.add(page_url("alice", B), 404)
        self.op.add(page_url("bob", A), 404)
        _, out, _ = run_main(["read", B, "--json"], make_http(self.op))
        data = json.loads(out)
        self.assertEqual([p["id"] for p in data["posts"]], [A])
        self.assertEqual([p["id"] for p in data["ancestors"]], [B])

    def test_down_walk_is_capped_at_12_hops(self):
        ids = [f"2000000000000001{n:03d}" for n in range(30)]
        for i, post_id in enumerate(ids):
            self.synd(tw(post_id, parent=ids[i - 1] if i else None))
            self.page("alice", post_id, post_id, *ids[i + 1 : i + 2])
        _, out, _ = run_main(["read", ids[0], "--json"], make_http(self.op))
        self.assertEqual(len(json.loads(out)["posts"]), 1 + xr.MAX_HOPS)

    def test_quote_chain_is_followed(self):
        q2 = {
            "id_str": Q2,
            "user": {"screen_name": "erin"},
            "text": "deep",
            "entities": {},
        }
        q = tw(Q, user="dave", text="quoted", quoted=q2, photos=["QPHOTO"])
        self.synd(
            tw(
                A,
                text="main",
                quoted={"id_str": Q, "user": {"screen_name": "dave"}, "text": "short"},
            )
        )
        self.synd(q)
        self.synd(tw(Q2, user="erin", text="deep full"))
        self.op.add(page_url("alice", A), 404)
        _, out, _ = run_main(["read", A, "--json"], make_http(self.op))
        data = json.loads(out)
        self.assertEqual(
            [(x["id"], x["quote_of"]) for x in data["quoted"]], [(Q, A), (Q2, Q)]
        )
        self.assertEqual(data["quoted"][0]["text"], "quoted")
        self.assertEqual(data["quoted"][1]["text"], "deep full")

    def test_post_mode_skips_walks_but_shows_inline_quote(self):
        self.synd(
            tw(
                B,
                parent=A,
                quoted={"id_str": Q, "user": {"screen_name": "dave"}, "text": "inline"},
            )
        )
        self.op.add(page_url("alice", B), 404)
        _, out, _ = run_main(
            ["read", B, "--mode", "post", "--json"], make_http(self.op)
        )
        data = json.loads(out)
        self.assertEqual([p["id"] for p in data["posts"]], [B])
        self.assertEqual(data["quoted"][0]["text"], "inline")
        self.assertNotIn(synd_url(A), self.op.calls)
        self.assertNotIn(synd_url(Q), self.op.calls)

    def test_note_full_text_from_page(self):
        truncated = "A" * 50 + "…"
        full = "A" * 50 + "B" * 100
        self.synd(tw(A, text=truncated, note=True))
        self.op.add(
            page_url("alice", A),
            200,
            f'<script>{{"text":"{full}"}}</script>'.encode(),
            headers={"Content-Type": "text/html"},
        )
        _, out, _ = run_main(
            ["read", A, "--mode", "post", "--json"], make_http(self.op)
        )
        post = json.loads(out)["posts"][0]
        self.assertEqual(post["text"], full)
        self.assertTrue(post["longform_completed"])

    def test_article_full_text_from_page(self):
        blocks = [
            {"type": "header-one", "text": "Heading"},
            {"type": "unstyled", "text": "Body para"},
            {"type": "atomic", "text": ""},
        ]
        html = '<script>"content_state":{"blocks":' + json.dumps(blocks) + "}</script>"
        self.synd(
            tw(
                A,
                text="short",
                article={"title": "Title", "preview_text": "Heading Body para"},
            )
        )
        self.op.add(
            page_url("alice", A),
            200,
            html.encode(),
            headers={"Content-Type": "text/html"},
        )
        _, out, _ = run_main(
            ["read", A, "--mode", "post", "--json"], make_http(self.op)
        )
        post = json.loads(out)["posts"][0]
        self.assertEqual(post["text"], "# Title\n\n## Heading\n\nBody para")
        self.assertTrue(post["is_article"])

    def test_uncompleted_longform_is_flagged(self):
        self.synd(tw(A, text="A" * 50 + "…", note=True))
        self.op.add(page_url("alice", A), 404)
        _, out, _ = run_main(["read", A, "--mode", "post"], make_http(self.op))
        self.assertIn("全文を補完できず", out)

    def test_rate_limit_mid_walk_keeps_partial_result(self):
        self.synd(tw(B, text="two", parent=A))
        self.op.add(synd_url(A), 429)
        self.op.add(page_url("alice", B), 404)
        code, out, _ = run_main(["read", B, "--json"], make_http(self.op))
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([p["id"] for p in data["posts"]], [B])
        self.assertTrue(any("429" in n for n in data["notes"]))
        self.assertEqual(self.op.calls.count(synd_url(A)), 1)

    def test_post_mode_plain_post_makes_no_page_request(self):
        self.synd(tw(A, text="plain"))
        code, out, _ = run_main(["read", A, "--mode", "post"], make_http(self.op))
        self.assertEqual(code, 0)
        self.assertNotIn("x.com", self.op.hosts())
        self.assertNotIn("取得できなかった", out)

    def test_page_redirect_off_allowlist_degrades_instead_of_crashing(self):
        self.synd(tw(A, text="plain"))
        self.op.add(
            page_url("alice", A), 302, headers={"Location": "https://evil.example/x"}
        )
        code, out, _ = run_main(["read", A, "--json"], make_http(self.op))
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertFalse(data["diagnostics"]["start_page_ok"])
        self.assertNotIn("evil.example", " ".join(self.op.calls))

    def test_page_429_keeps_partial_result_and_stops_page_requests(self):
        self.synd(tw(A, text="plain"))
        self.op.add(page_url("alice", A), 429)
        code, out, _ = run_main(["read", A, "--json"], make_http(self.op))
        self.assertEqual(code, 0)
        self.assertEqual(self.op.calls.count(page_url("alice", A)), 1)
        self.assertTrue(any("429" in n for n in json.loads(out)["notes"]))

    def test_t_co_links_are_expanded(self):
        payload = tw(A, text="see https://t.co/abc")
        payload["entities"] = {
            "urls": [
                {"url": "https://t.co/abc", "expanded_url": "https://example.com/long"}
            ]
        }
        self.synd(payload)
        self.op.add(page_url("alice", A), 404)
        _, out, _ = run_main(["read", A, "--mode", "post"], make_http(self.op))
        self.assertIn("see https://example.com/long", out)


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.op = FakeOpener()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "media")
        self.addCleanup(self.tmp.cleanup)

    def media(self, name, variant="large", body=JPEG, status=200):
        self.op.add(
            f"https://pbs.twimg.com/media/{name}.jpg?name={variant}", status, body
        )

    def read(self, *extra, post=None):
        post = post or tw(
            A,
            photos=["P1", "P2"],
            video=True,
            quoted={
                "id_str": Q,
                "user": {"screen_name": "dave"},
                "text": "q",
                "mediaDetails": [
                    {
                        "type": "photo",
                        "media_url_https": "https://pbs.twimg.com/media/QP.jpg",
                    }
                ],
            },
        )
        self.op.add(synd_url(post["id_str"]), 200, jbytes(post))
        self.op.add(
            synd_url(Q), 200, jbytes(tw(Q, user="dave", text="q", photos=["QP"]))
        )
        self.op.add(page_url("alice", post["id_str"]), 404)
        return run_main(
            ["read", post["id_str"], "--media", self.dir, "--json", *extra],
            make_http(self.op),
        )

    def test_saves_post_and_quote_photos_only(self):
        self.media("P1")
        self.media("P2")
        self.media("QP")
        code, out, _ = self.read()
        data = json.loads(out)
        self.assertEqual(code, 0)
        expected = sorted(
            os.path.join(os.path.realpath(self.dir), n)
            for n in (f"{A}_1.jpg", f"{A}_2.jpg", f"{Q}_1.jpg")
        )
        self.assertEqual(sorted(data["saved_media"]), expected)
        for path in expected:
            self.assertEqual(Path(path).read_bytes(), JPEG)
        self.assertEqual(
            sorted(os.listdir(self.dir)), sorted(os.path.basename(p) for p in expected)
        )
        self.assertFalse(any("VID" in c or "GIF" in c for c in self.op.calls))
        self.assertEqual(
            data["posts"][0]["media"][0]["path"],
            os.path.join(os.path.realpath(self.dir), f"{A}_1.jpg"),
        )

    def test_markdown_lists_saved_paths(self):
        self.media("P1")
        self.media("P2")
        self.media("QP")
        out = run_main(
            ["read", A, "--media", self.dir], make_http(self._markdown_op())
        )[1]
        self.assertIn("保存画像 (3)", out)
        self.assertIn(os.path.join(os.path.realpath(self.dir), f"{A}_1.jpg"), out)

    def _markdown_op(self):
        post = tw(
            A,
            photos=["P1", "P2"],
            quoted={"id_str": Q, "user": {"screen_name": "dave"}, "text": "q"},
        )
        self.op.add(synd_url(A), 200, jbytes(post))
        self.op.add(
            synd_url(Q), 200, jbytes(tw(Q, user="dave", text="q", photos=["QP"]))
        )
        self.op.add(page_url("alice", A), 404)
        return self.op

    def test_variant_selection(self):
        for variant in ("orig", "small"):
            op = FakeOpener()
            op.add(synd_url(A), 200, jbytes(tw(A, photos=["P1"])))
            op.add(page_url("alice", A), 404)
            op.add(f"https://pbs.twimg.com/media/P1.jpg?name={variant}", 200, JPEG)
            code, out, _ = run_main(
                [
                    "read",
                    A,
                    "--mode",
                    "post",
                    "--media",
                    self.dir,
                    "--media-variant",
                    variant,
                    "--json",
                ],
                make_http(op),
            )
            with self.subTest(variant=variant):
                self.assertEqual(code, 0)
                self.assertEqual(len(json.loads(out)["saved_media"]), 1)

    def test_non_image_and_http_errors_are_skipped_with_note(self):
        self.media("P1", body=b"<html>blocked</html>")
        self.media("P2", status=404)
        self.media("QP")
        code, out, _ = self.read()
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(len(data["saved_media"]), 1)
        self.assertTrue(any("2 枚" in n for n in data["notes"]))

    def test_media_429_stops_further_downloads(self):
        self.media("P1", status=429)
        code, out, _ = self.read()
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["saved_media"], [])
        self.assertFalse(any("P2" in c or "QP" in c for c in self.op.calls))
        self.assertTrue(any("429" in n for n in data["notes"]))

    def test_fx_fallback_saves_photos_and_quote_photos(self):
        quote = fx_status_obj(Q, user="dave", text="q", photos=["FQ"])
        self.op.add(synd_url(A), 429)
        self.op.add(
            f"{xr.FX_API}/2/status/{A}",
            200,
            jbytes({"status": fx_status_obj(A, photos=["F1"], quote=quote)}),
        )
        self.op.add("https://pbs.twimg.com/media/F1.jpg?name=large", 200, JPEG)
        self.op.add("https://pbs.twimg.com/media/FQ.jpg?name=large", 200, JPEG)
        code, out, _ = run_main(
            ["read", A, "--media", self.dir, "--json"], make_http(self.op)
        )
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["source"], "fxtwitter")
        self.assertEqual(len(data["saved_media"]), 2)

    def test_png_and_webp_extensions_follow_content(self):
        op = FakeOpener()
        op.add(synd_url(A), 200, jbytes(tw(A, photos=["P1", "P2"])))
        op.add(page_url("alice", A), 404)
        op.add(
            "https://pbs.twimg.com/media/P1.jpg?name=large",
            200,
            b"\x89PNG\r\n\x1a\n" + b"0" * 8,
        )
        op.add(
            "https://pbs.twimg.com/media/P2.jpg?name=large",
            200,
            b"RIFF\x00\x00\x00\x00WEBPVP8 ",
        )
        _, out, _ = run_main(
            ["read", A, "--mode", "post", "--media", self.dir, "--json"], make_http(op)
        )
        self.assertEqual(
            sorted(os.path.basename(p) for p in json.loads(out)["saved_media"]),
            [f"{A}_1.png", f"{A}_2.webp"],
        )

    def test_path_containment_and_symlink_refusal(self):
        os.makedirs(self.dir)
        root = os.path.realpath(self.dir)
        with self.assertRaises(xr.Blocked):
            xr.write_image(root, "../escape.jpg", JPEG)
        with self.assertRaises(xr.Blocked):
            xr.write_image(root, "sub/../../x.jpg", JPEG)
        victim = os.path.join(self.tmp.name, "victim")
        Path(victim).write_text("keep")
        os.symlink(victim, os.path.join(root, f"{A}_1.jpg"))
        self.media("P1")
        self.op.add(synd_url(A), 200, jbytes(tw(A, photos=["P1"])))
        self.op.add(page_url("alice", A), 404)
        code, out, _ = run_main(
            ["read", A, "--mode", "post", "--media", self.dir, "--json"],
            make_http(self.op),
        )
        self.assertEqual(code, 0)
        self.assertEqual(Path(victim).read_text(), "keep")
        self.assertEqual(json.loads(out)["saved_media"], [])

    def test_untrusted_media_urls_are_dropped(self):
        for url in (
            "https://evil.example/media/a.jpg",
            "http://pbs.twimg.com/media/a.jpg",
            "https://pbs.twimg.com/../etc/passwd",
            "https://pbs.twimg.com/media/../a.jpg",
            "https://pbs.twimg.com/profile_images/a.jpg",
        ):
            with self.subTest(url=url):
                self.assertIsNone(xr.photo_descriptor(url, 1, 1, None))
        self.assertEqual(
            xr.photo_descriptor(
                "https://pbs.twimg.com/media/a.jpg?name=orig", 1, 2, None
            )["url"],
            "https://pbs.twimg.com/media/a.jpg",
        )

    def test_no_media_flag_downloads_nothing(self):
        self.op.add(synd_url(A), 200, jbytes(tw(A, photos=["P1"])))
        self.op.add(page_url("alice", A), 404)
        code, out, _ = run_main(
            ["read", A, "--mode", "post", "--json"], make_http(self.op)
        )
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["saved_media"], [])
        self.assertEqual(
            data["posts"][0]["media"][0]["url"], "https://pbs.twimg.com/media/P1.jpg"
        )
        self.assertNotIn("pbs.twimg.com", self.op.hosts())


class CliTests(unittest.TestCase):
    def test_help_states_exclusions(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            xr.main(["--help"], http=make_http())
        self.assertEqual(cm.exception.code, 0)
        text = out.getvalue()
        for phrase in ("ログイン", "書き込み", "一括収集", "ポーリング"):
            self.assertIn(phrase, text)

    def test_subcommand_help_also_carries_exclusions(self):
        for sub in ("search", "account", "read"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                xr.main([sub, "--help"], http=make_http())
            with self.subTest(sub=sub):
                self.assertIn("ポーリング", out.getvalue())

    def test_bad_args_exit_2(self):
        for argv in (
            ["search"],
            ["search", "q", "--limit", "0"],
            ["bogus"],
            ["read", "1", "--media-variant", "huge"],
        ):
            with self.subTest(argv=argv):
                code, _, _ = run_main(argv, make_http())
                self.assertEqual(code, 2)

    def test_empty_query_exit_2(self):
        code, _, _ = run_main(["search", "   "], make_http())
        self.assertEqual(code, 2)

    def test_limit_is_capped(self):
        op = FakeOpener()
        op.add(yahoo_url("q", 40), 200, yahoo_body())
        op.add(
            f"{xr.YAHOO_URL}?{xr.urllib.parse.urlencode({'p': 'q', 'results': '40', 'start': '41'})}",
            200,
            yahoo_body(),
        )
        op.add(fx_search_url("q"), 200, jbytes({"results": []}))
        code, _, _ = run_main(["search", "q", "--limit", "999"], make_http(op))
        self.assertEqual(code, 0)


class InstallTests(unittest.TestCase):
    def test_install_dry_run_links_x_read(self):
        with tempfile.TemporaryDirectory() as home:
            env = {
                "HOME": home,
                "PATH": os.environ["PATH"],
                "XDG_CONFIG_HOME": os.path.join(home, ".config"),
            }
            result = subprocess.run(
                [str(ROOT / "install"), "--dry-run"],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
        self.assertIn(f"{home}/.local/bin/x-read -> {ROOT}/bin/x-read", result.stdout)
        self.assertTrue(os.access(ROOT / "bin" / "x-read", os.X_OK))

    def test_script_runs_standalone_with_isolated_python(self):
        result = subprocess.run(
            [sys.executable, "-I", str(ROOT / "bin" / "x-read"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("search", result.stdout)


if __name__ == "__main__":
    unittest.main()
