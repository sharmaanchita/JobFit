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

JobFit queries public feeds from Arbeitnow, RemoteOK, Remotive, and YC Work at a Startup. Add Google Programmable Search Engine credentials (`GOOGLE_CSE_API_KEY`, `GOOGLE_CSE_ID`) to include general Google web results; Google has no public Google for Jobs results API, so these results are discovery links and need manual date/eligibility verification. LinkedIn's official job APIs are restricted partner integrations; Indeed's old public job-search API is deprecated. Naukri and Internshala do not expose documented public job-search APIs for this use. These boards can be searched via links shown by the app, but automated collection requires their authorization or a licensed provider. Do not use session-cookie scraping or bypass access controls. No aggregator can promise every posting worldwide. Each collected result includes source, date when supplied, and application URL when available; broad web results will be labeled unverified.

## Privacy and security

Resume parsing and model calls happen on the machine running JobFit (Ollama at localhost by default). The PDF is not saved. Configure an HTTPS reverse proxy before exposing the app publicly. Add authentication and rate limiting before deployment; this starter is intended for a trusted, single-user environment. JobFit emails the extracted resume's address only after a successful search.

## Scheduled daily runs

This starter runs on upload. A daily scheduled search requires a persistent deployment, a resume/profile storage choice, and SMTP credentials; resume persistence is intentionally not implemented. For daily searches, provide an explicit profile text or opt into encrypted persistent resume storage before enabling a scheduler.
