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

JobFit queries public feeds from Arbeitnow, RemoteOK, Remotive, and the YC Work at a Startup public jobs endpoint. These provide useful global/remote coverage. Other sites named in the request (LinkedIn, Indeed, Naukri, Internshala) restrict automated access or require approved APIs and credentials. Add only documented, authorized integrations; scraping can be incomplete, violate terms, and return stale postings. No aggregator can promise every posting worldwide. Each result includes its source, posted date when supplied, and direct application URL when available; the app filters to postings dated today in UTC, remote roles, and visa sponsorship roles.

## Privacy and security

Resume parsing and model calls happen on the machine running JobFit (Ollama at localhost by default). The PDF is not saved. Configure an HTTPS reverse proxy before exposing the app publicly. Add authentication and rate limiting before deployment; this starter is intended for a trusted, single-user environment. JobFit emails the extracted resume's address only after a successful search.

## Scheduled daily runs

This starter runs on upload. A daily scheduled search requires a persistent deployment, a resume/profile storage choice, and SMTP credentials; resume persistence is intentionally not implemented. For daily searches, provide an explicit profile text or opt into encrypted persistent resume storage before enabling a scheduler.
