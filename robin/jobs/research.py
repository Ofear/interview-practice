"""Find dated, first-hand reports. Search snippets are leads only."""
import json
import re
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup
from ddgs import DDGS
from ddgs.exceptions import DDGSException

from robin.interview import plan_steps
from robin.interview.question_plan import prepare_plan


@dataclass(frozen=True)
class Report:
    title: str
    url: str
    published: str
    kind: str
    place: str
    note: str
    theme: str = ""
    quote: str = ""
    origin: str = "Found online"
    interview_month: str = ""


def words(value):
    value = re.sub(r"\bforward[- ]deployed engineer(?:ing)?s?\b", "fde", value.lower())
    value = re.sub(r"\bsde\b", "software engineer", value)
    value = value.replace("c++", "cplusplus").replace("c#", "csharp").replace(".net", "dotnet")
    normalized = " ".join(re.findall(r"[^\W_]+", value))
    return re.sub(r"\bfde(?: fde)+\b", "fde", normalized)


def contains_name(text, name):
    return bool(name.strip()) and f" {words(name)} " in f" {words(text)} "


def year_ago(today):
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)


def recent(value, today):
    try:
        day = date.fromisoformat(value[:10])
        return year_ago(today) <= day <= today
    except (ValueError, TypeError):
        return False


