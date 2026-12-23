"""Read a job post from a link the user gives, so the Add a job form can fill itself."""
import ipaddress
import json
import re
import socket
import threading
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
import urllib3
from bs4 import BeautifulSoup

MAX_BYTES = 2_500_000
MAX_SECONDS = 15
MAX_REDIRECTS = 3
MAX_NAME = 100
MAX_DETAILS = 8000
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
           "Accept": "text/html,application/xhtml+xml"}
BLOCKS = ["p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "table"]
NOISE = ["script", "style", "noscript", "template", "svg", "nav", "header", "footer", "form", "button", "iframe"]
# LinkedIn job pages: the job title, the company and the job text.
LINKEDIN_PARTS = ("h1.top-card-layout__title", "a.topcard__org-name-link", "div.show-more-less-html__markup")
# IPv6 forms that carry an IPv4 address in their last 32 bits.
IPV4_INSIDE = (ipaddress.ip_network("::ffff:0:0/96"), ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"))
BLOCKED = "This site does not let the app read it. Paste the job text instead."
NO_HTTPS = "This site has no valid safe (https) connection, so the app does not read it. Paste the job text instead."
TOO_SLOW = "The page is too slow to read. Paste the job text instead."


class LinkError(ValueError):
    pass


def read_job_link(link):
    """Return the company, role and details of the job post at this link."""
    job = read_job(within_time_limit(fetch_page, link))
    if not job["role"] and not job["details"]:
        raise LinkError("No job post was found on this page. Paste the job text instead.")
    return job


def within_time_limit(work, link):
    """Run the work in its own thread, so a site that answers very slowly cannot keep the user waiting."""
    result = {}

    def run():
        try:
            result["page"] = work(link)
        except Exception as error:  # passed to the caller below
            result["error"] = error

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(MAX_SECONDS + 5)
    if worker.is_alive():
        raise LinkError(TOO_SLOW)
    if "error" in result:
        raise result["error"]
    return result["page"]


def fetch_page(link):
    url = link.strip()
    with requests.Session() as browser:
        browser.trust_env = False  # no proxy or saved logins from this computer: the app talks to the site itself
        for _ in range(MAX_REDIRECTS + 1):
            check_public(url)
            asked_for_http = urlsplit(url).scheme == "http"
            url = secure(url)
            try:
                with browser.get(url, headers=HEADERS, stream=True, timeout=(4, 5), allow_redirects=False) as response:
                    if response.is_redirect:
                        url = next_page(url, response.headers["Location"])
                        continue
                    check_answer(response)
                    return read_body(response)
            except (requests.RequestException, urllib3.exceptions.HTTPError) as error:
                no_https = isinstance(error, requests.exceptions.SSLError) or (
                    asked_for_http and isinstance(error, requests.ConnectionError)
                    and not isinstance(error, requests.ConnectTimeout))
                message = NO_HTTPS if no_https else "The site did not answer. Try again, or paste the job text."
                raise LinkError(message) from None
    raise LinkError("The link sends the app to too many other pages.")


def next_page(url, location):
    try:
        target = urljoin(url, location)
        back_to_http = urlsplit(target).scheme == "http" and same_page(secure(target), url)
    except ValueError:
        raise LinkError("The site sends the app to a broken link. Paste the job text instead.") from None
    if back_to_http:
        raise LinkError(NO_HTTPS)  # the https page sends us back to its http page
    return target


def same_page(first, second):
    """Same site (any letter case) and the same path and query (exact)."""
    one, two = urlsplit(first), urlsplit(second)
    return one.netloc.casefold() == two.netloc.casefold() and (one.path, one.query) == (two.path, two.query)


def check_public(url):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise LinkError("This link is not valid. Check it, or paste the job text.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise LinkError("Enter a full link that starts with https://")
    if parts.username or parts.password or port not in (None, 80, 443):
        raise LinkError("The app reads only normal web links.")
    try:
        found = socket.getaddrinfo(parts.hostname, port or 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise LinkError("This site was not found. Check the link.") from None
    if not all(is_public(item[4][0]) for item in found):
        raise LinkError("The app reads only public job sites, not this computer or your home network.")


def secure(url):
    """Read over https only. A name that later points to a home device fails the certificate check,
    so no web request is sent to that device."""
    parts = urlsplit(url)
    if parts.scheme != "http":
        return url
    netloc = parts.netloc.rsplit(":", 1)[0] if parts.port == 80 else parts.netloc
    return urlunsplit(parts._replace(scheme="https", netloc=netloc))


def is_public(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6 and any(ip in network for network in IPV4_INSIDE):
        ip = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    if ip.version == 6 and ip.is_site_local:
        return False
    return ip.is_global and not ip.is_multicast


def check_answer(response):
    if response.status_code in (401, 403, 429, 999):
        raise LinkError(BLOCKED)
    if response.status_code != 200:
        raise LinkError(f"The site answered with error {response.status_code}. Check the link.")
    if "html" not in response.headers.get("Content-Type", "text/html").lower():
        raise LinkError("This link is not a web page. Use the link of the job post.")


def read_body(response):
    started = time.monotonic()
    body = bytearray()
    # read1 gives what has arrived so far, so a site that sends very slowly cannot pass the time limit.
    while chunk := response.raw.read1(16384, decode_content=True):
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            raise LinkError("The page is too big to read. Paste the job text instead.")
        if time.monotonic() - started > MAX_SECONDS:
            raise LinkError(TOO_SLOW)
    return bytes(body)


def read_job(page):
    soup = BeautifulSoup(page, "html.parser")
    posting = find_posting(soup)
    if posting:
        return from_posting(posting)
    return from_linkedin(soup) or from_page(soup)


def find_posting(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.get_text(), strict=False)
            for item in walk(data):
                kinds = item.get("@type")
                if kinds == "JobPosting" or (isinstance(kinds, list) and "JobPosting" in kinds):
                    return item
        except (ValueError, RecursionError):
            continue
    return None


def walk(data):
    if isinstance(data, list):
        for item in data:
            yield from walk(item)
    elif isinstance(data, dict):
        yield data
        yield from walk(data.get("@graph", []))


def from_posting(posting):
    company = posting.get("hiringOrganization") or ""
    if isinstance(company, list):
        company = company[0] if company else ""
    if isinstance(company, dict):
        company = company.get("name") or ""
    return {"company": short(company), "role": short(posting.get("title") or ""),
            "details": to_text(str(posting.get("description") or ""))}


def from_linkedin(soup):
    role, company, details = (soup.select_one(part) for part in LINKEDIN_PARTS)
    if not role or not details:
        return None
    return {"company": short(company.get_text() if company else ""), "role": short(role.get_text()),
            "details": to_text(str(details))}


def from_page(soup):
    names = [split_title(title, site_name(soup)) for title in page_titles(soup)] or [("", "")]
    # Use the first title that names the company. Else use the first title.
    company, role = next((name for name in names if name[0]), names[0])
    for tag in soup(NOISE):
        tag.decompose()
    body = soup.find("main") or soup.body or soup
    return {"company": short(company), "role": short(role), "details": to_text(str(body))}


def page_titles(soup):
    tag = soup.find("meta", property="og:title")
    titles = [tag.get("content", "") if tag else "", soup.title.get_text() if soup.title else ""]
    return [title for title in titles if title.strip()]


def site_name(soup):
    tag = soup.find("meta", property="og:site_name")
    return tag.get("content", "") if tag else ""


def split_title(title, site):
    title = re.sub(r"^\s*Job Application for\s+", "", " ".join(title.split()), flags=re.I)
    parts = re.split(r"\s+[-|–—]\s+", title)
    site_in_title = site and len(parts) > 1 and site.casefold() in (part.casefold() for part in parts)
    if site_in_title:
        title = " - ".join(part for part in parts if part.casefold() != site.casefold())
    found = re.fullmatch(r"(.+?)\s+at\s+(.+)", title)
    if found:
        return re.split(r"\s+[-|–—]\s+", found[2])[0], found[1]
    return (site, title) if site_in_title else ("", title)


def to_text(markup):
    soup = BeautifulSoup(markup, "html.parser")
    if not soup.find() and "&lt;" in markup:
        # Some sites escape the HTML twice ("&lt;p&gt;"). Read it once more to get the tags.
        soup = BeautifulSoup(soup.get_text(), "html.parser")
    for item in soup.find_all("li"):
        item.insert(0, "- ")
    for tag in soup.find_all(BLOCKS):
        tag.insert_after("\n")
    for tag in soup.find_all("br"):
        tag.replace_with("\n")
    lines = [" ".join(line.split()) for line in soup.get_text().split("\n")]
    return cut("\n".join(line for line in lines if line and line != "-"))


def cut(text):
    """Keep whole lines that fit the form. The browser sends each line break as 2 characters."""
    kept, size = [], -2
    for line in text.split("\n"):
        size += len(line) + 2
        if size > MAX_DETAILS:
            break
        kept.append(line)
    return "\n".join(kept) or text[:MAX_DETAILS]


def short(value):
    return " ".join(str(value or "").split())[:MAX_NAME]
