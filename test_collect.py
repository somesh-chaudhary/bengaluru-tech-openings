import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import collect as c
import urllib.error


class Pipeline(unittest.TestCase):
    stamp = "2027-01-03T08:23:00+05:30"
    source = {"company": "Fixture", "board": "sample", "adapter": "Lever"}

    def listing(self, adapter="Lever", req=""):
        return c.job(
            dict(self.source, adapter=adapter),
            "1",
            "Software Engineer",
            "Bengaluru",
            "https://example.org/" + adapter,
            "The sample listing requires software development skills testing analytical thinking coding architecture backend systems automation validation lifecycle collaboration",
            req=req,
        )

    def test_429_pauses_employer_for_this_run(self):
        host = "example.org"
        url = "https://" + host + "/jobs"
        self.addCleanup(c.links.blocked.discard, host)
        with patch.object(c.request, "urlopen", side_effect=urllib.error.HTTPError(url, 429, "limited", {}, None)) as call:
            with self.assertRaises(urllib.error.HTTPError):
                c.get(url)
            with self.assertRaises(ValueError):
                c.get(url)
            self.assertEqual(call.call_count, 1)

    def test_prior_closure_survives_ambiguous_result(self):
        index = {}
        ok = dict(name="One", status="OK", read=1)
        def run(old, result):
            r = dict(self.listing(), verification=result, verified=result=="Verified", checkedAt=self.stamp)
            return c.merge(old, index, [(ok,[r])], self.stamp)
        a = run({}, "Expired")
        b = run(a, "Unconfirmed")
        self.assertEqual(b["rows"][0]["state"], "Expired")
        self.assertEqual(run(b,"Verified")["rows"][0]["state"], "Active")

    def test_sources(self):
        self.assertTrue(c.suitable("Junior Java Developer", "Chennai, Bengaluru"))
        self.assertFalse(c.suitable("Senior Java Developer", "Bangalore"))
        self.assertFalse(c.suitable("Junior Java Developer", "Pune"))
        self.assertTrue(c.suitable("Embedded Engineer", "Whitefield"))
        self.assertFalse(c.suitable("Recruiter", "Bengaluru"))
        self.assertEqual(
            c.canonical("https://example.org/jobs/1/?utm_medium=mail&job=4#form"),
            "https://example.org/jobs/1?job=4",
        )

    def test_ashby_adapter(self):
        with patch.object(
            c,
            "get",
            return_value={
                "jobs": [
                    dict(
                        title="Embedded Engineering Intern",
                        location="Bangalore",
                        jobUrl="https://example.org/123",
                        descriptionPlain="Sample",
                        compensation={},
                    )
                ]
            },
        ):
            self.assertEqual(
                list(c.ashby(dict(self.source, adapter="Ashby")))[0]["jid"], "123"
            )

    def test_duplicates(self):
        ledger = {}
        a = c.key_for(self.listing(), ledger)
        self.assertEqual(c.key_for(self.listing("Ashby"), ledger), a)
        self.assertEqual(c.key_for(self.listing(req="A7"), ledger), a)
        self.assertNotEqual(c.key_for(self.listing(req="A8"), ledger), a)

    def test_schedule_and_failure(self):
        ledger = {}
        ok = dict(name="One", status="OK", read=2)
        sunday = c.merge(
            {}, ledger, [(ok, [self.listing(), self.listing("Ashby")])], self.stamp
        )
        self.assertEqual(sunday["duplicates"], 1)
        failed = c.merge(
            sunday,
            ledger,
            [(dict(name="One", status="Failed", read=0), [])],
            self.stamp.replace("03T", "04T"),
        )
        self.assertEqual(sunday["rows"], failed["rows"])
        self.assertEqual(failed["success"], sunday["success"])
        retry = c.merge(
            failed, ledger, [(ok, [self.listing()])], self.stamp.replace("03T", "05T")
        )
        self.assertEqual(retry["rows"][0]["first"], "2027-01-03")
        workflow = (c.ROOT / ".github/workflows/discover.yml").read_text()
        self.assertIn("cron: '13 2 * * *'", workflow)
        for weekday in range(7):
            utc = dt.datetime(2027, 1, 3 + weekday, 2, 13, tzinfo=dt.timezone.utc)
            self.assertEqual(utc.astimezone(c.IST).strftime("%H:%M"), "07:43")

    def test_no_sensitive_files(self):
        for name in (
            "jobs.json",
            "identities.json",
            "sources.json",
            "collect.py",
            ".github/workflows/discover.yml",
        ):
            p = c.ROOT / name
            if p.exists():
                self.assertNotRegex(
                    p.read_text(),
                    r"(?i)(?:profile|resume)\.ts|journal\.csv|moods|[a-z0-9._-]+@gmail\.com",
                )




