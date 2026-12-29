import asyncio
import html
import json
import os
import re
import smtplib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from pypdf import PdfReader

load_dotenv()
app = FastAPI(title="JobFit", description="Private resume-to-job matching")
# Vercel Functions' standard request-body ceiling is 4.5 MB; leave room for
# multipart boundaries and headers.
MAX_PDF_BYTES = 4 * 1024 * 1024

PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>JobFit</title><style>body{font:16px system-ui;max-width:900px;margin:6vh auto;padding:0 22px;color:#172033}h1{font-size:2.5rem}form,article{padding:22px;border:1px solid #d9deea;border-radius:14px;margin:14px 0}button{background:#315bea;color:white;border:0;border-radius:8px;padding:12px 18px;font:inherit;cursor:pointer}input{margin:16px 0}small,.muted{color:#596579}#out{margin-top:24px}a{color:#315bea}.sources{font-size:.9rem}</style></head><body><h1>JobFit</h1><p>Upload a resume PDF to find relevant remote and visa-sponsored roles in today’s listings.</p><form id=f><input type=file name=resume accept='application/pdf' required><br><button>Analyze resume and search</button><p><small>The PDF is processed in memory and discarded after this request.</small></p></form><section id=out></section><script>f.onsubmit=async e=>{e.preventDefault();out.textContent='Analyzing resume and searching all configured sources…';try{let r=await fetch('/api/match',{method:'POST',body:new FormData(f)});let d=await r.json();if(!r.ok)throw Error(d.detail||'Request failed');out.innerHTML=d.html}catch(x){out.textContent=x.message}}</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
async def home():
    return PAGE


def text_value(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(x) for x in value)
    return str(value or "")


def normalize(x: dict[str, Any], source: str) -> dict[str, Any]:
    company = x.get("company") or x.get("company_name") or x.get("companyName") or x.get("hiringOrganization") or "Unknown"
    if isinstance(company, dict):
        company = company.get("name", "Unknown")
    title = x.get("position") or x.get("title") or x.get("job_title") or x.get("name") or "Role"
    url = x.get("applicationLink") or x.get("application_url") or x.get("apply_url") or x.get("url") or x.get("absolute_url") or x.get("job_url") or ""
    date = x.get("date") or x.get("publication_date") or x.get("created_at") or x.get("published_at") or x.get("pubDate") or x.get("date_posted") or ""
    if date:
        try:
            date = parsedate_to_datetime(date).date().isoformat() if "," in date else str(date)[:10]
        except (ValueError, TypeError):
            date = str(date)[:10]
    location = text_value(x.get("location") or x.get("locations") or x.get("locationRestrictions") or x.get("region") or "")
    desc = re.sub(r"<[^>]*>", " ", text_value(x.get("description") or x.get("excerpt") or x.get("snippet")))
    remote = bool(x.get("remote", False) or x.get("is_remote", False) or x.get("isRemote", False)) or bool(re.search(r"remote|work from anywhere|worldwide", location, re.I))
    visa = bool(re.search(r"visa sponsor(?:ship)?|sponsor(?:ship)? .*visa|work permit sponsorship", desc, re.I))
    return {"company": str(company), "title": str(title), "url": str(url), "date": date, "location": location or ("Remote" if remote else "Unspecified"), "description": desc[:5000], "source": source, "remote": remote, "visa": visa}


async def fetch_sources(client: httpx.AsyncClient) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    jobs: list[dict[str, Any]] = []
    health: list[dict[str, Any]] = []

    async def json_source(name: str, url: str, headers: dict[str, str] | None = None, params: dict[str, Any] | None = None, data_key: str | None = None, item_skip: int = 0):
        try:
            r = await client.get(url, headers=headers, params=params, timeout=25, follow_redirects=True)
            r.raise_for_status()
            data = r.json()
            rows = data if isinstance(data, list) else data.get(data_key or "jobs", data.get("data", []))
            rows = rows[item_skip:] if isinstance(rows, list) else []
            mapped = [normalize(x, name) for x in rows if isinstance(x, dict)]
            mapped = [x for x in mapped if x["url"]]
            jobs.extend(mapped)
            health.append({"source": name, "status": "ok", "count": len(mapped), "detail": "public feed; may be capped or delayed"})
        except Exception as e:
            health.append({"source": name, "status": "failed", "count": 0, "detail": type(e).__name__})

    async def rss_source(name: str, url: str):
        try:
            r = await client.get(url, timeout=25, follow_redirects=True)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            rows = []
            for item in root.findall(".//item"):
                rows.append(normalize({"title": item.findtext("title"), "url": item.findtext("link"), "description": item.findtext("description"), "pubDate": item.findtext("pubDate"), "location": item.findtext("region") or "Remote"}, name))
            jobs.extend(rows)
            health.append({"source": name, "status": "ok", "count": len(rows), "detail": "RSS feed; bounded recent window"})
        except Exception as e:
            health.append({"source": name, "status": "failed", "count": 0, "detail": type(e).__name__})

    tasks = [
        json_source("Arbeitnow", "https://www.arbeitnow.com/api/job-board-api", data_key="data"),
        json_source("Remotive", "https://remotive.com/api/remote-jobs", data_key="jobs"),
        json_source("RemoteOK", "https://remoteok.com/api", item_skip=1),
        json_source("Himalayas", "https://himalayas.app/jobs/api", params={"limit": 100, "offset": 0}, data_key="jobs"),
        json_source("Jobicy", "https://jobicy.com/api/v2/remote-jobs", params={"count": 50}, data_key="jobs"),
        rss_source("We Work Remotely", "https://weworkremotely.com/remote-jobs.rss"),
        rss_source("Startup Jobs", "https://startup.jobs/feeds/jobs?workplace=remote"),
    ]

    # Internshala has no public official listings API. API.SH offers a
    # third-party search API with a free monthly credit allowance.
    apish_key = os.getenv("APISH_API_KEY")
    if apish_key:
        async def internshala_search():
            collected = []
            try:
                for job_type in ("jobs", "internships"):
                    r = await client.get("https://api.api.sh/internshala/v1/search", headers={"x-api-key": apish_key}, params={"query": "remote", "type": job_type, "work_from_home": "true", "page": 1}, timeout=25)
                    r.raise_for_status()
                    rows = r.json().get("results", [])
                    collected.extend(normalize({"title": x.get("title"), "company": x.get("company"), "url": x.get("url"), "date": x.get("posted"), "location": x.get("location_text", "Work from home"), "description": x.get("snippet", "") + " " + text_value(x.get("skills")), "remote": True}, "Internshala") for x in rows if isinstance(x, dict))
                jobs.extend(collected)
                health.append({"source": "Internshala", "status": "ok", "count": len(collected), "detail": "API.SH public-data connector; 2 calls per run, free allowance is limited"})
            except Exception as e:
                health.append({"source": "Internshala", "status": "failed", "count": len(collected), "detail": type(e).__name__})
        tasks.append(internshala_search())
    else:
        health.append({"source": "Internshala", "status": "required_but_blocked", "count": 0, "detail": "Internshala is a required source; configure APISH_API_KEY (API.SH currently advertises 1,000 free credits/month)"})

    # Startup Jobs API can return richer records; RSS is used without credentials.
    sj_key = os.getenv("STARTUP_JOBS_API_KEY")
    if sj_key:
        tasks.append(json_source("Startup Jobs API", "https://api.startup.jobs/v1/jobs", headers={"Authorization": f"Bearer {sj_key}"}, params={"workplace_type": "remote", "limit": 100}, data_key="jobs"))

    # USAJOBS requires a registered API key and user-agent email.
    usajobs_key, usajobs_email = os.getenv("USAJOBS_API_KEY"), os.getenv("USAJOBS_USER_AGENT_EMAIL")
    if usajobs_key and usajobs_email:
        tasks.append(json_source("USAJOBS", "https://data.usajobs.gov/api/search", headers={"Host": "data.usajobs.gov", "User-Agent": usajobs_email, "Authorization-Key": usajobs_key}, params={"ResultsPerPage": 500, "DatePosted": 1}, data_key="SearchResultItems"))
    else:
        health.append({"source": "USAJOBS", "status": "not_configured", "count": 0, "detail": "requires a free registered API key"})

    key, cx = os.getenv("GOOGLE_CSE_API_KEY"), os.getenv("GOOGLE_CSE_ID")
    if key and cx:
        async def google_search(q: str):
            try:
                r = await client.get("https://www.googleapis.com/customsearch/v1", params={"key": key, "cx": cx, "q": q, "dateRestrict": "d1", "num": 10}, timeout=20)
                r.raise_for_status()
                return r.json().get("items", [])
            except Exception:
                return []
        qlist = [f'site:{domain} remote jobs' for domain in ("linkedin.com/jobs", "indeed.com/viewjob", "naukri.com/job-listings", "internshala.com/jobs", "workatastartup.com", "wellfound.com/jobs", "jobs.techstars.com")]
        groups = await asyncio.gather(*(google_search(q) for q in qlist))
        n = 0
        for group in groups:
            for item in group:
                j = normalize({"title": item.get("title"), "url": item.get("link"), "snippet": item.get("snippet"), "location": "Unverified"}, "Google web discovery")
                j.update({"company": "Verify on listing", "unverified": True})
                jobs.append(j); n += 1
        health.append({"source": "Google web discovery", "status": "ok", "count": n, "detail": "ranked discovery only; freshness and eligibility unverified"})
    else:
        health.append({"source": "Google web discovery", "status": "not_configured", "count": 0, "detail": "requires Programmable Search credentials"})

    await asyncio.gather(*tasks)
    return jobs, health


async def analyze_resume(text: str) -> dict[str, Any]:
    prompt = "Extract candidate details and job search criteria from resume text. Return JSON with email, region, skills (array), experience_summary, target_roles (array), seniority, and search_terms (array). Never invent facts. Resume:\n" + text[:18000]
    hosted_key = os.getenv("OPENROUTER_API_KEY")
    if hosted_key:
        model = os.getenv("OPENROUTER_MODEL", "qwen/qwen3-4b:free")
        schema = {"type": "object", "properties": {"email": {"type": "string"}, "region": {"type": "string"}, "skills": {"type": "array", "items": {"type": "string"}}, "experience_summary": {"type": "string"}, "target_roles": {"type": "array", "items": {"type": "string"}}, "seniority": {"type": "string"}, "search_terms": {"type": "array", "items": {"type": "string"}}}, "required": ["email", "region", "skills", "experience_summary", "target_roles", "seniority", "search_terms"], "additionalProperties": False}
        async with httpx.AsyncClient() as c:
            try:
                r = await c.post("https://openrouter.ai/api/v1/chat/completions", headers={"Authorization": f"Bearer {hosted_key}", "Content-Type": "application/json", "HTTP-Referer": os.getenv("APP_URL", "https://jobfit.vercel.app"), "X-Title": "JobFit"}, json={"model": model, "messages": [{"role": "user", "content": prompt}], "response_format": {"type": "json_schema", "json_schema": {"name": "resume_profile", "strict": True, "schema": schema}}, "max_tokens": 1200}, timeout=90)
                if r.is_error:
                    try:
                        detail = r.json().get("error", {}).get("message", "")
                    except (ValueError, AttributeError):
                        detail = ""
                    detail = re.sub(r"[\\r\\n]+", " ", str(detail))[:240]
                    raise HTTPException(r.status_code, f"OpenRouter rejected the request ({r.status_code}): {detail or 'check API key, model availability, and quota'}")
                return json.loads(r.json()["choices"][0]["message"]["content"])
            except HTTPException:
                raise
            except Exception as e:
                raise HTTPException(503, f"Hosted model request failed ({type(e).__name__}); check network access and OpenRouter availability.")
    if os.getenv("VERCEL"):
        raise HTTPException(503, "Set OPENROUTER_API_KEY and OPENROUTER_MODEL in Vercel project environment variables.")
    url = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/") + "/api/generate"
    async with httpx.AsyncClient() as c:
        try:
            r = await c.post(url, json={"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), "prompt": prompt, "format": "json", "stream": False}, timeout=120)
            r.raise_for_status()
            return json.loads(r.json()["response"])
        except Exception as e:
            raise HTTPException(503, f"Local Ollama model unavailable or returned invalid JSON: {type(e).__name__}")


def send_report(email: str, report: str, today: str, count: int) -> str:
    required = ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"]
    if not all(os.getenv(k) for k in required):
        return "Email not sent: SMTP is not configured."
    msg = EmailMessage()
    msg["Subject"] = f"JobFit: {count} matches for {today}"
    msg["From"] = os.environ["SMTP_FROM"]
    msg["To"] = email
    msg.set_content(report)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=20) as server:
        server.starttls(); server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"]); server.send_message(msg)
    return f"Email sent to {email}."


@app.post("/api/match")
async def match(resume: UploadFile = File(...)):
    if resume.content_type != "application/pdf":
        raise HTTPException(400, "Upload a PDF resume.")
    raw = await resume.read(MAX_PDF_BYTES + 1)
    if len(raw) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF exceeds 4 MB for this Vercel deployment.")
    try:
        from io import BytesIO
        text = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(raw)).pages)
    except Exception:
        raise HTTPException(400, "Could not read this PDF.")
    if not text.strip():
        raise HTTPException(400, "No selectable text found; OCR is not available in this starter.")
    profile = await analyze_resume(text)
    email = profile.get("email", "")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Could not confidently find an email address in the resume.")
    async with httpx.AsyncClient(headers={"User-Agent": "JobFit/1.0 (personal job search)"}) as client:
        jobs, health = await fetch_sources(client)
    today = datetime.now(timezone.utc).date().isoformat()
    terms = [str(x).lower() for x in (profile.get("search_terms", []) + profile.get("skills", []) + profile.get("target_roles", []))]
    selected = []
    seen = set()
    for j in jobs:
        blob = (j["title"] + " " + j["description"] + " " + j["location"]).lower()
        score = sum(1 for term in terms if term and term in blob)
        eligible = j["remote"] or j["visa"]
        current = j["date"][:10] == today
        # Search discovery is explicitly a lead and must be verified by the user.
        if j.get("unverified") and score or current and eligible and score:
            key = j["url"].split("?")[0].rstrip("/").lower()
            if key and key not in seen:
                seen.add(key); j["score"] = score; selected.append(j)
    selected.sort(key=lambda x: x["score"], reverse=True)
    lines = [f"JobFit results for {today} UTC", f"Candidate roles: {', '.join(profile.get('target_roles', []))}", "", "MATCHES / DISCOVERY LEADS"]
    lines += [f"{j['company']} — {j['title']} | {j['source']} | {j['date'] or 'posting date unverified'} | {j['location']} | fit signals {j['score']}\n{j['url']}" for j in selected]
    lines += ["", "SOURCE COVERAGE"]
    lines += [f"{h['source']}: {h['status']} ({h['count']}) — {h['detail']}" for h in health]
    report = "\n".join(lines)
    try:
        email_status = send_report(email, report, today, len(selected))
    except Exception as e:
        email_status = f"Email failed: {type(e).__name__}. Results are shown below."
    cards = "".join(f"<article><h3>{html.escape(j['title'])} · {html.escape(j['company'])}</h3><p>{html.escape(j['source'])} · {html.escape(j['date'] or 'date unverified')} · {html.escape(j['location'])} · fit signals: {j['score']}{' · verify freshness and eligibility' if j.get('unverified') else ''}</p><a href='{html.escape(j['url'], quote=True)}' target='_blank' rel='noopener'>Open listing/application</a></article>" for j in selected)
    health_html = "".join(f"<li>{html.escape(h['source'])}: {html.escape(h['status'])} ({h['count']}) — {html.escape(h['detail'])}</li>" for h in health)
    out = f"<h2>{len(selected)} matches / leads found for {today} UTC</h2><p>{html.escape(email_status)}</p><h3>Source coverage</h3><ul class=sources>{health_html}</ul><h3>Results</h3>{cards or '<p>No matching listings found.</p>'}"
    return {"html": out, "count": len(selected), "sources": health}
