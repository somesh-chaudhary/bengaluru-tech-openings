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
        self.assertIn("cron: '53 2 * * *'", workflow)
        for weekday in range(7):
            utc = dt.datetime(2027, 1, 3 + weekday, 2, 53, tzinfo=dt.timezone.utc)
            self.assertEqual(utc.astimezone(c.IST).strftime("%H:%M"), "08:23")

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


if __name__ == "__main__":
    unittest.main()
