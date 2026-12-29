# Bengaluru tech openings

This public feed collects vacancies from employer recruitment boards. It has no applicant accounts, application tracking or résumé inputs.

- [Latest public report](jobs.json) and [configured sources](sources.json)
- [Workflow and execution history](../../actions/workflows/discover.yml)
- GitHub Actions is configured at 00:47 UTC (06:17 India time) with a fallback at 02:13 UTC (07:43 India time) every day including Sunday. The early start allows time for queueing and verification before 09:00. Execution and CDN propagation can be delayed. For an extra scan use **Actions → Bengaluru job discovery → Run workflow** on main. Changes to the scanner, verification, board configuration or run.txt also trigger a scan.
- A standard GitHub-hosted public repository runner uses Python 3.11+ and the built-in repository token to commit only jobs.json and identities.json. No API key, private repository, paid runner or external service subscription is needed. Keep Actions enabled and allow the workflow to push to main. GitHub may disable schedules on public repositories after 60 days without repository activity.

## How to read the output

The run ID links a report to a GitHub Actions execution. Times use ISO 8601 offsets. The success timestamp records the end of collection after the coverage guard passes. Always check the connected count and health list for partial failures. An empty board, a failed board, or a board whose selected details all failed contributes zero to connected. Multiple boards from one company count once. A responding employer can have zero applicable jobs.

The read count includes raw board results outside the target location or seniority range. The unique count covers deduplicated candidates checked on that run, including potentially ineligible roles. Use state, verification and checkedAt before considering a destination. The first and last dates describe observations. Only posted describes the source's publication date when supplied. An unavailable row can remain in the file for 35 days after it disappears. The identity ledger retains identifiers, URLs and word fingerprints to recognize returning vacancies.

## Coverage and limits

Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday and Amazon Jobs supply publicly accessible vacancy data. This is a sample. Workday refreshes the first page and rotates up to three further city pages using persisted offsets, with five campus queries for large boards and deeper Sunday discovery. SmartRecruiters checks both city spellings. Amazon searches include internships and graduate roles. Up to 40 candidates per board (65 on Sundays, up to 110 for early-career titles) proceed to detail and destination checks, with early-career titles prioritized. Global watch boards can have no India presence. Boards marked India watch had hiring in India at discovery and may have no Bengaluru openings. Only Bengaluru candidates proceed to application checks. Queries are paced. A rate limit stops further requests to that host for the run. There is no authenticated crawling, challenge solving, or application submission.

Verified means an HTTP page check matched the role title with a role-specific application destination or action. Workday also requires an explicit positive application flag. Redirects to a careers index, clear closures and passed deadlines are distinguished from blocked, ambiguous or script-dependent pages. Verification cannot guarantee that a form will submit or a vacancy will remain open.

## Run locally

From this directory with Python 3.11 or later, use the following commands.

```sh
python3 -m unittest -q
python3 -u collect.py
```

A scan writes the two public JSON files in this folder. Keep personal files, credentials, browser storage and private application records out of this repository.

Community results come from the current public Hacker News Who is hiring thread via the Algolia API. These are unconfirmed leads, excluded from ATS connection and vacancy counts. The audit block counts board API requests and retries, excluding destination page requests. Failed or badly degraded scans fail in Actions and retain the previous publication.

Daily checkpoints read the committed report on main. The second trigger can refresh up to 32 prioritized boards if there are fewer than 20 new verified early-career employers or search gaps. This is a public supply estimate only. A targeted report combines checks from the same day and preserves previous timestamps on untouched roles. Audit attempted and refreshed counts refer to this invocation. An older, incomplete or missing report triggers a full scan. A recent completed refresh can skip. No schedule guarantees a publication time.
