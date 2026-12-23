import http.server
import json
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.app import create_app
from robin.jobs import job_link
from robin.jobs.job_link import (
    LinkError, fetch_page, is_public, read_body, read_job, read_job_link, secure, split_title, to_text,
    within_time_limit)

LEVER_PAGE = """<html><head><title>Acme - Backend Engineer</title>
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "JobPosting",
 "title": "Backend Engineer", "hiringOrganization": {"@type": "Organization", "name": "Acme"},
 "description": "<p>Build <b>APIs</b> in Python.</p><ul><li>5 years</li><li>SQL</li></ul>"}</script>
</head><body><p>Apply now</p></body></html>"""

GREENHOUSE_PAGE = """<html><head><title>Job Application for Data Engineer at Initech</title>
<meta property="og:title" content="Data Engineer"></head>
<body><nav>Menu</nav><main><h1>Data Engineer</h1><p>We move data.</p><form><label>Name</label></form></main>
<script>var x = 1;</script></body></html>"""


def public_address(*_args, **_kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))]


def private_address(*_args, **_kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 443))]


def local_site(test, handler, tls=None):
    """A real web server on this computer for one test."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return f"{'https' if tls else 'http'}://127.0.0.1:{server.server_port}/"


class QuietHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def slow_site(test, zipped=False):
    """A real local web server that sends one byte every half second, plain or gzip with a long comment."""
    class Slow(QuietHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            if zipped:
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            if zipped:
                self.wfile.write(bytes([0x1f, 0x8b, 8, 16, 0, 0, 0, 0, 0, 255]))  # gzip start with a comment
            for _ in range(100):
                try:
                    self.wfile.write(b"a")
                    self.wfile.flush()
                except OSError:
                    return  # the test stopped reading
                time.sleep(0.5)

    return local_site(test, Slow)


class FakeResponse:
    def __init__(self, status=200, body=b"<html></html>", headers=None):
        self.status_code = status
        self.headers = {"Content-Type": "text/html; charset=utf-8", **(headers or {})}
        self.is_redirect = status in (301, 302, 303, 307, 308)
        parts = [body, b""]
        self.raw = SimpleNamespace(read1=lambda _size, decode_content: parts.pop(0))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False




class ReadPageTests(unittest.TestCase):
    def test_job_posting_block_gives_company_role_and_details(self):
        job = read_job(LEVER_PAGE.encode())
        self.assertEqual((job["company"], job["role"]), ("Acme", "Backend Engineer"))
        self.assertEqual(job["details"], "Build APIs in Python.\n- 5 years\n- SQL")

    def test_job_posting_inside_a_graph_list_and_with_many_types(self):
        data = {"@graph": [{"@type": "WebPage"}, {"@type": ["JobPosting", "Thing"], "title": "QA Lead",
                                                    "hiringOrganization": "Globex", "description": "Test things."}]}
        page = f'<script type="application/ld+json">{json.dumps([data])}</script>'
        self.assertEqual(read_job(page.encode()), {"company": "Globex", "role": "QA Lead", "details": "Test things."})

    def test_broken_block_is_skipped_and_the_page_is_read(self):
        page = '<title>Nurse at Mercy</title><script type="application/ld+json">{bad</script><main><p>Care.</p></main>'
        self.assertEqual(read_job(page.encode()), {"company": "Mercy", "role": "Nurse", "details": "Care."})

    def test_page_without_block_uses_the_title_and_visible_text(self):
        job = read_job(GREENHOUSE_PAGE.encode())
        self.assertEqual((job["company"], job["role"]), ("Initech", "Data Engineer"))
        self.assertEqual(job["details"], "Data Engineer\nWe move data.")

    def test_linkedin_page_gives_its_own_parts_without_the_sign_in_text(self):
        page = """<title>SRE at Hooli — Tel Aviv | LinkedIn</title><body><p>Join or sign in to find your next job</p>
        <h1 class="top-card-layout__title">SRE</h1><a class="topcard__org-name-link">  Hooli </a>
        <div class="show-more-less-html__markup"><p>Keep it up.</p><ul><li>Linux</li></ul></div></body>"""
        self.assertEqual(read_job(page.encode()), {"company": "Hooli", "role": "SRE", "details": "Keep it up.\n- Linux"})

    def test_odd_job_posting_values(self):
        data = {"@type": "JobPosting", "title": None, "hiringOrganization": [{"@type": "Organization", "name": "Acme"}],
                "description": None}
        page = f'<script type="application/ld+json">{json.dumps(data)}</script>'
        self.assertEqual(read_job(page.encode()), {"company": "Acme", "role": "", "details": ""})

    def test_deeply_nested_block_is_skipped(self):
        page = '<title>Nurse at Mercy</title><script type="application/ld+json">' + "[" * 100000 + "</script>"
        self.assertEqual(read_job(page.encode())["company"], "Mercy")

    def test_title_shapes(self):
        self.assertEqual(split_title("Backend Engineer - Tel Aviv", "Indeed"), ("", "Backend Engineer - Tel Aviv"))
        self.assertEqual(split_title("Backend Engineer at Acme | JobBoard", "JobBoard"), ("Acme", "Backend Engineer"))
        self.assertEqual(split_title("SRE at Hooli - Tel Aviv | LinkedIn", "LinkedIn"), ("Hooli", "SRE"))
        self.assertEqual(split_title("Platform Engineer - Acme", "Acme"), ("Acme", "Platform Engineer"))
        # Known limit, see test_known_limit_at_inside_a_role_name_on_a_company_page.
        self.assertEqual(split_title("Senior Engineer, Data at Scale - Acme", "Acme"), ("Scale", "Senior Engineer, Data"))
        self.assertEqual(split_title("SRE at Hooli — Tel Aviv, Israel | LinkedIn", ""), ("Hooli", "SRE"))
        self.assertEqual(split_title("Job Application for SRE at Hooli", ""), ("Hooli", "SRE"))
        self.assertEqual(split_title("Hooli - Platform Engineer", "Hooli"), ("Hooli", "Platform Engineer"))
        self.assertEqual(split_title("Platform Engineer | Hooli", "Hooli"), ("Hooli", "Platform Engineer"))
        self.assertEqual(split_title("Platform Engineer", ""), ("", "Platform Engineer"))

    @unittest.expectedFailure
    def test_known_limit_at_inside_a_role_name_on_a_company_page(self):
        # "Role at Company | Board" is more common, so "at" wins. The user sees the wrong company and edits it.
        self.assertEqual(split_title("Senior Engineer, Data at Scale - Acme", "Acme"), ("Acme", "Senior Engineer, Data at Scale"))

    def test_escaped_html_and_long_text(self):
        self.assertEqual(to_text("&lt;p&gt;One&lt;/p&gt;&lt;p&gt;Two&lt;/p&gt;"), "One\nTwo")
        text = to_text("".join(f"<p>{'word ' * 20}{n}</p>" for n in range(200)))
        self.assertLessEqual(len(text), job_link.MAX_DETAILS)
        self.assertTrue(text.endswith(tuple("0123456789")))

    def test_details_fit_the_form_when_the_browser_sends_line_breaks_as_two_characters(self):
        text = to_text("".join(f"<p>{'w' * 50} {n}</p>" for n in range(400)))
        self.assertLessEqual(len(text.replace("\n", "\r\n")), job_link.MAX_DETAILS)
        self.assertGreater(len(text), job_link.MAX_DETAILS - 400)
        self.assertEqual(to_text("<p>" + "x" * 9000 + "</p>"), "x" * job_link.MAX_DETAILS)

    def test_long_names_are_cut(self):
        page = '<script type="application/ld+json">{"@type":"JobPosting","title":"' + "x" * 300 + '"}</script>'
        self.assertEqual(len(read_job(page.encode())["role"]), 100)

    def test_page_with_no_job_is_refused(self):
        with patch("robin.jobs.job_link.fetch_page", return_value=b"<html><body></body></html>"):
            with self.assertRaisesRegex(LinkError, "No job post"):
                read_job_link("https://example.com/job")


class SafeFetchTests(unittest.TestCase):
    def test_only_public_addresses(self):
        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "::ffff:127.0.0.1",
                        "fe80::1%eth0", "100.64.0.1", "0.0.0.0"):
            self.assertFalse(is_public(address), address)
        for address in ("64:ff9b::c0a8:101", "64:ff9b::7f00:1", "::7f00:1", "fec0::1", "224.0.0.1", "ff02::1"):
            self.assertFalse(is_public(address), address)
        self.assertTrue(is_public("64:ff9b::5db8:d70e"))
        self.assertTrue(is_public("93.184.215.14"))
        self.assertTrue(is_public("2606:2800:220:1:248:1893:25c8:1946"))

    def test_a_slow_zipped_site_stops_at_the_total_time_limit(self):
        url = slow_site(self, zipped=True)
        started = time.monotonic()
        with patch("robin.jobs.job_link.MAX_SECONDS", -4):  # total wait: MAX_SECONDS + 5 = 1 s
            with self.assertRaisesRegex(LinkError, "too slow"):
                within_time_limit(lambda link: read_body(job_link.requests.get(link, stream=True, timeout=5)), url)
        self.assertLess(time.monotonic() - started, 3)

    def test_errors_inside_the_time_limit_reach_the_caller(self):
        def broken(_link):
            raise LinkError("This site was not found.")
        with self.assertRaisesRegex(LinkError, "not found"):
            within_time_limit(broken, "https://jobs.example.com/1")
        self.assertEqual(within_time_limit(lambda link: link.upper(), "abc"), "ABC")

    @unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
    def test_a_site_without_a_valid_certificate_is_not_read(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        key, cert = Path(folder.name) / "key.pem", Path(folder.name) / "cert.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
                        "-keyout", key, "-out", cert], check=True, capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        seen = []

        class Device(QuietHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(200)
                self.end_headers()

        url = local_site(self, Device, tls)
        with patch("robin.jobs.job_link.check_public"):  # let the test reach this computer
            with self.assertRaisesRegex(LinkError, "no valid safe"):
                fetch_page(url + "admin")
        self.assertEqual(seen, [])

    def test_https_page_that_sends_back_to_http_is_not_read(self):
        moved = FakeResponse(301, headers={"Location": "http://jobs.example.com/1"})
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", return_value=moved):
            with self.assertRaisesRegex(LinkError, "no valid safe"):
                fetch_page("https://jobs.example.com/1")

    def test_a_redirect_to_a_broken_link_is_explained(self):
        for location in ("http://[::1", "http://jobs.example.com:99999/x", "http://jobs.example.com:abc/x"):
            moved = FakeResponse(302, headers={"Location": location})
            with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                    patch("robin.jobs.job_link.requests.Session.get", return_value=moved):
                with self.assertRaisesRegex(LinkError, "broken link", msg=location):
                    fetch_page("https://jobs.example.com/1")

    def test_upper_case_http_redirect_back_is_caught(self):
        moved = FakeResponse(301, headers={"Location": "HTTP://Jobs.Example.com/1"})
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", return_value=moved) as get:
            with self.assertRaisesRegex(LinkError, "no valid safe"):
                fetch_page("https://jobs.example.com/1")
        self.assertEqual(get.call_count, 1)

    def test_a_redirect_that_only_changes_the_path_case_is_followed(self):
        answers = [FakeResponse(301, headers={"Location": "http://jobs.example.com/job"}), FakeResponse(body=b"<p>Job</p>")]
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", side_effect=answers) as get:
            self.assertEqual(fetch_page("https://jobs.example.com/Job"), b"<p>Job</p>")
        self.assertEqual(get.call_args.args[0], "https://jobs.example.com/job")

    def test_read_job_link_stops_waiting_for_a_stuck_site(self):
        with patch("robin.jobs.job_link.fetch_page", side_effect=lambda _link: time.sleep(3)), patch("robin.jobs.job_link.MAX_SECONDS", -4):
            started = time.monotonic()
            with self.assertRaisesRegex(LinkError, "too slow"):
                read_job_link("https://jobs.example.com/1")
        self.assertLess(time.monotonic() - started, 2)

    def test_http_links_are_read_over_https(self):
        self.assertEqual(secure("http://jobs.example.com/1?a=b"), "https://jobs.example.com/1?a=b")
        self.assertEqual(secure("http://jobs.example.com:80/1"), "https://jobs.example.com/1")
        self.assertEqual(secure("http://jobs.example.com:080/1"), "https://jobs.example.com/1")
        self.assertEqual(secure("https://jobs.example.com/1"), "https://jobs.example.com/1")

    def test_bad_links_are_refused_before_any_request(self):
        with patch("robin.jobs.job_link.requests.Session.get") as get:
            for link in ("ftp://example.com/job", "example.com/job", "https://user:pw@example.com/",
                         "http://example.com:8765/", "javascript:alert(1)", "https://example.com:99999/",
                         "https://example.com:abc/", "https://[::1/"):
                with self.assertRaises(LinkError, msg=link):
                    fetch_page(link)
            get.assert_not_called()

    def test_local_names_are_refused_before_any_request(self):
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=private_address), patch("robin.jobs.job_link.requests.Session.get") as get:
            with self.assertRaisesRegex(LinkError, "public job sites"):
                fetch_page("https://router.home/")
            get.assert_not_called()

    def test_redirect_to_a_local_address_is_refused(self):
        def lookup(host, *_args, **_kwargs):
            return private_address() if host == "localhost" else public_address()
        moved = FakeResponse(302, headers={"Location": "http://localhost/admin"})
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=lookup), \
                patch("robin.jobs.job_link.requests.Session.get", return_value=moved) as get:
            with self.assertRaisesRegex(LinkError, "public job sites"):
                fetch_page("https://jobs.example.com/1")
        self.assertEqual(get.call_count, 1)

    def test_a_redirect_to_a_public_page_is_followed(self):
        answers = [FakeResponse(301, headers={"Location": "https://jobs.example.com/new"}), FakeResponse(body=b"<p>Job</p>")]
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", side_effect=answers) as get:
            self.assertEqual(fetch_page("http://jobs.example.com:80/old"), b"<p>Job</p>")
        self.assertEqual([call.args[0] for call in get.call_args_list],
                         ["https://jobs.example.com/old", "https://jobs.example.com/new"])

    def test_a_slow_site_stops_at_the_read_time_limit(self):
        url = slow_site(self)
        with job_link.requests.get(url, stream=True, timeout=(4, 8)) as response, patch("robin.jobs.job_link.MAX_SECONDS", 1):
            started = time.monotonic()
            with self.assertRaisesRegex(LinkError, "too slow"):
                read_body(response)
        self.assertLess(time.monotonic() - started, 3)

    def test_upper_case_html_type_is_a_web_page(self):
        page = FakeResponse(body=b"<p>Job</p>", headers={"Content-Type": "TEXT/HTML"})
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", return_value=page):
            self.assertEqual(fetch_page("https://jobs.example.com/1"), b"<p>Job</p>")

    def test_redirects_are_followed_a_few_times_only(self):
        moved = FakeResponse(301, headers={"Location": "/next"})
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", return_value=moved) as get:
            with self.assertRaisesRegex(LinkError, "too many"):
                fetch_page("https://jobs.example.com/1")
        self.assertEqual(get.call_count, job_link.MAX_REDIRECTS + 1)

    def test_site_answers(self):
        cases = [(FakeResponse(429), "does not let the app read it"), (FakeResponse(403), "does not let the app read it"),
                 (FakeResponse(404), "error 404"), (FakeResponse(headers={"Content-Type": "application/pdf"}), "not a web page"),
                 (FakeResponse(body=b"x" * (job_link.MAX_BYTES + 1)), "too big")]
        for answer, message in cases:
            with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                    patch("robin.jobs.job_link.requests.Session.get", return_value=answer):
                with self.assertRaisesRegex(LinkError, message):
                    fetch_page("https://jobs.example.com/1")

    def test_good_page_is_returned(self):
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", return_value=FakeResponse(body=b"<p>Job</p>")) as get:
            self.assertEqual(fetch_page(" https://jobs.example.com/1 "), b"<p>Job</p>")
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_network_error_has_a_clear_message(self):
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", side_effect=job_link.requests.ConnectionError):
            with self.assertRaisesRegex(LinkError, "did not answer"):
                fetch_page("https://jobs.example.com/1")
            with self.assertRaisesRegex(LinkError, "no valid safe"):
                fetch_page("http://jobs.example.com/1")  # an http site that does not answer on https
        with patch("robin.jobs.job_link.socket.getaddrinfo", side_effect=public_address), \
                patch("robin.jobs.job_link.requests.Session.get", side_effect=job_link.requests.ConnectTimeout):
            with self.assertRaisesRegex(LinkError, "did not answer"):
                fetch_page("http://jobs.example.com/1")  # slow, not missing: trying again can help


class JobLinkRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Path(folder.name) / "jobs.db", web_enabled=True)
        self.client = self.app.test_client()

    def token(self):
        home = BeautifulSoup(self.client.get("/").data, "html.parser")
        return home.select_one("[name=token]")["value"]

    def test_route_returns_the_job_fields(self):
        job = {"company": "Acme", "role": "Backend Engineer", "details": "Python"}
        with patch("robin.app.read_job_link", return_value=job) as reader:
            response = self.client.post("/job-link", data={"link": "https://jobs.example.com/1", "token": self.token()})
        self.assertEqual((response.status_code, response.get_json()), (200, job))
        reader.assert_called_once_with("https://jobs.example.com/1")

    def test_route_explains_a_link_it_cannot_read(self):
        with patch("robin.app.read_job_link", side_effect=LinkError("This site does not let the app read it.")):
            response = self.client.post("/job-link", data={"link": "https://x.example/", "token": self.token()})
        self.assertEqual((response.status_code, response.get_json()),
                         (422, {"error": "This site does not let the app read it."}))

    def test_route_needs_the_page_token(self):
        self.client.get("/")
        with patch("robin.app.read_job_link") as reader:
            self.assertEqual(self.client.post("/job-link", data={"link": "https://x.example/"}).status_code, 403)
        reader.assert_not_called()

    def test_switch_off_or_web_off_hides_the_field_and_the_route(self):
        self.assertIn(b'id="job-link"', self.client.get("/").data)
        for name in ("JOB_LINK", "WEB_ENABLED"):
            with self.subTest(name), patch.dict(self.app.config, {name: False}):
                token = self.token()
                self.assertNotIn(b'id="job-link"', self.client.get("/").data)
                with patch("robin.app.read_job_link") as reader:
                    response = self.client.post("/job-link", data={"link": "https://x.example/", "token": token})
                self.assertEqual(response.status_code, 404)
                reader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
