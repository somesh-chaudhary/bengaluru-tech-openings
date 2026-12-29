"""Public-only vacancy scanner. Python 3.11+, no authentication or packages required."""

import concurrent.futures
import datetime as dt
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
import time
import threading
from collections import Counter
meter = Counter()
lock = threading.Lock()
deep = dt.datetime.now(dt.timezone(dt.timedelta(hours=5,minutes=30))).weekday() == 6

def tick(label):
    with lock:
        meter[label] += 1


if __package__:
    from . import verification as links
else:
    import verification as links
from urllib import error, parse, request

ROOT = Path(__file__).resolve().parent
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
CITY = re.compile(
    r"\b(?:bengaluru|bangalore|bengalooru|whitefield|koramangala|electronic city|manyata tech park|bellandur|marathahalli|hsr layout|mahadevapura|indiranagar|sarjapur road|outer ring road,? blr)\b",
    re.I,
)
TECH = re.compile(
    r"engineer|software|developer|programmer|technology analyst|campus hire|graduate|trainee|apprentice|intern(?:ship)?\b|associate.{0,15}(?:analyst|consultant)|firmware|systems analyst|computer vision|security analyst|cyber.security|validation|data scien|deep learning|product analyst|hardware verification|\b(?:sde|sdet|qa|ai|ml|genai|bi|it|sap|etl|cloud|devops|java|python|frontend|backend|programmer|technology|technical|embedded|data|graduate trainee|computer science)\b|business analy|full.?stack|machine learning|network|automati|robotics|cybersecurity|test(er|ing)|research intern",
    re.I,
)
EXCLUDE = re.compile(
    r"\b(?:sales|recruiter|marketing|telecall\w*|manager|director|staff|principal|senior|lead|sr|architect|head|vp|account executive|talent acquisition|legal|finance|mechanical|civil|construction|procurement|manufacturing|maintenance|production line|field service|payroll)\b",
    re.I,
)


def text(raw):
    s = html.unescape(html.unescape(str(raw or "")))
    s = re.sub(r"<(?:br\b[^>]*|/(?:p|li|div|h[1-6]))>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", "[contact omitted]", s)
    s = re.sub(r"(?<!\w)(?:\+?91[\s-]?)?[6-9]\d{4}[ -]?\d{5}\b", "[contact omitted]", s)
    return "\n".join(" ".join(line.split()) for line in s.splitlines() if line.strip())


