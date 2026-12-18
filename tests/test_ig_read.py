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
_loader = importlib.machinery.SourceFileLoader("ig_read", str(ROOT / "bin" / "ig-read"))
_spec = importlib.util.spec_from_loader("ig_read", _loader)
assert _spec is not None
ig = importlib.util.module_from_spec(_spec)
_loader.exec_module(ig)

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBP" + b"0" * 64
PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]


def public_resolver(host, port, type=0):
    return PUBLIC


class FakeOpener:
    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []

    def add(self, url, status=200, body=b"", headers=None):
        self.routes.setdefault(url, []).append((status, headers or {}, body))

    def open(self, request, timeout=None):
        url = request.full_url
        self.calls.append(url)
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


def make_http(opener=None, resolver=public_resolver):
    return ig.Http(opener=opener or FakeOpener(), resolver=resolver)


def run_main(argv, http):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = ig.main(argv, http=http)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def carousel_embed_html(author="alice_ig", caption='Line 1\n"quoted" テスト'):
    payload = {
        "owner": {"username": author},
        "edge_media_to_caption": {"edges": [{"node": {"text": caption}}]},
        "edge_sidecar_to_children": {
            "edges": [
                {
                    "node": {
                        "id": "1001",
                        "shortcode": "CHILD0001",
                        "is_video": False,
                        "display_url": "https://scontent-nrt1-1.cdninstagram.com/v/t51/1.jpg?a=1&b=2",
                    }
                },
                {
                    "node": {
                        "id": "1002",
                        "shortcode": "CHILD0002",
                        "is_video": True,
                        "display_url": "https://instagram.fxyz1-1.fna.fbcdn.net/v/t51/2.png?a=1&b=2",
                    }
                },
            ]
        },
    }
    inner_json = json.dumps(payload, separators=(",", ":")).replace("&", "\\u0026")
    js_str = json.dumps(inner_json)[1:-1]
    return (
        f'<html><body><span class="UsernameText">{author}</span>'
        f'<script>window.__additionalDataLoaded("{js_str}");</script></body></html>'
    ).encode()


def single_embed_html(
    author="bob.ig",
    img_url="https://scontent.cdninstagram.com/v/t51/single.webp?oh=1&amp;oe=2",
    caption_html="Hello<br/>World",
):
    return (
        f'<html><body>'
        f'<span class="UsernameText">{author}</span>'
        f'<img src="{img_url}" class="EmbeddedMediaImage" alt="photo"/>'
        f'<div class="Caption"><a class="CaptionUsername" href="/{author}/">{author}</a>'
        f'{caption_html}<div class="CaptionComments">ignored</div></div>'
        f'<div class="Footer"></div></body></html>'
    ).encode()


