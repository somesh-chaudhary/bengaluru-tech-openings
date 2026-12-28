"""Check public destinations without credentials, scripting or form submissions."""

import datetime as dt
import html
import ipaddress
import re
import socket
import threading
import time
from collections import defaultdict
from urllib import error, parse, request

locks = defaultdict(threading.Lock)
last = {}
blocked = set()


def safe(url):
    u = parse.urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username is not None
        or u.port not in (None, 443)
    ):
        raise ValueError("Unsupported destination")
    if any(
        not ipaddress.ip_address(i[4][0]).is_global
        for i in socket.getaddrinfo(u.hostname, 443)
    ):
        raise ValueError("Nonpublic destination")
    return u


def pace(host, delay=0.32):
    with locks[host]:
        if host in blocked:
            raise ValueError("Rate limited")
        pause = last.get(host, 0) + delay - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        last[host] = time.monotonic()


class Redirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        pace(safe(newurl).hostname)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def words(s):
    return " ".join(re.findall(r"[a-z0-9]+", html.unescape(s).lower()))


def classify(job, final, body):
    dest = parse.urlsplit(final)
    orig = parse.urlsplit(job["url"])
    cleaned = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", body)
    visible = " ".join(html.unescape(re.sub("<[^>]*>", " ", cleaned)).split())
    header = " ".join(
        re.findall(r"(?is)<(?:title|h1)\b[^>]*>(.*?)</(?:title|h1)>", cleaned)
    )
    if re.search(
        r"(?i)captcha|verify you are human|access denied|just a moment\.\.\.|security check|request blocked",
        header + " " + visible[:230],
    ):
        return "Unconfirmed", "Access challenge"
    if re.search(
        r"/(?:expired|job-expired|job-closed)(?:/|$)", dest.path, re.I
    ) or re.search(
        r"(?i)\b(?:this |the )?(?:job(?: ad| posting| opening)?|vacancy|position|posting|requisition) (?:has expired|is (?:no longer (?:open|available|accepting applications)|closed|filled)|has been (?:closed|filled|removed))|no longer accepting applications (?:for this|for the) (?:role|position|job)|applications (?:are |have )?(?:now )?closed\b",
        visible[:4000],
    ):
        return "Expired", "Employer reports closure"
    if re.search(r"(?i)\b(?:page|job) (?:was )?not found\b", words(header)):
        return "Unconfirmed", "Job page not found"
    if re.fullmatch(
        r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:(?:careers?|jobs?|open-positions)(?:/(?:search|jobs|opportunities|list))?)?/?",
        dest.path,
        re.I,
    ) and not any(str(job["jid"]) == v for k, v in parse.parse_qsl(dest.query)):
        return "Generic", "Generic careers page"
    title = words(job["title"])
    metadata = " ".join(
        re.findall(r"(?i)<meta[^>]*(?:og:title|twitter:title)[^>]*>", cleaned)
    )
    heading = words(re.sub("<[^>]+>", " ", header) + " " + metadata)
    match = bool(title) and (" " + title + " ") in (" " + heading + " ")
    location = parse.unquote(dest.path + "?" + dest.query)
    specific = any(
        len(str(v)) >= 4 and str(v).lower() in location.lower()
        for v in [job["jid"], job.get("req") or ""]
    )
    if not match and specific and title and title in words(visible[:700]):
        match = True
    if not match:
        if re.search(
            r"\b(open roles|search jobs|job search|all jobs|open positions|search results)\b",
            heading,
        ):
            return "Generic", "Search or careers index"
        return "Unconfirmed", "Role title not corroborated"
    if (
        dest.hostname != orig.hostname
        and not (dest.hostname or "").endswith("." + str(orig.hostname))
        and not specific
    ):
        return "Unconfirmed", "Redirect changed employer domain"
    if job["source"] == "Workday":
        if specific and job.get("_canApply") is True:
            return "Verified", "Role page and employer accepting applications"
        return "Unconfirmed", "Workday application status not confirmed"
    form = bool(
        re.search(
            r'(?is)<form[^>]*(?:application|apply)|<input[^>]*(?:first_name|firstname|name="name")',
            cleaned,
        )
    )
    action = bool(
        re.search(
            r'(?is)<(?:a|button)\b[^>]*(?:href="[^"]*apply|data-[^=]*apply)|<(a|button)\b[^>]*>[^<]{0,30}\bapply\b',
            cleaned,
        )
    )
    hosted = (
        dest.hostname == "jobs.smartrecruiters.com"
        and "/oneclick-ui/" in dest.path
        or dest.hostname == "jobs.ashbyhq.com"
        and specific
        and dest.path.rstrip("/").endswith("/application")
        or dest.hostname == "apply.workable.com"
        and specific
        and dest.path.rstrip("/").endswith("/apply")
    )
    if (specific or hosted or orig.path == dest.path and len(dest.path) > 14) and (
        form or action or hosted
    ):
        return "Verified", "Role title and application destination matched"
    return "Unconfirmed", "Application action not corroborated"


def verify(job):
    job["verified"] = False
    now = dt.datetime.now(dt.timezone.utc)
    if (
        job["expires"]
        and job["expires"]
        < (now + dt.timedelta(hours=5, minutes=30)).date().isoformat()
    ):
        status, reason = "Expired", "Published deadline passed"
    else:
        try:
            url = job["url"]
            host = safe(url).hostname
            pace(host)
            req = request.Request(
                url,
                headers={
                    "User-Agent": "PublicJobBoardReader/2.0",
                    "Accept": "text/html",
                },
            )
            with request.build_opener(Redirect()).open(req, timeout=14) as page:
                if page.headers.get_content_type() != "text/html":
                    raise ValueError("Not an HTML application page")
                status, reason = classify(
                    job, page.geturl(), page.read(2000000).decode("utf8", "replace")
                )
        except error.HTTPError as exc:
            if exc.code == 429:
                blocked.add(parse.urlsplit(exc.url).hostname)
            status = "Expired" if exc.code == 410 else "Unconfirmed"
            reason = "HTTP " + str(exc.code)
        except Exception as exc:
            status, reason = (
                "Unconfirmed",
                type(exc).__name__ + " during destination check",
            )
    job.pop("_canApply", None)
    job.update(
        verification=status,
        checkReason=reason,
        verified=status == "Verified",
        checkedAt=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    )
    return job