def interview_periods(body):
    """Yield earliest/latest dates for explicit dates near a first-person interview."""
    pattern = (r"\b(?:I (?:interviewed|was interviewed)|my interview(?:s)?"
               r"(?: was| took place)?)\b[^.!?\n]{0,75}?\b(?:in|on)\s+"
               r"((?:[A-Za-z]{3,9}\s+(?:\d{1,2},?\s+)?)?\d{4}(?:-\d{2}-\d{2})?"
               r"|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\b")
    for match in re.finditer(pattern, body, re.I):
        value = match[1].replace(",", "")
        for fmt in ("%Y-%m-%d", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y", "%B %Y", "%b %Y", "%Y"):
            try:
                start = datetime.strptime(value, fmt).date()
            except ValueError:
                continue
            end = start
            if fmt == "%Y":
                end = start.replace(month=12, day=31)
            elif "%d" not in fmt:
                end = start.replace(day=monthrange(start.year, start.month)[1])
            label = start.strftime("%B %Y") if fmt in ("%B %Y", "%b %Y") else value
            yield start, end, label
            break


ROUND_TYPES = (
    (r"system design (?:round|interview)|(?:was asked to|asked me to) design", "design", "a system design exercise"),
    (r"coding (?:round|interview|exercise)|(?:was asked to|asked me to) (?:code|implement)", "coding", "a coding exercise"),
    (r"(?:round \d+\s*[:–-]\s*task assignment|project (?:simulation|walkthrough)|asked (?:me )?about my project)", "project", "a project exercise"),
    (r"behaviou?ral (?:round|interview)", "teamwork", "a round about working with people"),
)

FIRST_HAND = re.compile(r"\b(?:I (?:was (?:asked|selected|interviewed|given)|interviewed|went through|cleared|had to|applied)|my interviewer|the interviewer asked me)\b", re.I)
ATTRIBUTED = re.compile(r"""(?:^|[.!?]\s+|\n)\s*(?:I was asked|(?:my|the) interviewer asked me)\s*[:,]?\s*[“"]([^"“”\n]{8,160}\?)[”"]""", re.I)
NON_REPORT = re.compile(r"\b(?:mock|practice|sample questions|prep guide|how to prepare|upcoming interview)\b", re.I)
UNCERTAIN = re.compile(r"\b(?:no|not|never|without|skip\w*|expect\w*|prepar\w*|tips?|might|maybe|"
                       r"could|would|will|recommend\w*|hypothetical|scheduled|upcoming|practice|mock|"
                       r"next week|didn['’]t|wasn['’]t|isn['’]t|instead of)\b", re.I)
ROUND_EVIDENCE = re.compile(r"\b(?:I|we) (?:had|did|took|completed|passed|cleared|got|was|were)\b|"
                            r"\b(?:asked me to|asked about my|there was|included|consisted of)\b|"
                            r"\bround\s+\d+\s*[:–-]|\b(?:round|interview) (?:was|started|lasted|followed|involved)\b", re.I)


def mentions_other_interview(body, company):
    # A title names the main employer. A comparison inside the article can switch employers.
    if re.search(r"\b(?:at|in|with|for) (?:my|our|a|the) (?:previous|prior|former|other|different)"
                 r" (?:job|employer|company|interview)\b", body, re.I):
        return True
    pattern = (r"(?:\b(?:interview(?:ed)? (?:at|with)|work at|working at)\s+"
               r"|(?:^|(?<=[.!?])\s+)At\s+)([A-Z][\w&.-]*(?:\s+[A-Z][\w&.-]+){0,3})")
    for match in re.finditer(pattern, body):
        name = match[1].rstrip(".,")
        if not (contains_name(name, company) or contains_name(company, name)):
            return True
    return False


def reported_theme(body):
    parts = re.split(r'(?<=[.!?])["”]?\s+|[\r\n]+', body)
    for pattern, key, description in ROUND_TYPES:
        for part in parts:
            if re.search(pattern, part, re.I) and ROUND_EVIDENCE.search(part) and not UNCERTAIN.search(part):
                return key, f"The writer describes {description}."
    return "", ""


def supported_url(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https" or parts.netloc not in (
        "www.fdehub.org", "dev.to", "www.geeksforgeeks.org", "medium.com", "www.interviewquery.com",
        "www.jointaro.com", "www.glassdoor.com",
    ):
        return False
    patterns = {
        "www.fdehub.org": r"/p/[a-z0-9-]+/?",
        "dev.to": r"/[\w-]+/[\w-]+/?",
        "www.geeksforgeeks.org": r"/interview-experiences/[\w-]+/?",
        "medium.com": r"/[\w@.-]+/[\w%-]+/?",
        "www.interviewquery.com": r"/guides/[\w-]+/experiences/\d+/?",
        "www.jointaro.com": r"/interviews/[\w-]+/[\w-]+/[\w-]+/?",
        "www.glassdoor.com": r"/Interview/[\w-]+-RVW\d+\.htm",
    }
    return bool(re.fullmatch(patterns[parts.netloc], parts.path))


def read_public(url):
    with requests.get(url, stream=True, timeout=(3, 4), allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("Page unavailable")
        parts = bytearray()
        for chunk in response.iter_content(16384):
            parts.extend(chunk)
            if len(parts) > 2_500_000:
                raise ValueError("Page too large")
        return bytes(parts)


def discover_web(company, role):
    queries = [f'"{company}" "{role}" interview experience',
               f'"{company}" "{role}" interview questions candidate',
               f'"{company}" interview experience hiring process']
    def lookup(query):
        rows = DDGS(timeout=5).text(query, timelimit="y", max_results=12)
        return [row["href"] for row in rows if isinstance(row.get("href"), str)]

    urls = []
    failures = 0
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        searches = [pool.submit(lookup, query) for query in queries]
        for search in searches:
            try:
                urls.extend(search.result())
            except (DDGSException, requests.RequestException, ValueError, KeyError, TypeError, OSError):
                failures += 1
    return urls, failures


def discover_dev(company, role):
    # A public index also works when general search engines limit requests.
    rows = json.loads(read_public("https://dev.to/api/articles?tag=interviewexperience&per_page=100"))
    return [row["url"] for row in rows if contains_name(row["title"], company)]


def discover_fde(company, role):
    if "fde" not in words(role).split():
        return []
    root = ElementTree.fromstring(read_public("https://www.fdehub.org/feed"))
    return [item.findtext("link", "") for item in root.findall("./channel/item")
            if contains_name(" ".join(item.itertext()), company)]


def read_article(url):
    if not supported_url(url):
        raise ValueError("Unsupported publisher")
    path = urlsplit(url).path
    if urlsplit(url).netloc == "dev.to":
        data = json.loads(read_public("https://dev.to/api/articles" + path.rstrip("/")))
        soup = BeautifulSoup(data["body_html"], "html.parser")
        return data["title"], data["published_at"], article_blocks(soup)
    soup = BeautifulSoup(read_public(url), "html.parser")
    if urlsplit(url).netloc == "www.fdehub.org":
        article = soup.select_one("article")
        if not article or not all(article.select_one(k) for k in ("h1", ".subtitle", "time[datetime]", ".body")):
            raise ValueError("Missing publisher details")
        title = article.select_one("h1").get_text(" ", strip=True)
        subtitle = article.select_one(".subtitle").get_text(" ", strip=True)
        return title, article.select_one("time")["datetime"], subtitle + "\n" + article_blocks(article.select_one(".body"))
    title = soup.select_one("h1")
    published = soup.select_one('meta[property="article:published_time"],meta[itemprop="datePublished"],time[itemprop="datePublished"]')
    body = soup.select_one(".article--viewer_content .text, article, [itemprop=articleBody]")
    if not (title and published and body):
        raise ValueError("No individual dated article")
    stamp = published.get("content") or published.get("datetime", "")
    return title.get_text(" ", strip=True), stamp, article_blocks(body)


def article_blocks(body):
    blocks = body.select("p,h2,h3,h4,h5,li,blockquote")
    return "\n".join(node.get_text(" ", strip=True) for node in blocks) if blocks else body.get_text(" ", strip=True)


LEAD_ROUNDS = (
    (r"decomposition(?:[- ]style)?(?: of)? interviews?|break (?:down|apart) (?:a |the )?problem", "changing_case", "breaking a problem into parts"),
    (r"system design|design a system", "design", "a system design exercise"),
    (r"coding (?:round|exercise|interview)|write (?:some )?code", "coding", "a coding exercise"),
    (r"project (?:walkthrough|exercise|simulation)|walk (?:us |me )?through (?:a|their) project", "project", "a project exercise"),
)


def hiring_lead_report(url, title, published, body, company, role):
    lines = body.splitlines()
    header = words(lines[0]) if lines else ""
    leader = re.fullmatch(r"(?:global )?(?:head|director|vp|manager|lead) of (.+?) at (.+)", header)
    if not leader or leader.groups() != (words(role), words(company)):
        return None
    action = re.compile(r"\b(?:we (?:ask|give) (?:our )?candidates(?: to)?|we run|our (?:interviews?|hiring process) "
                        r"(?:includes?|uses?|starts? with))\s+(?:(?:a|an|the|short|timed|live|small|technical|pair)\s+)*", re.I)
    statements = re.split(r"(?<=[.!?])\s+|\n+", "\n".join(lines[1:]))
    for line in statements:
        if "?" in line or mentions_other_interview(line, company):
            continue
        if re.search(r"\b(?:no|never|previously|used to|might ask|not|without|except|instead of|don['’]t|didn['’]t|former|skip(?:ped)?)\b", line, re.I):
            continue
        intro = action.search(line)
        direct = line[intro.end():] if intro else ""
        own_format = re.search(r"\bwe do interviews,?\s+(?:coming from|using|in) (?:the |a )?(decomposition[^.,!?]+)", line, re.I)
        if own_format:
            direct = own_format[1]
        for pattern, theme, exercise in LEAD_ROUNDS:
            if re.match(pattern, direct, re.I):
                place = "Global team" if any(contains_name(x, "globally at " + company) for x in lines) else "Place unconfirmed"
                return Report(title, url, published[:10], "Hiring lead", place,
                              "The hiring lead describes " + exercise + ".", theme)
    return None


def report_from_article(url, company, role, today):
    title, published, body = read_article(url)
    if not recent(published, today) or NON_REPORT.search(title):
        return None
    if urlsplit(url).netloc == "www.fdehub.org":
        return hiring_lead_report(url, title, published, body, company, role)
    period = ""
    for start, end, period in interview_periods(body):
        if end < year_ago(today) or start > today:
            return None
    if not (contains_name(title, company) and "interview" in title.lower() and FIRST_HAND.search(body)):
        return None
    role_field = re.search(r"\brole (?:offered|applied for)\s*:\s*([^.;|\n]{2,65})", body, re.I)
    if not contains_name(title, role) and not (role_field and contains_name(role_field[1], role)):
        return None
    if mentions_other_interview(body, company):
        return None
    match = ATTRIBUTED.search(body)
    quote = match[1] if match and len(match[1].split()) <= 25 else ""
    theme, note = reported_theme(body)
    if not (quote or theme):
        return None
    return Report(title, url, published[:10], "Candidate report", "Place unconfirmed",
                  note or "The writer quotes a question from their interview.", theme, quote,
                  interview_month=period)


def reviewed(company, role, today):
    data = json.loads(Path(__file__).with_name("reviewed.json").read_text())
    return [Report(**{k: v for k, v in item.items() if k not in ("company", "role")},
                   origin="From the checked source list")
            for item in data if words(company) == words(item["company"])
            and words(role) == words(item["role"]) and recent(item["published"], today)]


def live_reports(company, role, today):
    urls = []
    errors = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        web = pool.submit(discover_web, company, role)
        feeds = [pool.submit(provider, company, role) for provider in (discover_fde, discover_dev)]
        for search in [web, *feeds]:
            try:
                if search is web:
                    found, failures = search.result()
                    urls.extend(found)
                    errors += failures
                else:
                    urls.extend(search.result())
            except (DDGSException, ElementTree.ParseError, requests.RequestException, ValueError, KeyError, TypeError, OSError):
                errors += 1
    candidates = list(dict.fromkeys(url.split("?")[0].split("#")[0] for url in urls if supported_url(url)))
    reports = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        reads = [pool.submit(report_from_article, url, company, role, today) for url in candidates[:5]]
        for read in reads:
            try:
                report = read.result()
                if report:
                    reports.append(report)
            except (requests.RequestException, ValueError, KeyError, TypeError, OSError):
                errors += 1
    return reports, errors


def collect_reports(company, role, online, today=None):
    today = today or date.today()
    reports = reviewed(company, role, today)
    errors = 0
    if online:
        plan_steps.step("Checking the web for interview reports")
        found, errors = live_reports(company, role, today)
        reports = found + reports
    reports.sort(key=lambda r: r.published, reverse=True)
    unique = {}
    for report in reports:
        unique.setdefault(report.url.rstrip("/"), report)
    return {"reports": [asdict(r) for r in unique.values()], "online": online,
            "limited": bool(errors), "checked": today.isoformat()}


def build_pack(company, role, details, online, today=None, **options):
    pack = collect_reports(company, role, online, today)
    return prepare_plan(company, role, details, pack, **options)