class SafetyTests(unittest.TestCase):
    def test_page_allowlist_and_scheme(self):
        for url in (
            "http://www.instagram.com/p/DfcKFJUEt6n/",
            "https://evil.example/p/DfcKFJUEt6n/",
            "https://www.instagram.com.evil.example/p/DfcKFJUEt6n/",
            "https://scontent.cdninstagram.com/v/1.jpg",
            "https://u:p@www.instagram.com/p/DfcKFJUEt6n/",
            "https://www.instagram.com:8443/p/DfcKFJUEt6n/",
            "https://127.0.0.1/p/DfcKFJUEt6n/",
            "https://[::1]/p/DfcKFJUEt6n/",
            "ftp://www.instagram.com/p/DfcKFJUEt6n/",
            "https://www.instagram.com/p/DfcKFJUEt6n/\nHost: evil",
        ):
            with self.subTest(url=url), self.assertRaises(ig.Blocked):
                ig.validate_url(url, kind="page", resolver=public_resolver)

        self.assertEqual(
            ig.validate_url(
                "https://WWW.Instagram.com/p/DfcKFJUEt6n/",
                kind="page",
                resolver=public_resolver,
            ),
            "www.instagram.com",
        )
        self.assertEqual(
            ig.validate_url(
                "https://instagram.com/p/DfcKFJUEt6n/",
                kind="page",
                resolver=public_resolver,
            ),
            "instagram.com",
        )

    def test_media_allowlist(self):
        for ok_url, expected in (
            ("https://scontent.cdninstagram.com/v/1.jpg", "scontent.cdninstagram.com"),
            (
                "https://scontent-nrt1-1.cdninstagram.com/v/1.jpg",
                "scontent-nrt1-1.cdninstagram.com",
            ),
            (
                "https://instagram.fxyz1-1.fna.fbcdn.net/v/1.jpg",
                "instagram.fxyz1-1.fna.fbcdn.net",
            ),
        ):
            with self.subTest(url=ok_url):
                self.assertEqual(
                    ig.validate_url(ok_url, kind="media", resolver=public_resolver),
                    expected,
                )

        for bad_url in (
            "https://cdninstagram.com/v/1.jpg",
            "https://fbcdn.net/v/1.jpg",
            "https://www.instagram.com/v/1.jpg",
            "https://scontent.cdninstagram.com.evil.example/v/1.jpg",
            "https://evil-fbcdn.net/v/1.jpg",
            "http://scontent.cdninstagram.com/v/1.jpg",
        ):
            with self.subTest(url=bad_url), self.assertRaises(ig.Blocked):
                ig.validate_url(bad_url, kind="media", resolver=public_resolver)

    def test_private_resolution_is_blocked(self):
        with self.assertRaises(ig.Blocked):
            ig.validate_url(
                "https://www.instagram.com/p/DfcKFJUEt6n/",
                kind="page",
                resolver=lambda h, p, type=0: PRIVATE,
            )
        for ip in (
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",
            "::1",
            "fe80::1",
            "fc00::1",
            "::ffff:127.0.0.1",
            "::ffff:169.254.169.254",
            "fe80::1%eth0",
        ):
            with self.subTest(ip=ip):
                self.assertFalse(ig.is_public_ip(ip))
        self.assertTrue(ig.is_public_ip("93.184.216.34"))

    def test_redirect_revalidates_host_and_ip(self):
        opener = FakeOpener()
        opener.add(
            "https://www.instagram.com/p/DfcKFJUEt6n/embed/captioned/",
            status=302,
            headers={"Location": "https://evil.example/phish"},
        )
        http = make_http(opener)
        with self.assertRaises(ig.Blocked):
            http.get("https://www.instagram.com/p/DfcKFJUEt6n/embed/captioned/")

        opener2 = FakeOpener()
        opener2.add(
            "https://www.instagram.com/p/DfcKFJUEt6n/embed/captioned/",
            status=302,
            headers={"Location": "https://instagram.com/p/DfcKFJUEt6n/embed/captioned/"},
        )
        opener2.add(
            "https://instagram.com/p/DfcKFJUEt6n/embed/captioned/",
            status=200,
            body=b"ok",
        )
        calls = []

        def hop_resolver(host, port, type=0):
            calls.append(host)
            return PRIVATE if host == "instagram.com" else PUBLIC

        http2 = make_http(opener2, resolver=hop_resolver)
        with self.assertRaises(ig.Blocked):
            http2.get("https://www.instagram.com/p/DfcKFJUEt6n/embed/captioned/")
        self.assertEqual(calls, ["www.instagram.com", "instagram.com"])

    def test_size_limit_enforced(self):
        opener = FakeOpener()
        url = "https://www.instagram.com/p/DfcKFJUEt6n/embed/captioned/"
        opener.add(url, status=200, body=b"x" * 200)
        http = make_http(opener)
        with self.assertRaises(ig.TooLarge):
            http.get(url, max_bytes=100)


