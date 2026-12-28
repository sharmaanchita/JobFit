# JobFit

JobFit accepts a resume PDF in the browser, extracts its text in memory, analyzes it with a free local Ollama model, searches configured public job feeds, scores matches, and emails a report to the address found in the resume. Uploaded PDFs and extracted resume text are never written to disk or included in logs. Job results are kept only for the duration of a request.

## Run locally

Requirements: Python 3.11+, Ollama, and an Ollama model such as `qwen2.5:7b`.

```sh
ollama pull qwen2.5:7b
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app:app --reload
```

Open http://localhost:8000. Configure SMTP in `.env` to send results. The report is also shown in the browser. Do not commit `.env` or credentials.

## Sources and coverage

JobFit queries public feeds from Arbeitnow, Remotive, RemoteOK, Himalayas, Jobicy, We Work Remotely, and Startup Jobs. Internshala is available through the optional API.SH third-party connector (`APISH_API_KEY`); API.SH advertises 1,000 free credits/month, and JobFit uses two calls per run. Optional connectors also use Google Programmable Search credentials for unverified discovery leads, Startup Jobs API credentials for its richer feed, and a registered USAJOBS API key for US federal jobs. Configure these in `.env` using `.env.example`; no credentials are needed for the public RSS/JSON sources. Feeds can be delayed, capped, geographically narrow, or require attribution; their status and result count appear in the report.

This is a broad starter source set, not exhaustive global coverage. LinkedIn's official job APIs are restricted partner integrations; Indeed's old public job-search API is deprecated. Naukri and Internshala don't expose documented public job-search APIs for this use. Board collectors or licensed providers may extend coverage, subject to their terms. Google has no public Google for Jobs results API; Google CSE results are only discovery links and need manual date/eligibility verification. Company ATS feeds and accelerator portfolios (YC, Techstars, VC-backed companies) remain a separate expansion path. Never use session-cookie scraping or bypass access controls. Results include the source, date when supplied, and source-provided listing/application URL; verify destination before applying.

## Privacy and security

Resume parsing and model calls happen on the machine running JobFit (Ollama at localhost by default). The PDF is not saved. Configure an HTTPS reverse proxy before exposing the app publicly. Add authentication and rate limiting before deployment; this starter is intended for a trusted, single-user environment. JobFit emails the extracted resume's address when SMTP is configured and shows results even when email settings are absent or sending fails.

## Scheduled daily runs

This starter runs on upload. A daily scheduled search requires a persistent deployment, a resume/profile storage choice, and SMTP credentials; resume persistence is intentionally not implemented. For daily searches, provide an explicit profile text or opt into encrypted persistent resume storage before enabling a scheduler.