class DestinationTests(unittest.TestCase):
    def test_roles_not_domain_only(self):
        j = {"title":"Java Engineer","source":"Lever","url":"https://jobs.lever.co/example/job123/apply","jid":"job123"}
        def result(text,url=j['url']):
            return c.links.classify(j,url,text)[0]
        page='<title>Java Engineer</title><form id="application"></form>'
        self.assertEqual(result(page),"Verified")
        self.assertEqual(result(page,'https://example.org/careers'),"Generic")
        self.assertEqual(result("<title>Open Roles</title>"),"Generic")
        self.assertEqual(result("<title>Access denied</title>"),"Unconfirmed")
        self.assertEqual(result("<h1>Java Engineer</h1>"),"Unconfirmed")
        self.assertEqual(result("This job ad has expired"),"Expired")
        self.assertEqual(result(page.replace("Java","Python")),"Unconfirmed")

    def test_blocked_is_not_expired(self):
        j={"title":"Graduate","url":"https://example.org/123","expires":"","verified":True}
        with patch.object(c.links,'safe',side_effect=urllib.error.HTTPError(j["url"],403,"denied",{},None)):
            c.links.verify(j)
        self.assertEqual(j["verification"],"Unconfirmed")
        self.assertFalse(j["verified"])

    def test_new_grad_ranking_and_coverage(self):
        for title in ["Graduate Engineer Trainee","Software Engineer I","Embedded Systems Intern","Associate Software Engineer","2027 Graduate Analyst","AI Research Intern"]:
            self.assertTrue(c.suitable(title,"Bengaluru"))
            self.assertEqual(c.rank(title),0)
        sources=json.loads((c.ROOT/"sources.json").read_text())
        self.assertTrue(all(r["adapter"] in c.ADAPTERS for r in sources))
        self.assertGreaterEqual(len(set(r["company"] for r in sources)),200)


if __name__ == "__main__":
    unittest.main()

class Reliability(unittest.TestCase):
    def test_retry_and_pagination(self):
        from unittest.mock import MagicMock
        answer=MagicMock()
        answer.__enter__.return_value.read.return_value='{"ok":true}'
        with patch.object(c.request,"urlopen",side_effect=[TimeoutError(),answer]) as fetch,patch.object(c.time,"sleep"):
            self.assertTrue(c.get("https://example.org/job")["ok"])
            self.assertEqual(fetch.call_count,2)
        with patch.object(c,"get",side_effect=[{"content":[{"id":1}],"totalFound":200},{"content":[],"totalFound":200},{"content":[],"totalFound":0}]) as get:
            with self.assertRaises(KeyError):
                list(c.smart({"board":"test"}))
            self.assertIn("offset=100",get.call_args_list[1].args[0])
    def test_board_cursor(self):
        src={"board":"test.wd1.careers","query":"Bangalore","cursor":80}
        with patch.object(c,"deep",False),patch.object(c,"get",return_value={"jobPostings":[{}],"total":1000}) as get:
            list(c.workday(src))
            self.assertEqual([call.args[1]["offset"] for call in get.call_args_list[:3]],[0,80,100])
            self.assertEqual(src["cursor"],140)
    def test_community(self):
        post=dict(id=42,text="Company | Backend Developer | Bengaluru<p>Apply to jobs@example.org",created_at="2027-01-01")
        with patch.object(c,"get",side_effect=[dict(hits=[dict(author="whoishiring",title="Ask HN: Who is hiring?",objectID=1)]),dict(author="whoishiring",children=[post])]):
            res=c.community()
            self.assertEqual(len(res["posts"]),1)
            self.assertNotIn("@",res["posts"][0]["summary"])

class Scheduled(unittest.TestCase):
    def test_partial(self):
        now=dt.datetime.now(c.IST)
        s=dict(company="Test",board="t",adapter="Lever")
        r=dict(success=now.isoformat(),attempt=now.isoformat(),runId="12",audit=dict(version=2),connected=1,unique=1,
               health=[dict(name=c.label(s),status="OK",detail="")],rows=[dict(company="Test",state="Active",title="Intern",verified=True,last=str(now.date()),first=str(now.date()))])
        self.assertEqual(c.checkpoint(r,[s],now,True),"targeted")
        r["audit"]["parentRun"]="11"
        self.assertEqual(c.checkpoint(r,[s],now,True),"skip")
        self.assertEqual(c.checkpoint(r,[s],now,False),"full")
        self.assertEqual(c.checkpoint(r,[s],now+dt.timedelta(hours=5),True),"full")
        r["health"]=[]
        self.assertEqual(c.checkpoint(r,[s],now,True),"full")