class TargetParsingTests(unittest.TestCase):
    def test_valid_targets(self):
        cases = {
            "https://www.instagram.com/p/DfcKFJUEt6n/": "DfcKFJUEt6n",
            "https://instagram.com/p/DfcKFJUEt6n/?igsh=abc123": "DfcKFJUEt6n",
            "https://www.instagram.com/reel/C6SMF43vN85/": "C6SMF43vN85",
            "https://www.instagram.com/reels/C6SMF43vN85/?hl=en": "C6SMF43vN85",
            "https://www.instagram.com/alice_ig/p/CI8MPDlHCpQ/": "CI8MPDlHCpQ",
            "https://m.instagram.com/p/CI8MPDlHCpQ/": "CI8MPDlHCpQ",
            "DfcKFJUEt6n": "DfcKFJUEt6n",
            "CqIWx_JLduv": "CqIWx_JLduv",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(ig.parse_target(raw), expected)

    def test_invalid_targets(self):
        for raw in (
            "",
            "   ",
            "abc",
            "../etc/passwd",
            "DfcKFJUEt6n/extra",
            "https://evil.example/p/DfcKFJUEt6n/",
            "https://www.instagram.com/alice_ig/",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(ig.parse_target(raw))


class ReadFlowTests(unittest.TestCase):
    def test_carousel_default_and_all_children_with_media(self):
        sc = "DfcKFJUEt6n"
        embed_url = f"https://www.instagram.com/p/{sc}/embed/captioned/"
        img1 = "https://scontent-nrt1-1.cdninstagram.com/v/t51/1.jpg?a=1&b=2"
        img2 = "https://instagram.fxyz1-1.fna.fbcdn.net/v/t51/2.png?a=1&b=2"

        opener = FakeOpener()
        opener.add(embed_url, status=200, body=carousel_embed_html())
        opener.add(img1, status=200, body=JPEG, headers={"Content-Type": "image/jpeg"})
        opener.add(img2, status=200, body=PNG, headers={"Content-Type": "image/png"})

        with tempfile.TemporaryDirectory() as td:
            code, out, err = run_main(
                ["read", f"https://www.instagram.com/p/{sc}/", "--media", td, "--json"],
                make_http(opener),
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertTrue(data["ok"])
            self.assertFalse(data["provisional"])
            self.assertEqual(data["author"], "alice_ig")
            self.assertEqual(data["caption"], 'Line 1\n"quoted" テスト')
            self.assertEqual(data["media_total"], 2)
            self.assertEqual(len(data["media"]), 1)
            self.assertEqual(len(data["saved_media"]), 1)
            self.assertTrue(Path(data["saved_media"][0]).name.endswith("_1.jpg"))
            self.assertEqual(Path(data["saved_media"][0]).read_bytes(), JPEG)

        opener_all = FakeOpener()
        opener_all.add(embed_url, status=200, body=carousel_embed_html())
        opener_all.add(img1, status=200, body=JPEG, headers={"Content-Type": "image/jpeg"})
        opener_all.add(img2, status=200, body=PNG, headers={"Content-Type": "image/png"})

        with tempfile.TemporaryDirectory() as td:
            code, out, err = run_main(
                ["read", sc, "--media", td, "--all-children"],
                make_http(opener_all),
            )
            self.assertEqual(code, 0, err)
            self.assertIn(f"# ig-read read {sc}", out)
            self.assertIn("- 投稿者: @alice_ig", out)
            self.assertIn("carousel（全 2 枚・表示 2 枚）", out)
            self.assertIn("video_poster", out)
            self.assertTrue((Path(td) / f"{sc}_1.jpg").is_file())
            self.assertTrue((Path(td) / f"{sc}_2.png").is_file())

    def test_single_embed_image_and_html_caption(self):
        sc = "CI8MPDlHCpQ"
        embed_url = f"https://www.instagram.com/p/{sc}/embed/captioned/"
        img_url = "https://scontent.cdninstagram.com/v/t51/single.webp?oh=1&oe=2"

        opener = FakeOpener()
        opener.add(embed_url, status=200, body=single_embed_html())
        opener.add(img_url, status=200, body=WEBP, headers={"Content-Type": "image/webp"})

        with tempfile.TemporaryDirectory() as td:
            code, out, err = run_main(
                ["read", sc, "--media", td, "--json"], make_http(opener)
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["author"], "bob.ig")
            self.assertEqual(data["caption"], "Hello\nWorld")
            self.assertEqual(len(data["saved_media"]), 1)
            self.assertTrue(data["saved_media"][0].endswith(f"{sc}_1.webp"))

    def test_og_image_fallback_marks_provisional(self):
        sc = "OgFallback1"
        embed_url = f"https://www.instagram.com/p/{sc}/embed/captioned/"
        post_url = f"https://www.instagram.com/p/{sc}/"
        og_img = "https://scontent.cdninstagram.com/v/t51/og_crop.jpg?a=1&b=2"

        opener = FakeOpener()
        opener.add(embed_url, status=200, body=b"<html><body>login shell</body></html>")
        opener.add(
            post_url,
            status=200,
            body=(
                f'<html><head>'
                f'<meta content="{og_img.replace("&", "&amp;")}" property="og:image"/>'
                f'<meta property="og:description" content="Fallback caption"/>'
                f'</head></html>'
            ).encode(),
        )
        opener.add(og_img, status=200, body=JPEG, headers={"Content-Type": "image/jpeg"})

        with tempfile.TemporaryDirectory() as td:
            code, out, err = run_main(
                ["read", sc, "--media", td, "--json"], make_http(opener)
            )
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertTrue(data["ok"])
            self.assertTrue(data["provisional"])
            self.assertTrue(data["media"][0]["og_fallback"])
            self.assertEqual(data["caption"], "Fallback caption")
            self.assertTrue(any("og-fallback" in n for n in data["notes"]))
            self.assertEqual(len(data["saved_media"]), 1)

    def test_rate_limit_429_and_403_stop_immediately(self):
        sc = "RateLimit01"
        embed_url = f"https://www.instagram.com/p/{sc}/embed/captioned/"
        for status in (429, 403):
            with self.subTest(phase="embed", status=status):
                opener = FakeOpener()
                opener.add(embed_url, status=status, body=b"blocked")
                code, out, _ = run_main(["read", sc, "--json"], make_http(opener))
                self.assertEqual(code, 5)
                self.assertEqual(len(opener.calls), 1)
                data = json.loads(out)
                self.assertFalse(data["ok"])
                self.assertEqual(data["failure"]["kind"], "rate_limited")
                self.assertEqual(data["failure"]["status"], status)

        for status in (429, 403):
            with self.subTest(phase="media", status=status):
                opener = FakeOpener()
                opener.add(embed_url, status=200, body=carousel_embed_html())
                opener.add(
                    "https://scontent-nrt1-1.cdninstagram.com/v/t51/1.jpg?a=1&b=2",
                    status=status,
                    body=b"nope",
                )
                with tempfile.TemporaryDirectory() as td:
                    code, out, _ = run_main(
                        ["read", sc, "--media", td, "--all-children", "--json"],
                        make_http(opener),
                    )
                    self.assertEqual(code, 5)
                    # Stopped after first image 429/403; never requested the 2nd image.
                    self.assertEqual(len(opener.calls), 2)
                    data = json.loads(out)
                    self.assertEqual(data["failure"]["kind"], "rate_limited")

    def test_rejects_non_image_media_response(self):
        sc = "BadMedia001"
        embed_url = f"https://www.instagram.com/p/{sc}/embed/captioned/"
        img_url = "https://scontent.cdninstagram.com/v/t51/single.webp?oh=1&oe=2"
        opener = FakeOpener()
        opener.add(embed_url, status=200, body=single_embed_html())
        opener.add(
            img_url,
            status=200,
            body=b"<html>not an image</html>",
            headers={"Content-Type": "text/html"},
        )
        with tempfile.TemporaryDirectory() as td:
            code, out, _ = run_main(
                ["read", sc, "--media", td, "--json"], make_http(opener)
            )
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["saved_media"], [])
            self.assertTrue(any("保存できなかった" in n for n in data["notes"]))

    def test_unreadable_post_returns_exit_3(self):
        sc = "Unreadable1"
        opener = FakeOpener()
        opener.add(
            f"https://www.instagram.com/p/{sc}/embed/captioned/",
            status=200,
            body=b"<html>empty</html>",
        )
        opener.add(
            f"https://www.instagram.com/p/{sc}/",
            status=200,
            body=b"<html>no og tags</html>",
        )
        code, out, _ = run_main(["read", sc, "--json"], make_http(opener))
        self.assertEqual(code, 3)
        data = json.loads(out)
        self.assertEqual(data["failure"]["kind"], "unreadable")

    def test_invalid_target_returns_exit_2(self):
        code, _, err = run_main(["read", "not/a/valid/target"], make_http())
        self.assertEqual(code, 2)
        self.assertIn("error:", err)


class PackagingTests(unittest.TestCase):
    def test_help_and_install_dry_run(self):
        self.assertTrue(os.access(ROOT / "bin" / "ig-read", os.X_OK))
        help_res = subprocess.run(
            [sys.executable, "-I", str(ROOT / "bin" / "ig-read"), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("ig-read", help_res.stdout)
        self.assertIn("429", help_res.stdout)
        self.assertIn("ログイン", help_res.stdout)

        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "HOME": home}
            res = subprocess.run(
                [str(ROOT / "install"), "--dry-run"],
                capture_output=True,
                text=True,
                env=env,
                check=True,
            )
            self.assertIn(f"{home}/.local/bin/ig-read -> {ROOT}/bin/ig-read", res.stdout)


if __name__ == "__main__":
    unittest.main()