def get(url, payload=None):
    host = parse.urlsplit(url).hostname
    for n in range(3):
        try:
            # Workday tenants share infrastructure and rate limits.
            if host.endswith(".myworkdayjobs.com"):
                links.pace("workday-cxs", 2.4)
            links.pace(host, 0.45)
            tick("requests")
            if n: tick("retries")
            with request.urlopen(
                request.Request(
                    url,
                    data=json.dumps(payload).encode() if payload else None,
                    headers={"Content-Type": "application/json"}
                    | {
                        "User-Agent": "PublicJobBoardReader/1.0",
                        "Accept": "application/json",
                    },
                ),
                timeout=14,
            ) as response:
                return json.load(response)
        except error.HTTPError as exc:
            if exc.code == 429:
                # Stop requests to this host for this run. Never rotate around a limit.
                links.blocked.add(host)
                raise
            if exc.code not in [500, 502, 503, 504] or n == 2:
                raise
            wait = exc.headers.get("Retry-After", "")
            if wait and (not wait.isdigit() or int(wait) > 45):
                raise
            time.sleep(max(2 ** (n + 1), int(wait or 0)))
        except (error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            if n == 2:
                raise
            time.sleep(2 ** (n + 1))


def canonical(url):
    u = parse.urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username:
        raise ValueError("Invalid application URL")
    params = [
        (k, v)
        for k, v in parse.parse_qsl(u.query)
        if not k.lower().startswith(("utm_", "gh_src", "source", "ref", "tracking"))
    ]
    return parse.urlunsplit(
        (
            "https",
            u.netloc.lower(),
            u.path.rstrip("/"),
            parse.urlencode(sorted(params)),
            "",
        )
    )


def suitable(title, loc):
    title = title.replace("_", " ")
    return bool(
        CITY.search(loc)
        and TECH.search(title)
        and not EXCLUDE.search(title)
        and not re.search(r"\b(?:remote[- ]only|fully remote)\b", loc, re.I)
        and not re.search(
            r"\b(?:II|III|IV|IIIa|V|[2-9]\+?\s*(?:years?|yrs)|[3-9]|presales|pre.sales|construction|electrical design|procurement|content writer|talent|hr|accounting|strategic|civil|operations executive|supply chain|legal|product management|internals|design verification manager|analog design)\b",
            title,
            re.I,
        )
    )


EARLY = re.compile(
    r"\b(?:2027|new.grad\w*|graduate|university hire|early talent|apprenticeship|fresher\w*|entry.level|associate|intern(?:ship)?|apprentice|trainee|early.career|junior|engineer (?:i|1)|sde.?(?:1|i)|university|campus|0\s*[-–]\s*1)\b",
    re.I,
)


def rank(title):
    return 0 if EARLY.search(title) else 1


def job(
    src,
    jid,
    title,
    loc,
    link,
    desc,
    posted=None,
    kind="",
    mode="",
    req="",
    expires="",
    verified=False,
):
    title, loc = text(title), text(loc)
    if not suitable(title, loc) or not link or not jid:
        return
    rid = str(req or "").strip()
    if not re.search(r"\d", rid) or len(rid) > 90:
        rid = ""
    return dict(
        company=src["company"],
        source=src["adapter"],
        board=src["board"],
        jid=str(jid),
        req=rid,
        title=title,
        location=loc,
        url=canonical(link),
        description=text(desc)[:24000],
        posted=str(posted or "")[:10],
        kind=text(kind),
        mode=text(mode),
        expires=str(expires or "")[:10],
        verified=False,
    )


def greenhouse(src):
    data = get(
        "https://boards-api.greenhouse.io/v1/boards/"
        + src["board"]
        + "/jobs?content=true"
    )["jobs"]
    for o in data:
        yield job(
            src,
            o["id"],
            o["title"],
            ", ".join(dict.fromkeys([o["location"]["name"] or ""] + [a["name"] for a in (o.get("locations") or []) if isinstance(a,dict) and a.get("name")])),
            o["absolute_url"],
            o.get("content"),
            o.get("first_published"),
            req=o.get("requisition_id"),
            expires=o.get("application_deadline"),
        )


def lever(src):
    for o in get("https://api.lever.co/v0/postings/" + src["board"] + "?mode=json"):
        c = o.get("categories", {})
        # createdAt is not necessarily the public posting date.
        desc = "\n".join(
            [o.get("descriptionPlain", "")]
            + [x["text"] + "\n" + x["content"] for x in o.get("lists", [])]
            + [o.get("additionalPlain", ""), o.get("salaryDescriptionPlain", "")]
        )
        pay = o.get("salaryRange") or {}
        if pay:
            desc += (
                "\n"
                + str(pay.get("currency"))
                + " "
                + str(pay.get("min"))
                + " - "
                + str(pay.get("max"))
                + " "
                + str(pay.get("interval"))
            )
        yield job(
            src,
            o["id"],
            o["text"],
            ", ".join(c.get("allLocations") or [c.get("location", "")]),
            o.get("applyUrl") or o["hostedUrl"],
            desc,
            kind=c.get("commitment"),
            mode=o.get("workplaceType"),
        )


def ashby(src):
    for o in get(
        "https://api.ashbyhq.com/posting-api/job-board/"
        + src["board"]
        + "?includeCompensation=true"
    )["jobs"]:
        if not o.get("isListed", True):
            continue
        desc = (
            o.get("descriptionPlain", "")
            + "\n"
            + str((o.get("compensation") or {}).get("compensationTierSummary") or "")
        )
        yield job(
            src,
            o.get("id") or o["jobUrl"].split("/")[-1],
            o["title"],
            ", ".join(
                [o["location"]]
                + [x.get("location", "") for x in o.get("secondaryLocations", [])]
            ),
            o.get("applyUrl") or o["jobUrl"],
            desc,
            o.get("publishedAt"),
            (
                "Full-time"
                if o.get("employmentType") == "FullTime"
                else o.get("employmentType")
            ),
            (
                "On-site"
                if o.get("workplaceType") == "OnSite"
                else o.get("workplaceType") or ("Remote" if o.get("isRemote") else "")
            ),
        )


def workable(src):
    data = get("https://apply.workable.com/api/v1/widget/accounts/" + src["board"])
    for r in data["jobs"]:
        cities = [r.get("city")] + [
            v.get("city") for v in r.get("locations") or [] if not v.get("hidden")
        ]
        yield job(
            src,
            r["shortcode"],
            r["title"],
            ", ".join(filter(None, cities)),
            r.get("application_url") or r["url"],
            " ".join(
                filter(
                    None,
                    [r.get("experience"), r.get("education"), r.get("description")],
                )
            ),
            r.get("published_on"),
            r.get("employment_type"),
            "Remote" if r.get("telecommuting") else "",
        )


def amazon(src):
    base = "https://www.amazon.jobs/en/search.json?normalized_location%5B%5D=Bengaluru%2C+Karnataka%2C+IND&result_limit=100"
    seen = set()
    for suffix in (
        "&base_query=intern",
        "&base_query=graduate",
        "&base_query=2027",
        "&base_query=apprentice",
        "&base_query=university",
        "&base_query=Software+Development+Engineer+I",
        "",
        *("&offset="+str(i) for i in range(100, 4000 if deep else 1300,100)),
    ):
        data = get(base + suffix)
        if suffix.startswith("&offset=") and not data["jobs"]:
            break
        for o in data["jobs"]:
            if o["id_icims"] in seen:
                continue
            seen.add(o["id_icims"])
            if o.get("country_code") != "IND" or o.get("is_manager") is True:
                yield None
                continue
            try:
                posted = dt.datetime.strptime(o["posted_date"], "%B %d, %Y").date()
            except (ValueError, TypeError):
                posted = ""
            desc = "\n".join(
                [
                    o.get("description") or "",
                    "Basic qualifications",
                    o.get("basic_qualifications") or "",
                    "Preferred qualifications",
                    o.get("preferred_qualifications") or "",
                ]
            )
            yield job(
                src,
                o["id_icims"],
                o["title"],
                o["location"],
                "https://www.amazon.jobs" + o["job_path"],
                desc,
                posted,
                o.get("job_schedule_type"),
            )


def smart(src):
    base = "https://api.smartrecruiters.com/v1/companies/" + src["board"] + "/postings"
    pool = {}
    for city in ("Bengaluru", "Bangalore"):
        for offset in range(0, 6000 if deep else 2000, 100):
            p = get(
                base
                + "?limit=100&city="
                + city
                + ("&offset=" + str(offset) if offset else "")
            )
            for o in p["content"]:
                pool[o["id"]] = o
            if not p["content"] or offset + len(p["content"]) >= p["totalFound"]:
                break
    for o in pool.values():
        l = o["location"]
        loc = l.get("fullLocation") or l.get("city", "")
        if o.get("experienceLevel", {}).get("label") in (
            "Mid-Senior Level",
            "Director",
            "Executive",
        ):
            yield None
            continue
        r = job(
            src,
            o["id"],
            o["name"],
            loc,
            base + "/" + str(o["id"]),
            "",
            o.get("releasedDate"),
            o.get("typeOfEmployment", {}).get("label"),
            (
                "Hybrid"
                if l.get("hybrid")
                else (
                    "Remote"
                    if l.get("remote")
                    else "On-site" if l.get("remote") is False else ""
                )
            ),
            o.get("refNumber"),
        )
        if r:
            r["_detail"] = r["url"]
            r["_experience"] = o.get("experienceLevel", {}).get("label", "")
        yield r


def workday(src):
    tenant, cluster, site = src["board"].split(".")
    host = "https://" + tenant + "." + cluster + ".myworkdayjobs.com"
    base = host + "/wday/cxs/" + tenant + "/" + site
    pool = {}
    try:
        for query in (src["query"],):
            limit = 260 if deep else 80
            cursor = 20 if deep else src.get("cursor",20)
            for offset in [0,*range(cursor,cursor+limit-20,20)]:
                data = get(
                    base + "/jobs",
                    dict(appliedFacets={}, limit=20, offset=offset, searchText=query),
                )
                for o in data["jobPostings"]:
                    if o.get("externalPath"):
                        pool[o["externalPath"]] = o
                src["cursor"] = max(20, offset+20)
                if not data["jobPostings"] or offset + 20 >= data["total"]:
                    src["cursor"] = 20
                    break
            if data["total"] > limit:
                tick("boundedBoards")
                for term in ("Intern", "Graduate", "Associate", "Engineer I", "2027"):
                    results = get(
                        base + "/jobs",
                        dict(appliedFacets={}, limit=20, offset=0, searchText=term),
                    )
                    for o in results["jobPostings"]:
                        if o.get("externalPath"):
                            pool[o["externalPath"]] = o
    except (error.URLError, TimeoutError, ConnectionError, ValueError, KeyError):
        if not pool:
            raise
        src["partial"] = True
    for path, o in pool.items():
        if not path.startswith("/job/") or ".." in path:
            yield None
            continue
        jid = path.rsplit("_", 1)[-1]
        loc = o.get("locationsText", "")
        if not CITY.search(loc) and CITY.search(path.split("/")[2]):
            loc = path.split("/")[2].replace("-", " ")
        r = job(src, jid, o["title"], loc, host + "/" + site + path, "", req=jid)
        if r:
            r["_detail"] = base + path
        yield r


def enrich(r):
    url = r.pop("_detail", None)
    if not url:
        return r
    data = get(url)
    if r["source"] == "SmartRecruiters":
        if str(data.get("id")) != r["jid"]:
            raise ValueError("Wrong posting")
        sect = data.get("jobAd", {}).get("sections", {})
        desc = "\n".join(
            str(v.get("title", "")) + "\n" + str(v.get("text", ""))
            for v in sect.values()
            if isinstance(v, dict)
        )
        r.update(
            url=canonical(data.get("applyUrl") or data["postingUrl"]),
            description=text(desc + "\n" + r.pop("_experience", ""))[:24000],
        )
    else:
        o = data["jobPostingInfo"]
        if not o.get("externalUrl") or o.get("posted") is False:
            return None
        loc = ", ".join(
            filter(
                None,
                [o.get("location")]
                + [x for x in o.get("additionalLocations", []) if isinstance(x, str)],
            )
        )
        if not CITY.search(loc):
            return None
        r.update(
            url=canonical(o["externalUrl"]),
            description=text(o.get("jobDescription"))[:24000],
            location=loc,
            kind=text(o.get("timeType")),
            posted=str(o.get("startDate") or "")[:10],
            expires=str(o.get("endDate") or "")[:10],
            _canApply=o.get("canApply"),
        )
    return r


ADAPTERS = {
    "Greenhouse": greenhouse,
    "Lever": lever,
    "Ashby": ashby,
    "SmartRecruiters": smart,
    "Workday": workday,
    "Workable": workable,
    "Amazon": amazon,
}


def scan(src):
    name = src["company"] + " · " + src["adapter"] + src.get("track", "")
    health = {"name": name, "count": 0, "read": 0, "status": "OK", "detail": ""}
    if not src.get("enabled", True):
        health.update(
            status="Disabled", detail=src.get("reason", "Disabled in sources.json")
        )
        return health, []
    try:
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", src["board"]) or src.get(
            "city", "Bengaluru"
        ) not in ["Bengaluru", "Bangalore"]:
            raise ValueError("Check source configuration")
        rows = list(ADAPTERS[src["adapter"]](src))
        matches = [r for r in rows if r]
        # Bound per-employer fanout. Always inspect early-career titles first.
        matches.sort(key=lambda r: r["posted"], reverse=True)
        matches.sort(key=lambda r: rank(r["title"]))
        depth = max(65 if deep else 40, sum(rank(r["title"]) == 0 for r in matches))
        sample = matches[:min(depth, 110)]
        if len(sample) < len(matches):
            health["detail"] = "Ranked sample of " + str(len(matches)) + " titles"
        if src.get("partial"):
            health["detail"] += " Partial pagination"
        health.update(read=len(rows), count=len(sample))
        if not rows:
            health.update(
                status="Empty", detail="No postings returned. Not counted as connected."
            )
        matches = sample
        return health, matches
    except Exception as e:
        health.update(status="Failed", detail=str(e)[:160])
        return health, []
    finally:
        time.sleep(0.65)
        print(name, health["status"], health["count"], health["detail"], flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9+#]", "", s.lower())


def fingerprint(desc):
    return sorted(set(re.findall("[a-z]{4,}", desc.lower())))[:220]


def key_for(row, index):
    employer = norm(row["company"])
    rid = norm(row["req"])
    native = row["source"] + ":" + row["board"] + ":" + row["jid"]
    words = set(fingerprint(row["description"]))
    title = norm(row["title"])

    def match(old):
        if old["employer"] != employer:
            return False
        if rid and old["req"]:
            return rid == old["req"]
        if native in old["ids"] or row["url"] in old["urls"]:
            return True
        if old["title"] != title:
            return False
        if any(
            x.startswith(row["source"] + ":" + row["board"] + ":") for x in old["ids"]
        ):
            return False
        prev = set(old["words"])
        return len(words) > 12 and len(prev & words) / len(prev | words) >= 0.80

    key = next((k for k, r in index.items() if match(r)), None)
    if not key:
        key = hashlib.sha256((employer + ":" + (rid or native)).encode()).hexdigest()[
            :24
        ]
        index[key] = dict(
            employer=employer,
            req=rid,
            ids=[],
            urls=[],
            words=sorted(words),
            title=title,
        )
    old = index[key]
    if rid:
        old["req"] = rid
    if native not in old["ids"]:
        old["ids"].append(native)
    if row["url"] not in old["urls"]:
        old["urls"].append(row["url"])
    return key


def merge(previous, index, batches, stamp):
    today = stamp[:10]
    health = [h for h, _ in batches]
    ok = {h["name"] for h in health if h["status"] == "OK"}
    rows = {j["id"]: j for j in previous.get("rows", [])}
    seen = set()
    identical = set()
    duplicates = 0
    for h, items in batches:
        for j in sorted(items, key=lambda row: not row.get("verified")):
            signature = (norm(j["company"]), norm(j["title"]), norm(j["description"]), norm(j["req"]) or (j["source"], j["jid"]))
            if len(signature[2]) > 100 and signature in identical:
                duplicates += 1
                continue
            identical.add(signature)
            key = key_for(j, index)
            entry = index[key]
            entry.setdefault("first", today)
            if key in seen:
                duplicates += 1
                if (rows[key]["verified"], len(rows[key]["description"])) >= (j["verified"], len(j["description"])):
                    continue
            seen.add(key)
            # An ambiguous repeat check does not prove a previously closed role reopened.
            prior = rows.get(key, {})
            if (prior.get("state") == "Expired" and j.get("verification") == "Unconfirmed"):
                j = dict(j, verification="Expired", verified=False,
                         checkReason="Previous closure, recheck inconclusive",
                         checkedAt=prior.get("checkedAt", j.get("checkedAt")))
            rows[key] = dict(
                j,
                id=key,
                first=entry["first"],
                last=today,
                state=(
                    "Expired"
                    if j.get("verification") == "Expired"
                    or j["expires"]
                    and j["expires"] < today
                    else "Active"
                ),
            )
    if ok:
        for key, j in list(rows.items()):
            if key not in seen:
                if j["expires"] and j["expires"] < today:
                    j["state"] = "Expired"
                elif j["state"] == "Active":
                    j["state"] = "Unavailable"
                if (
                    dt.date.fromisoformat(today) - dt.date.fromisoformat(j["last"])
                ).days > 35:
                    del rows[key]
    return dict(
        version=1,
        connected=len(
            {
                h["name"].split(" · ")[0]
                for h in health
                if h["status"] == "OK" and h["read"]
            }
        ),
        runId=os.getenv("GITHUB_RUN_ID", ""),
        trigger=os.getenv("GITHUB_EVENT_NAME", "manual-local"),
        attempt=stamp,
        success=stamp if ok else previous.get("success", ""),
        scans=(
            previous.get("scans", 0) + 1
            if previous.get("attempt", "")[:10] == today
            else 1
        ),
        unique=len(seen),
        duplicates=duplicates,
        read=sum(h["read"] for h in health),
        health=health,
        rows=list(rows.values()),
    )


def load(path, fallback):
    return json.loads(path.read_text()) if path.exists() else fallback


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def inspect(r):
    try:
        r = enrich(r)
        if not r:
            return None
        return links.verify(r)
    except Exception as exc:
        print(
            "Detail unavailable", r["company"], r["jid"], type(exc).__name__, flush=True
        )
        return None


def community():
    """Index the latest monthly public hiring thread separately from ATS roles."""
    base = "https://hn.algolia.com/api/v1/"
    data = get(base+"search_by_date?tags=story,author_whoishiring&hitsPerPage=12")
    hit = next(o for o in data["hits"] if o.get("author")=="whoishiring" and
               o.get("title", "").startswith("Ask HN: Who is hiring?") and str(o["objectID"]).isdigit())
    thread = get(base+"items/"+str(hit["objectID"]))
    if thread.get("author")!="whoishiring":
        raise ValueError("Wrong author")
    posts = []
    for comment in thread["children"]:
        raw = comment.get("text") or ""
        content = text(raw.replace("<p>", "\n"))
        if not content or not CITY.search(content) or not TECH.search(content):
            continue
        fields = [v.strip() for v in content.splitlines()[0].split("|")]
        if len(fields)<2 or not str(comment["id"]).isdigit():
            continue
        # No contact directory or external target URLs. Keep the source as evidence.
        content = re.sub(r"https?://\S+", "[see source]", content)
        if not all(1<=len(v)<115 and "@" not in v and "http" not in v for v in fields[:2]):
            continue
        posts.append(dict(company=fields[0],title=fields[1],summary=content[:4000],
            post=str(comment["id"]),date=comment["created_at"][:10]))
    return dict(thread=str(hit["objectID"]), scanned=len(thread["children"]),posts=posts)


def label(src):
    return src["company"]+" · "+src["adapter"]+src.get("track","")


def targets(previous, config):
    # Use public evidence only. Avoid hosts which reported rate limits or blocks.
    health = {h["name"]:h for h in previous.get("health",[])}
    recent = {j["company"] for j in previous.get("rows",[]) if j["state"]=="Active" and EARLY.search(j["title"])}
    def priority(s):
        h=health.get(label(s),{})
        detail=h.get("detail","").lower()
        if not s.get("enabled",True) or re.search("429|rate limit|403|forbidden",detail):
            return 9
        if h.get("status")=="Failed" or "partial" in detail or "ranked sample" in detail:
            return 0
        if s["adapter"]=="Workday" and s.get("board") in previous.get("cursors",{}) and previous["cursors"][s["board"]]>20:
            return 1
        if s["company"] in recent and s["adapter"] in ("Lever","Greenhouse","Ashby","Workable"):
            return 2
        return 9
    return sorted([s for s in config if priority(s)<9], key=priority)[:32]


def checkpoint(report, config, now, scheduled):
    if not scheduled:
        return "full"
    try:
        age=(now-dt.datetime.fromisoformat(report["success"])).total_seconds()/60
        complete=(report["success"]==report["attempt"] and report.get("runId","").isdigit()
            and report["success"][:10]==str(now.date()) and 0<=age<240
            and report.get("audit",{}).get("version")==2
            and {h["name"] for h in report["health"]}=={label(s) for s in config}
            and report["connected"]>=len(config)*0.55 and report["unique"]>0)
        if not complete:
            return "full"
        if report["audit"].get("parentRun"):
            return "skip"
        # A supply proxy only. No private application history or applicant data.
        early={j["company"] for j in report["rows"] if j["state"]=="Active" and j["verified"]
            and j["last"]==str(now.date()) and EARLY.search(j["title"]) and j["first"]==j["last"]}
        partial=any(h["status"]=="Failed" or h["detail"] for h in report["health"])
        return "targeted" if (len(early)<20 or partial) and targets(report,config) else "skip"
    except (KeyError, ValueError, TypeError, AttributeError):
        return "full"


def main():
    started = dt.datetime.now(IST)
    links.blocked.clear()
    meter.clear()
    config = load(ROOT / "sources.json", [])
    target = ROOT / "jobs.json"
    ledger = ROOT / "identities.json"
    index = load(ledger, {})
    previous = load(target, {})
    # Interleave shared providers. Workday tenants share a pacing budget.
    for i, src in enumerate(config):
        src["order"] = i
        src["cursor"] = previous.get("cursors",{}).get(src["board"],20)
    config.sort(key=lambda x: (x["adapter"] == "Workday", x["order"] % 17, x["order"]))
    targeted=os.getenv("SCAN_MODE")=="targeted"
    plan=targets(previous,config) if targeted else config
    if not plan:
        return 1
    print("Mode", "targeted" if targeted else "full", "boards",len(plan))
    # Start independent destination checks as soon as each board returns.
    # All workers share per-host pacing and stop on rate-limit responses.
    with (concurrent.futures.ThreadPoolExecutor(max_workers=6) as readers,
          concurrent.futures.ThreadPoolExecutor(max_workers=6) as checks):
        pending = [readers.submit(scan, src) for src in plan]
        futures = [
            (h, [checks.submit(inspect, r) for r in items])
            for done in concurrent.futures.as_completed(pending)
            for h, items in [done.result()]
        ]
        batches = []
        for h, fs in futures:
            items = [f.result() for f in fs if f.result()]
            if len(items) < len(fs):
                h["detail"] += (
                    " · " + str(len(fs) - len(items)) + " unavailable details"
                )
                if not items:
                    h["status"] = "Failed"
            h["count"] = len(items)
            batches.append((h, items))
    stamp = dt.datetime.now(IST).isoformat(timespec="seconds")
    retained=[]
    if targeted:
        if previous["success"][:10]!=stamp[:10]:
            return 1
        old={h["name"]:h for h in previous["health"]}
        updated={h["name"] for h,_ in batches if h["status"]=="OK"}
        # Keep earlier same-day checks on transient failures, including their timestamps.
        if not updated:
            print("No successful refresh, keeping published report")
            return 1
        batches=[(h,items) for h,items in batches if h["name"] in updated]
        batches.extend((h,[]) for name,h in old.items() if name not in updated)
        boards={(s["company"],s["adapter"],s["board"]) for s in plan if label(s) in updated}
        retained=[j.copy() for j in previous["rows"] if (j["company"],j["source"],j["board"]) not in boards]
    data = merge(previous, index, batches, stamp)
    if targeted:
        kept={j["id"]:j for j in retained}
        data["rows"]=[kept.get(j["id"],j) if j["state"]=="Unavailable" else j for j in data["rows"]]
    # Re-check previously discovered roles for failed boards, with today's
    # independent destination evidence required. Do not recycle old verification.
    failed = {h["name"].split(" · ")[0] for h, _ in batches if h["status"] == "Failed"}
    stale = [] if targeted else [r for r in data["rows"] if r["company"] in failed and r["state"] == "Unavailable" and
             (started.date()-dt.date.fromisoformat(r.get("boardLast",r["last"]))).days <= 3]
    recovered = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for row in pool.map(links.verify, sorted(stale,key=lambda r:rank(r["title"]))[:60]):
            if row["verified"]:
                row.update(state="Active",boardLast=row.get("boardLast",row["last"]),last=stamp[:10])
                recovered += 1
            elif row["verification"] == "Expired":
                row.update(state="Expired")
    try:
        data["community"] = previous.get("community") if targeted and previous.get("community") else community()
    except Exception as exc:
        print("Community unavailable", type(exc).__name__)
    data["unique"] = sum(j["last"]==stamp[:10] and j["state"]!="Unavailable" for j in data["rows"])
    end = dt.datetime.now(IST)
    data.update(success=end.isoformat(timespec="seconds"), attempt=end.isoformat(timespec="seconds"),
        audit=dict(version=2,parentRun=previous["runId"] if targeted else "",boardsAttempted=len(plan),
          refreshed=len(updated) if targeted else len([h for h,_ in batches if h["status"]=="OK"]),start=started.isoformat(timespec="seconds"),seconds=round((end-started).total_seconds()),
          configured=len(set(s["company"] for s in config)), attempted=len(set(s["company"] for s in plan if s.get("enabled",True))),
          sources=len(batches), failed=sum(h["status"]=="Failed" for h,_ in batches),
          requests=meter["requests"], retries=meter["retries"], bounded=meter["boundedBoards"],
          recovered=recovered, fallback=len(failed & {h["name"].split(" · ")[0] for h,_ in batches if h["status"]=="OK"}),
          expired=sum(r["state"]=="Expired" and r["last"]==stamp[:10] for r in data["rows"]),
          mode="Targeted refresh" if targeted else "Extended Sunday" if deep else "Daily"))
    print(json.dumps(data["audit"]))
    if (stamp[:10]!=end.date().isoformat() or data["connected"] < max(1,previous.get("connected",0)*0.55)
        or not data["unique"] or not any(j["state"]=="Active" and j["verified"] for j in data["rows"])
        or len(data["health"])!=len(config)):
        print("Coverage guard: retain last published checkpoint")
        return 1
    good = {h["name"] for h,_ in batches if h["status"]=="OK"}
    data["cursors"] = {s["board"]: (s["cursor"] if s["company"]+" · "+s["adapter"]+s.get("track","") in good
        else previous.get("cursors",{}).get(s["board"],20)) for s in config if s["adapter"]=="Workday"}
    write(ledger, index)
    write(target, data)
    print(
        "Connected:",
        data["connected"],
        "Unique:",
        data["unique"],
        "Duplicates:",
        data["duplicates"],
        "Last success:",
        data["success"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
