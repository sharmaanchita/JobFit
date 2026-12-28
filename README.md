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

Open http://localhost:8000. Configure SMTP in `.env` to send results. The report is also shown in the browser. Do not commit `.env` or credentials. Local runs use Ollama; Vercel runs use OpenRouter when `OPENROUTER_API_KEY` is set.

## Deploy to Vercel Hobby

1. Import this GitHub repository into Vercel and deploy with the detected Python/FastAPI settings (no custom build command or output directory).
2. In Vercel Project Settings → Environment Variables, add `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` (start with `qwen/qwen3-4b:free` and confirm it remains available in OpenRouter), `APISH_API_KEY`, and `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`. Add optional Google/USAJOBS/Startup Jobs variables only if using those sources.
3. Redeploy after adding variables. Upload selectable-text PDFs up to 4 MB. Vercel Hobby allows functions up to 300 seconds; if source APIs or model calls exceed that, the request can time out.

Vercel Hobby is free within its usage limits. OpenRouter's free models have provider/model-dependent availability and rate limits; this is not a guaranteed production SLA. Resume text is sent from the Vercel function to the selected OpenRouter model provider. JobFit does not save the PDF, but third-party model processing is subject to that provider's privacy terms. Review OpenRouter provider privacy/routing settings (including zero-data-retention routing where offered) before using a real resume. SMTP delivery also depends on the mail provider's free tier and limits.

## Sources and coverage

JobFit queries public feeds from Arbeitnow, Remotive, RemoteOK, Himalayas, Jobicy, We Work Remotely, and Startup Jobs. Internshala uses the API.SH third-party connector (`APISH_API_KEY`); API.SH currently advertises 1,000 free credits/month and JobFit makes two calls per run. The source is required for full configured coverage but is reported blocked when the key is absent. Optional connectors also use Google Programmable Search credentials for unverified discovery leads, Startup Jobs API credentials for its richer feed, and a registered USAJOBS API key for US federal jobs. Configure these in `.env` or Vercel environment variables. Feeds can be delayed, capped, geographically narrow, or require attribution; their status and result count appear in the report.

This is a broad starter source set, not exhaustive global coverage. LinkedIn's official job APIs are restricted partner integrations; Indeed's old public job-search API is deprecated. Naukri and Internshala don't expose documented public job-search APIs for this use. Board collectors or licensed providers may extend coverage, subject to their terms. Google has no public Google for Jobs results API; Google CSE results are only discovery links and need manual date/eligibility verification. Company ATS feeds and accelerator portfolios (YC, Techstars, VC-backed companies) remain a separate expansion path. Never use session-cookie scraping or bypass access controls. Results include the source, date when supplied, and source-provided listing/application URL; verify destination before applying.

## Privacy and security

The PDF is held in memory and not saved. Local resume analysis uses Ollama; Vercel uses OpenRouter if configured. Add authentication and rate limiting before exposing this upload endpoint publicly; it is currently a single-user starter and should not be shared as a public service without those controls. JobFit emails the extracted resume's address when SMTP is configured and shows results even when email settings are absent or sending fails.

## Scheduled daily runs

This starter runs on upload. A daily scheduled search requires a persistent deployment, a resume/profile storage choice, and SMTP credentials; resume persistence is intentionally not implemented. For daily searches, provide an explicit profile text or opt into encrypted persistent resume storage before enabling a scheduler.
