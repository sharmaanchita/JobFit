import asyncio
import json
import os
import re
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from pypdf import PdfReader

load_dotenv()
app = FastAPI(title="JobFit", description="Private resume-to-job matching")
MAX_PDF_BYTES = 12 * 1024 * 1024

PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>JobFit</title><style>body{font:16px system-ui;max-width:820px;margin:8vh auto;padding:0 22px;color:#172033}h1{font-size:2.5rem}form,article{padding:24px;border:1px solid #d9deea;border-radius:14px}button{background:#315bea;color:white;border:0;border-radius:8px;padding:12px 18px;font:inherit;cursor:pointer}input{margin:16px 0}small{color:#596579}#out{margin-top:24px}a{color:#315bea}</style></head><body><h1>JobFit</h1><p>Upload a resume PDF to find today’s remote and visa-sponsored matches.</p><form id=f><input type=file name=resume accept='application/pdf' required><br><button>Analyze resume and find jobs</button><p><small>The PDF is processed in memory and discarded after this request.</small></p></form><section id=out></section><script>f.onsubmit=async e=>{e.preventDefault();out.textContent='Analyzing resume and searching sources…';try{let r=await fetch('/api/match',{method:'POST',body:new FormData(f)});let d=await r.json();if(!r.ok)throw Error(d.detail||'Request failed');out.innerHTML=d.html}catch(x){out.textContent=x.message}}</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
async def home():
    return PAGE


async def fetch_sources(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    async def get(url: str, source: str, mapper):
        try:
            resp = await client.get(url, timeout=18, follow_redirects=True)
            resp.raise_for_status()
            data = resp.json()
            return [mapper(x) for x in (data if isinstance(data, list) else data.get("jobs", data.get("data", []))) if isinstance(x, dict)]
        except Exception:
            return []

    def standard(x, src):
        return {"company": x.get("company") or x.get("company_name") or "Unknown", "title": x.get("position") or x.get("title") or "Role", "url": x.get("url") or x.get("apply_url") or x.get("absolute_url") or "", "date": (x.get("date") or x.get("publication_date") or x.get("created_at") or "")[:10], "location": x.get("location") or (", ".join(x.get("locations", [])) if isinstance(x.get("locations"), list) else "Remote"), "description": re.sub("<[^>]*>", " ", x.get("description") or "")[:2500], "source": src, "remote": bool(x.get("remote", False)) or "remote" in str(x.get("location", "")).lower(), "visa": bool(re.search(r"visa sponsor|sponsorship|work permit", x.get("description", ""), re.I))}

    configs = [("https://www.arbeitnow.com/api/job-board-api", "Arbeitnow"), ("https://remotive.com/api/remote-jobs", "Remotive"), ("https://remoteok.com/api", "RemoteOK"), ("https://www.workatastartup.com/api/job_listings", "YC Work at a Startup")]
    results = await asyncio.gather(*(get(url, src, lambda x, s=src: standard(x, s)) for url, src in configs))
    jobs = [job for group in results for job in group]
    # Google CSE is a general web index, not a Google for Jobs API. Preserve
    # results as discovery leads and never imply their date/remote claims were verified.
    key, cx = os.getenv("GOOGLE_CSE_API_KEY"), os.getenv("GOOGLE_CSE_ID")
    if key and cx:
        terms = ["remote jobs posted today", "visa sponsorship jobs posted today"]
        site_queries = [f'site:{domain} {q}' for domain in ("linkedin.com/jobs", "indeed.com/viewjob", "naukri.com/job-listings", "internshala.com/jobs", "workatastartup.com") for q in terms]
        async def google_search(q):
            try:
                r = await client.get("https://www.googleapis.com/customsearch/v1", params={"key": key, "cx": cx, "q": q, "dateRestrict": "d1", "num": 10}, timeout=15)
                r.raise_for_status()
                return r.json().get("items", [])
            except Exception:
                return []
        results = await asyncio.gather(*(google_search(q) for q in site_queries))
        for group in results:
            for item in group:
                link = item.get("link", "")
                jobs.append({"company": "Verify on listing", "title": item.get("title", "Job listing"), "url": link, "date": "", "location": "Unverified", "description": item.get("snippet", ""), "source": "Google web discovery", "remote": False, "visa": False, "unverified": True})
    return jobs


async def analyze_resume(text: str) -> dict[str, Any]:
    prompt = "Extract candidate details and job search criteria from resume text. Return JSON with email, region, skills (array), experience_summary, target_roles (array), seniority, and search_terms (array). Never invent facts. Resume:\n" + text[:24000]
    url = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/") + "/api/generate"
    async with httpx.AsyncClient() as c:
        try:
            r = await c.post(url, json={"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), "prompt": prompt, "format": "json", "stream": False}, timeout=120)
            r.raise_for_status()
            return json.loads(r.json()["response"])
        except Exception as e:
            raise HTTPException(503, f"Local Ollama model unavailable or returned invalid JSON: {e}")


@app.post("/api/match")
async def match(resume: UploadFile = File(...)):
    if resume.content_type != "application/pdf":
        raise HTTPException(400, "Upload a PDF resume.")
    raw = await resume.read(MAX_PDF_BYTES + 1)
    if len(raw) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF exceeds 12 MB.")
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
    async with httpx.AsyncClient(headers={"User-Agent": "JobFit/1.0 contact: local-user"}) as client:
        jobs = await fetch_sources(client)
    today = datetime.now(timezone.utc).date().isoformat()
    terms = [str(x).lower() for x in profile.get("search_terms", []) + profile.get("skills", []) + profile.get("target_roles", [])]
    selected = []
    for j in jobs:
        blob = (j["title"] + " " + j["description"] + " " + j["location"]).lower()
        match_score = sum(1 for term in terms if term and term in blob)
        if j.get("unverified") and match_score:
            j["score"] = match_score
            selected.append(j)
        elif j["date"][:10] == today and (j["remote"] or j["visa"]) and match_score:
            j["score"] = match_score
            selected.append(j)
    selected.sort(key=lambda x: x["score"], reverse=True)
    report = f"JobFit matches for {today} (UTC)\nCandidate roles: {', '.join(profile.get('target_roles', []))}\nGoogle discovery leads require manual freshness/eligibility verification.\n\n" + "\n".join(f"{x['company']} — {x['title']} ({x['source']}, {x['date'] or 'date unverified'})\n{x['url']}\n" for x in selected)
    if all(os.getenv(k) for k in ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"]):
        msg = EmailMessage(); msg["Subject"] = f"JobFit: {len(selected)} matches for {today}"; msg["From"] = os.environ["SMTP_FROM"]; msg["To"] = email; msg.set_content(report)
        try:
            with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=20) as server:
                server.starttls(); server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"]); server.send_message(msg)
        except Exception as e:
            raise HTTPException(502, f"Could not send email: {e}")
    else:
        raise HTTPException(503, "Search completed but SMTP is not configured; add SMTP settings to .env to receive email.")
    html = f"<h2>{len(selected)} matches and discovery leads found for {today} (UTC)</h2><p>Email sent to {email}. Public feeds: Arbeitnow, Remotive, RemoteOK, YC Work at a Startup. Google results are unverified discovery leads.</p>" + "".join(f"<article><h3>{j['title']} · {j['company']}</h3><p>{j['source']} · {j['date'] or 'date unverified'} · {j['location']} · match signals: {j['score']}</p><a href='{j['url']}' target='_blank' rel='noopener'>Open listing</a></article>" for j in selected)
    return {"html": html}
