"""Job Apply Agent v2 — Multi-User FastAPI Web App with Onboarding Questionnaire."""

from __future__ import annotations

import base64
import json
import os
from io import BytesIO
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pypdf import PdfReader

from .ai import GeminiCareerAI
from .ats import discover_jobs, fetch_job_description
from .auth import UserAuth
from .db import MultiTenantStore
from .pdf_gen import render_resume_pdf_bytes
from .presets import COMPANY_PRESETS, all_default_companies

load_dotenv()

FREE_TAILOR_LIMIT = int(os.getenv("FREE_TAILOR_LIMIT", "25"))

app = FastAPI(title="Job Apply Agent v2")

_store: MultiTenantStore | None = None
_auth: UserAuth | None = None


def get_store() -> MultiTenantStore:
    global _store
    if _store is None:
        _store = MultiTenantStore()
    return _store


def get_auth() -> UserAuth:
    global _auth
    if _auth is None:
        _auth = UserAuth(get_store())
    return _auth


def current_user_id(req: Request) -> int | None:
    return get_auth().parse_token(req.cookies.get("ja_v2_session"))


def require_user(req: Request) -> dict[str, Any]:
    uid = current_user_id(req)
    if not uid:
        raise HTTPException(status_code=401, detail="Not signed in")
    user = get_store().get_user_by_id(uid)
    if not user:
        raise HTTPException(status_code=401, detail="Account not found")
    return user


def set_cookie(resp: Response, token: str, req: Request) -> None:
    is_https = req.url.scheme == "https" or req.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(
        "ja_v2_session",
        token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=30 * 86400,
        path="/",
    )


def _extract_pdf_text(raw: bytes) -> str:
    reader = PdfReader(BytesIO(raw))
    pages = [(p.extract_text() or "").strip() for p in reader.pages]
    return "\n\n".join(p for p in pages if p)


AUTH_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Job Apply Agent — Sign In</title>
<style>
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:#f7f6f3; color:#1c1917; min-height:100vh; display:flex; align-items:center; justify-content:center; padding:16px; }
  .card { background:#fff; border:1px solid #e4e2dc; border-radius:14px; padding:30px; width:390px; max-width:100%; box-shadow:0 6px 24px rgba(28,25,23,0.06); }
  h1 { margin:0 0 6px 0; font-size:22px; }
  p { margin:0 0 18px 0; font-size:13.5px; color:#78716c; line-height:1.45; }
  .tabs { display:flex; gap:6px; margin-bottom:16px; }
  .tab { flex:1; padding:8px; border-radius:8px; border:1px solid #e4e2dc; background:#f7f6f3; color:#57534e; font-weight:600; cursor:pointer; }
  .tab.active { background:#292524; color:#fafaf9; border-color:#292524; }
  label { display:block; font-size:12px; font-weight:600; color:#57534e; margin-bottom:4px; }
  input { width:100%; padding:10px 12px; border-radius:8px; border:1px solid #d6d3d1; background:#fafaf9; color:#1c1917; font-size:14px; margin-bottom:12px; box-sizing:border-box; }
  button.submit { width:100%; padding:11px; border:none; border-radius:8px; background:#292524; color:#fafaf9; font-weight:600; font-size:14px; cursor:pointer; }
  .err { color:#b91c1c; font-size:12.5px; margin-top:10px; min-height:16px; }
</style>
</head>
<body>
  <div class="card">
    <h1>Job Apply Agent</h1>
    <p>Upload your resume, answer a 2-minute questionnaire, and get tailored 1-page PDF resumes &amp; job matches automatically.</p>
    <div class="tabs">
      <button class="tab active" id="t-signup" onclick="setMode('signup')">Create Account</button>
      <button class="tab" id="t-login" onclick="setMode('login')">Sign In</button>
    </div>
    <form onsubmit="submitForm(event)">
      <div id="name-wrap">
        <label>Full Name</label>
        <input id="name" placeholder="Alex Morgan" />
      </div>
      <label>Email</label>
      <input id="email" type="email" placeholder="you@example.com" required />
      <label>Password (min 6 chars)</label>
      <input id="password" type="password" placeholder="••••••••" required minlength="6" />
      <button class="submit" id="btn-go" type="submit">Create Free Account</button>
    </form>
    <div class="err" id="err"></div>
  </div>
<script>
let mode = 'signup';
function setMode(m) {
  mode = m;
  document.getElementById('t-signup').classList.toggle('active', m === 'signup');
  document.getElementById('t-login').classList.toggle('active', m === 'login');
  document.getElementById('name-wrap').style.display = m === 'signup' ? 'block' : 'none';
  document.getElementById('btn-go').textContent = m === 'signup' ? 'Create Free Account' : 'Sign In';
  document.getElementById('err').textContent = '';
}
async function submitForm(e) {
  e.preventDefault();
  document.getElementById('err').textContent = '';
  const body = {
    email: document.getElementById('email').value,
    password: document.getElementById('password').value,
    full_name: document.getElementById('name').value,
  };
  const res = await fetch(mode === 'signup' ? '/api/auth/signup' : '/api/auth/login', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
  });
  const d = await res.json();
  if (res.ok) location.href = '/';
  else document.getElementById('err').textContent = d.detail || 'Authentication failed';
}
</script>
</body>
</html>
"""


APP_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Job Apply Agent v2 — Career Copilot</title>
<style>
  :root { --bg:#f7f6f3; --panel:#fff; --panel-2:#f2f1ed; --border:#e4e2dc; --text:#1c1917; --muted:#78716c; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); height:100vh; display:flex; flex-direction:column; overflow:hidden; }
  header { display:flex; align-items:center; justify-content:space-between; padding:12px 20px; background:var(--panel); border-bottom:1px solid var(--border); gap:12px; flex-wrap:wrap; }
  .brand { font-weight:700; font-size:16px; display:flex; align-items:center; gap:10px; }
  .brand span { font-size:12px; color:var(--muted); font-weight:500; }
  .toolbar { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .pill { padding:4px 10px; border-radius:999px; background:var(--panel-2); border:1px solid var(--border); color:var(--muted); font-size:12px; }
  .pill b { color:var(--text); }
  button { border:none; border-radius:8px; padding:8px 13px; font-size:13px; font-weight:600; cursor:pointer; }
  button:hover:not(:disabled) { opacity:0.88; }
  button:disabled { opacity:0.45; cursor:not-allowed; }
  .btn-dark { background:#292524; color:#fafaf9; }
  .btn-soft { background:#e7e5e4; color:#1c1917; }
  .btn-red { background:#fafaf9; color:#991b1b; border:1px solid #e7e5e4; }
  .btn-ghost { background:transparent; color:var(--text); border:1px solid var(--border); }

  .main { display:grid; grid-template-columns:360px 1fr; flex:1; min-height:0; }
  .sidebar { border-right:1px solid var(--border); display:flex; flex-direction:column; min-height:0; background:var(--panel-2); }
  .filters { padding:10px 12px; border-bottom:1px solid var(--border); display:flex; flex-direction:column; gap:8px; }
  .search { width:100%; padding:8px 10px; border-radius:8px; border:1px solid var(--border); background:var(--panel); color:var(--text); font-size:13px; }
  .tabs { display:flex; gap:4px; flex-wrap:wrap; }
  .tab { padding:4px 9px; font-size:12px; border-radius:6px; background:transparent; color:var(--muted); border:1px solid transparent; }
  .tab.active { background:var(--panel); color:var(--text); border-color:var(--border); }
  .job-list { overflow-y:auto; flex:1; }
  .job-item { padding:12px 14px; border-bottom:1px solid var(--border); cursor:pointer; }
  .job-item:hover { background:rgba(28,25,23,0.035); }
  .job-item.selected { background:var(--panel); border-left:3px solid #292524; }
  .job-company { font-size:12px; color:#57534e; font-weight:600; display:flex; justify-content:space-between; align-items:center; }
  .job-title { font-size:14px; font-weight:600; margin:3px 0; line-height:1.3; }
  .job-loc { font-size:12px; color:var(--muted); }
  .badge { font-size:10.5px; padding:2px 7px; border-radius:999px; font-weight:600; text-transform:uppercase; }
  .b-queued { background:#e7e5e4; color:#57534e; }
  .b-prepped { background:#ede9fe; color:#5b21b6; }
  .b-approved { background:#dbeafe; color:#1e40af; }
  .b-submitted { background:#dcfce7; color:#166534; }
  .b-skipped { background:#f5f5f4; color:#a8a29e; }
  .score-badge { background:#e7e5e4; color:#1c1917; margin-right:4px; }

  .detail { display:flex; flex-direction:column; min-height:0; overflow-y:auto; padding:22px 26px; }
  .empty { margin:auto; text-align:center; color:var(--muted); max-width:440px; }
  .detail-header { padding-bottom:14px; border-bottom:1px solid var(--border); }
  .detail-header h1 { margin:0 0 4px 0; font-size:21px; }
  .detail-meta { color:var(--muted); font-size:13px; }
  .actions { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }
  .view-tabs { display:flex; gap:6px; margin-top:16px; border-bottom:1px solid var(--border); padding-bottom:8px; }
  .vtab { padding:6px 12px; border-radius:7px; font-size:13px; font-weight:600; background:transparent; color:var(--muted); border:1px solid transparent; }
  .vtab.active { background:var(--panel); color:var(--text); border-color:var(--border); }
  .section { margin-top:14px; background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:16px; }
  .section h2 { margin:0 0 10px 0; font-size:12.5px; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); display:flex; justify-content:space-between; align-items:center; }
  .desc-text { white-space:pre-wrap; font-size:13.5px; line-height:1.65; color:#292524; }
  .pdf-frame { width:100%; height:620px; border:1px solid var(--border); border-radius:8px; background:#fff; }

  .wizard-backdrop { position:fixed; inset:0; background:rgba(28,25,23,0.5); display:none; align-items:center; justify-content:center; z-index:120; padding:16px; }
  .wizard { background:var(--panel); border:1px solid var(--border); border-radius:14px; padding:24px; width:720px; max-width:100%; max-height:92vh; overflow-y:auto; box-shadow:0 16px 40px rgba(28,25,23,0.16); }
  .wizard h2 { margin:0 0 6px 0; font-size:20px; display:flex; justify-content:space-between; align-items:center; }
  .grid2 { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .field { margin-bottom:10px; }
  .field label { display:block; font-size:12px; font-weight:600; color:#57534e; margin-bottom:4px; }
  .field input, .field textarea { width:100%; padding:8px 10px; border-radius:8px; border:1px solid var(--border); background:#fafaf9; color:var(--text); font-size:13.5px; font-family:inherit; }
  .preset-group { margin-top:8px; padding:10px; border:1px solid var(--border); border-radius:8px; background:#fafaf9; }
  .preset-group b { font-size:12.5px; display:block; margin-bottom:6px; }
  .preset-items { display:flex; flex-wrap:wrap; gap:8px; }
  .preset-items label { font-size:12.5px; display:inline-flex; align-items:center; gap:5px; cursor:pointer; background:#fff; border:1px solid var(--border); padding:4px 8px; border-radius:6px; }
  .toast { position:fixed; bottom:18px; right:20px; background:#292524; color:#fafaf9; padding:10px 16px; border-radius:8px; font-size:13px; display:none; z-index:200; }
  @media (max-width: 860px) {
    .main { grid-template-columns:1fr; }
    .sidebar { max-height:38vh; border-right:none; border-bottom:1px solid var(--border); }
    .grid2 { grid-template-columns:1fr; }
  }
</style>
</head>
<body>
<header>
  <div class="brand">Job Apply Agent <span id="user-label"></span></div>
  <div class="toolbar">
    <span class="pill" id="usage-pill"></span>
    <button class="btn-ghost" onclick="openWizard()">My Profile &amp; Questionnaire</button>
    <button class="btn-dark" id="btn-disc" onclick="runDiscover()">Discover New Jobs</button>
    <button class="btn-ghost" onclick="logout()">Sign Out</button>
  </div>
</header>

<div class="wizard-backdrop" id="wizard">
  <div class="wizard">
    <h2>Personalize Your Job Agent <button class="btn-ghost" style="padding:4px 10px;font-size:12px;" onclick="closeWizard()">Close</button></h2>
    <p style="font-size:13px;color:var(--muted);margin:0 0 14px 0;">Upload your resume and answer a few quick questions. Every job scan, match score, and tailored 1-page PDF resume will adapt to your profile.</p>

    <div class="preset-group" style="margin-bottom:14px;">
      <b>Step 1 — Upload Your Resume (.pdf or .txt) &amp; Optional Career Goal</b>
      <div class="field" style="margin-top:6px;">
        <input type="file" id="w-file" accept=".pdf,.txt,.md" />
      </div>
      <div class="field">
        <label>What is your career goal or pivot? (Optional — helps AI suggest better roles)</label>
        <input id="w-goal" placeholder="e.g., Pivoting from Corporate Finance into Tech Strategic Finance / BizOps" />
      </div>
      <button class="btn-dark" id="btn-autofill" onclick="uploadAndAutoFill()">Upload Resume &amp; Auto-Fill Questionnaire with AI</button>
      <span id="w-resume-status" style="font-size:12px;color:#166534;margin-left:10px;"></span>
    </div>

    <div class="grid2">
      <div class="field"><label>Full Name</label><input id="w-name" /></div>
      <div class="field"><label>Email</label><input id="w-email" /></div>
      <div class="field"><label>Phone</label><input id="w-phone" /></div>
      <div class="field"><label>Location (City, State)</label><input id="w-loc" /></div>
      <div class="field"><label>LinkedIn URL</label><input id="w-linkedin" /></div>
      <div class="field"><label>Desired Base Salary Range</label><input id="w-salary" placeholder="$120,000 - $150,000" /></div>
    </div>

    <div class="field">
      <label>Current Background Summary</label>
      <textarea id="w-bg" rows="2" placeholder="Short summary of your current role & experience..."></textarea>
    </div>

    <div class="grid2">
      <div class="field">
        <label>Target Role Keywords (comma-separated)</label>
        <textarea id="w-include" rows="3" placeholder="product manager, strategy & operations, strategic finance, bizops"></textarea>
      </div>
      <div class="field">
        <label>Exclude Keywords (comma-separated)</label>
        <textarea id="w-exclude" rows="3" placeholder="intern, internship, vp, director, software engineer"></textarea>
      </div>
    </div>

    <div class="field">
      <label>Preferred Locations / Remote (comma-separated, leave blank for anywhere)</label>
      <input id="w-locs" placeholder="New York, Remote, United States, San Francisco" />
    </div>

    <div class="field">
      <label>Step 3 — Target Companies to Scan</label>
      <div id="w-presets"></div>
    </div>

    <div class="field">
      <label>Add Custom Companies (optional, one per line: <code>Company Name | greenhouse/ashby/lever | board-slug</code>)</label>
      <textarea id="w-custom-co" rows="2" placeholder="Spotify | lever | spotify"></textarea>
    </div>

    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
      <button class="btn-dark" onclick="saveQuestionnaire()">Save Profile &amp; Start Discovering Jobs</button>
    </div>
  </div>
</div>

<div class="main">
  <aside class="sidebar">
    <div class="filters">
      <input class="search" id="search" placeholder="Search company, title, location..." oninput="renderList()" />
      <div class="tabs">
        <button class="tab active" data-f="all" onclick="setFilter('all')">All</button>
        <button class="tab" data-f="queued" onclick="setFilter('queued')">New</button>
        <button class="tab" data-f="prepped" onclick="setFilter('prepped')">Tailored</button>
        <button class="tab" data-f="approved" onclick="setFilter('approved')">Approved</button>
        <button class="tab" data-f="submitted" onclick="setFilter('submitted')">Submitted</button>
        <button class="tab" data-f="skipped" onclick="setFilter('skipped')">Skipped</button>
      </div>
    </div>
    <div class="job-list" id="job-list"></div>
  </aside>
  <section class="detail" id="detail">
    <div class="empty">
      <h2>Welcome to Job Apply Agent</h2>
      <p>Complete your 2-minute questionnaire, click <b>Discover New Jobs</b>, and generate custom 1-page tailored Resume PDFs for every role.</p>
    </div>
  </section>
</div>
<div class="toast" id="toast"></div>

<script>
let me = null, presets = {}, jobs = [], selectedId = null, currentFilter = 'all', currentTab = 'description', currentJob = null, busy = false;
function toast(m){const el=document.getElementById('toast');el.textContent=m;el.style.display='block';clearTimeout(el._t);el._t=setTimeout(()=>el.style.display='none',3500);}
function esc(s){return String(s||'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));}

async function api(p, opts={}){
  const r = await fetch(p, {headers:{'Content-Type':'application/json'}, ...opts});
  if(r.status===401){ location.href='/login'; return {}; }
  const d = await r.json();
  if(!r.ok) throw new Error(d.detail || 'Request failed');
  return d;
}

async function bootstrap(){
  const d = await api('/api/me');
  me = d;
  presets = d.presets || {};
  document.getElementById('user-label').textContent = d.user.full_name || d.user.email;
  document.getElementById('usage-pill').innerHTML = `Plan: <b>${esc(d.user.plan.toUpperCase())}</b> &bull; Tailored: <b>${d.user.tailor_count}/${d.free_limit}</b>`;
  populateWizard();
  if(!d.profile.onboarding_complete){ openWizard(); }
  await loadJobs(false);
}

function populateWizard(){
  const p = me.profile.profile || {};
  document.getElementById('w-name').value = p.full_name || me.user.full_name || '';
  document.getElementById('w-email').value = p.email || me.user.email || '';
  document.getElementById('w-phone').value = p.phone || '';
  document.getElementById('w-loc').value = p.location || '';
  document.getElementById('w-linkedin').value = p.linkedin || '';
  document.getElementById('w-salary').value = p.desired_salary || '';
  document.getElementById('w-bg').value = p.current_background || '';
  document.getElementById('w-include').value = (p.include_keywords || []).join(', ');
  document.getElementById('w-exclude').value = (p.exclude_keywords || ['intern', 'internship']).join(', ');
  document.getElementById('w-locs').value = (p.locations || ['Remote', 'United States']).join(', ');
  document.getElementById('w-resume-status').textContent = me.profile.resume_text ? 'Resume loaded ✓' : '';

  const selectedSlugs = new Set((me.profile.companies || []).map(c => `${c.ats}:${c.slug}`));
  const defaultAll = selectedSlugs.size === 0;
  const container = document.getElementById('w-presets');
  container.innerHTML = Object.entries(presets).map(([group, list]) => `
    <div class="preset-group">
      <b>${esc(group)}</b>
      <div class="preset-items">
        ${list.map(c => {
          const key = `${c.ats}:${c.slug}`;
          const checked = defaultAll || selectedSlugs.has(key);
          return `<label><input type="checkbox" class="co-chk" data-name="${esc(c.name)}" data-ats="${esc(c.ats)}" data-slug="${esc(c.slug)}" ${checked?'checked':''} /> ${esc(c.name)}</label>`;
        }).join('')}
      </div>
    </div>
  `).join('');
}

function openWizard(){ document.getElementById('wizard').style.display='flex'; }
function closeWizard(){ document.getElementById('wizard').style.display='none'; }

async function uploadAndAutoFill(){
  const fileEl = document.getElementById('w-file');
  if(!fileEl.files.length){ toast('Please choose a .pdf or .txt resume file first.'); return; }
  const btn = document.getElementById('btn-autofill');
  btn.disabled = true; btn.textContent = 'Reading resume & auto-filling with AI...';
  try{
    const fd = new FormData();
    fd.append('file', fileEl.files[0]);
    fd.append('career_goal', document.getElementById('w-goal').value);
    const res = await fetch('/api/onboarding/upload-resume', { method:'POST', body: fd });
    const d = await res.json();
    if(!res.ok) throw new Error(d.detail || 'Upload failed');
    const s = d.suggestion || {};
    if(s.full_name) document.getElementById('w-name').value = s.full_name;
    if(s.email) document.getElementById('w-email').value = s.email;
    if(s.phone) document.getElementById('w-phone').value = s.phone;
    if(s.location) document.getElementById('w-loc').value = s.location;
    if(s.linkedin) document.getElementById('w-linkedin').value = s.linkedin;
    if(s.suggested_salary_range) document.getElementById('w-salary').value = s.suggested_salary_range;
    if(s.current_background) document.getElementById('w-bg').value = s.current_background;
    if((s.suggested_target_roles||[]).length) document.getElementById('w-include').value = s.suggested_target_roles.join(', ');
    if((s.suggested_exclude_keywords||[]).length) document.getElementById('w-exclude').value = s.suggested_exclude_keywords.join(', ');
    if((s.suggested_locations||[]).length) document.getElementById('w-locs').value = s.suggested_locations.join(', ');
    document.getElementById('w-resume-status').textContent = 'Resume parsed & auto-filled ✓';
    toast('Auto-filled questionnaire from your resume!');
  }catch(e){ toast('Error: '+e.message); }
  finally{ btn.disabled=false; btn.textContent='Upload Resume & Auto-Fill Questionnaire with AI'; }
}

async function saveQuestionnaire(){
  const splitCsv = v => v.split(',').map(x=>x.trim()).filter(Boolean);
  const companies = Array.from(document.querySelectorAll('.co-chk:checked')).map(el => ({
    name: el.dataset.name, ats: el.dataset.ats, slug: el.dataset.slug
  }));
  const customLines = document.getElementById('w-custom-co').value.splitlines ? [] : document.getElementById('w-custom-co').value.split(/\\r?\\n/);
  for(const ln of customLines){
    const parts = ln.split('|').map(x=>x.trim());
    if(parts.length === 3) companies.push({name:parts[0], ats:parts[1].toLowerCase(), slug:parts[2]});
  }
  const payload = {
    profile: {
      full_name: document.getElementById('w-name').value.trim(),
      email: document.getElementById('w-email').value.trim(),
      phone: document.getElementById('w-phone').value.trim(),
      location: document.getElementById('w-loc').value.trim(),
      linkedin: document.getElementById('w-linkedin').value.trim(),
      desired_salary: document.getElementById('w-salary').value.trim(),
      current_background: document.getElementById('w-bg').value.trim(),
      include_keywords: splitCsv(document.getElementById('w-include').value),
      exclude_keywords: splitCsv(document.getElementById('w-exclude').value),
      locations: splitCsv(document.getElementById('w-locs').value),
    },
    companies,
  };
  await api('/api/profile', {method:'POST', body:JSON.stringify(payload)});
  toast('Profile saved! Click "Discover New Jobs" to pull your personalized matches.');
  closeWizard();
  await bootstrap();
}

async function loadJobs(keep=true){
  const d = await api('/api/jobs');
  jobs = d.jobs || [];
  renderList();
  if(keep && selectedId){ await selectJob(selectedId); }
  else if(!selectedId && jobs.length){ await selectJob(jobs[0].id); }
}

function setFilter(f){
  currentFilter = f;
  document.querySelectorAll('.tab').forEach(b=>b.classList.toggle('active', b.dataset.f===f));
  renderList();
}
function filtered(){
  const q = document.getElementById('search').value.trim().toLowerCase();
  return jobs.filter(j=>(currentFilter==='all'||j.status===currentFilter)&&(!q||`${j.company} ${j.role_title} ${j.location}`.toLowerCase().includes(q)));
}
function renderList(){
  const list = filtered();
  const el = document.getElementById('job-list');
  if(!list.length){ el.innerHTML='<div style="padding:18px;color:var(--muted);font-size:13px;">No jobs yet. Click <b>Discover New Jobs</b> above!</div>'; return; }
  el.innerHTML = list.map(j=>`
    <div class="job-item ${j.id===selectedId?'selected':''}" onclick="selectJob(${j.id})">
      <div class="job-company">
        <span>${esc(j.company)}</span>
        <span>${j.match_score!=null?`<span class="badge score-badge">${j.match_score}</span>`:''}<span class="badge b-${esc(j.status)}">${esc(j.status)}</span></span>
      </div>
      <div class="job-title">${esc(j.role_title)}</div>
      <div class="job-loc">${esc(j.location)}</div>
    </div>`).join('');
}

async function selectJob(id){
  selectedId = id; renderList();
  const d = await api(`/api/jobs/${id}`);
  currentJob = d.job; renderDetail();
}
function setTab(t){ currentTab = t; renderDetail(); }

function renderDetail(){
  if(!currentJob) return;
  const j = currentJob;
  const hasPdf = Boolean(j.tailored_resume_json);
  const ev = j.evaluation_json ? JSON.parse(j.evaluation_json) : null;
  const t = Date.now();
  let body = '';
  if(currentTab==='description'){
    body = `<div class="section"><h2>Job Description</h2><div class="desc-text">${esc(j.description || 'No description loaded.')}</div></div>`;
  } else if(currentTab==='resume'){
    const mode = hasPdf ? 'tailored' : 'original';
    const url = `/api/jobs/${j.id}/resume.pdf?mode=${mode}&t=${t}`;
    body = `<div class="section">
      <h2>${hasPdf ? 'Role-Specific 1-Page Tailored Resume PDF' : 'Your Uploaded Master Resume'}
        <a href="${url}" target="_blank"><button class="btn-ghost" style="padding:3px 9px;font-size:11px;" type="button">Download / Open PDF ↗</button></a>
      </h2>
      <iframe class="pdf-frame" src="${url}"></iframe>
    </div>`;
  } else {
    body = `${ev ? `<div class="section"><h2>AI Match Score: <b>${ev.match_score}/100</b></h2><p style="font-size:13.5px;margin:0 0 8px 0;">${esc(ev.summary)}</p>
      <div style="font-size:13px;color:#166534;"><b>Strengths:</b><ul>${(ev.strengths||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>
      <div style="font-size:13px;color:#92400e;"><b>Gaps:</b><ul>${(ev.gaps||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div></div>` : '<div class="section"><p style="color:var(--muted);font-size:13px;">Click <b>Tailor Resume &amp; Score</b> first.</p></div>'}
      ${j.cover_letter ? `<div class="section"><h2>Tailored Cover Letter <button class="btn-ghost" style="padding:3px 9px;font-size:11px;" onclick="copyCover()">Copy</button></h2><div class="desc-text" id="cl-txt">${esc(j.cover_letter)}</div></div>` : ''}`;
  }
  document.getElementById('detail').innerHTML = `
    <div class="detail-header">
      <h1>${esc(j.role_title)}</h1>
      <div class="detail-meta">${esc(j.company)} &bull; ${esc(j.location)} &bull; <span class="badge b-${esc(j.status)}">${esc(j.status)}</span></div>
      <div class="actions">
        <button class="btn-dark" ${busy?'disabled':''} onclick="runTailor(${j.id})">${busy ? 'Tailoring with Gemini...' : '1. Tailor Resume & Score'}</button>
        <button class="btn-soft" onclick="setStatus(${j.id}, 'approved', true)">Approve</button>
        <button class="btn-soft" onclick="setStatus(${j.id}, 'submitted', true)">Mark Submitted</button>
        <button class="btn-red" onclick="setStatus(${j.id}, 'skipped', true)">Skip / Next</button>
        <a href="${esc(j.url)}" target="_blank" rel="noopener"><button class="btn-ghost" type="button">Apply on Site ↗</button></a>
      </div>
    </div>
    <div class="view-tabs">
      <button class="vtab ${currentTab==='description'?'active':''}" onclick="setTab('description')">Job Description</button>
      <button class="vtab ${currentTab==='resume'?'active':''}" onclick="setTab('resume')">Resume PDF Preview ${hasPdf?'✓':''}</button>
      <button class="vtab ${currentTab==='tailored'?'active':''}" onclick="setTab('tailored')">Score &amp; Cover Letter ${ev?`(${ev.match_score})`:''}</button>
    </div>
    ${body}`;
}

function copyCover(){ navigator.clipboard.writeText(document.getElementById('cl-txt')?.innerText||''); toast('Copied cover letter!'); }

async function runDiscover(){
  const b = document.getElementById('btn-disc'); b.disabled=true; b.textContent='Scanning boards...';
  try{
    const r = await api('/api/discover',{method:'POST',body:JSON.stringify({limit:40})});
    toast(`Scanned ${r.scanned} roles — added ${r.added} new matches!`);
    await loadJobs(false);
  }catch(e){ toast('Error: '+e.message); }
  finally{ b.disabled=false; b.textContent='Discover New Jobs'; }
}

async function runTailor(id){
  busy = true; renderDetail();
  try{
    await api(`/api/jobs/${id}/tailor`,{method:'POST'});
    toast('Tailored 1-page Resume PDF & cover letter ready!');
    currentTab = 'resume';
    await bootstrap();
    await selectJob(id);
  }catch(e){ toast('Error: '+e.message); }
  finally{ busy = false; renderDetail(); }
}

async function setStatus(id, status, moveNext){
  await api(`/api/jobs/${id}/status`,{method:'POST',body:JSON.stringify({status})});
  const before = filtered(), idx = before.findIndex(x=>x.id===id);
  toast(`Marked as ${status}`);
  await loadJobs(false);
  if(moveNext){ const after = filtered(), nxt = after[Math.min(idx, after.length-1)]; if(nxt) await selectJob(nxt.id); }
}

async function logout(){ await api('/api/auth/logout',{method:'POST'}); location.href='/login'; }

bootstrap();
</script>
</body>
</html>
"""


@app.get("/login", response_class=HTMLResponse)
def login_page() -> HTMLResponse:
    return HTMLResponse(AUTH_HTML)


@app.get("/", response_class=HTMLResponse)
def home_page(req: Request) -> Response:
    if not current_user_id(req):
        return RedirectResponse("/login", status_code=302)
    return HTMLResponse(APP_HTML)


@app.post("/api/auth/signup")
async def api_signup(req: Request) -> Response:
    body = await req.json()
    try:
        user = get_auth().signup(
            email=str(body.get("email") or ""),
            password=str(body.get("password") or ""),
            full_name=str(body.get("full_name") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp = JSONResponse({"ok": True})
    set_cookie(resp, get_auth().create_token(int(user["id"])), req)
    return resp


@app.post("/api/auth/login")
async def api_login(req: Request) -> Response:
    body = await req.json()
    user = get_auth().login(email=str(body.get("email") or ""), password=str(body.get("password") or ""))
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    resp = JSONResponse({"ok": True})
    set_cookie(resp, get_auth().create_token(int(user["id"])), req)
    return resp


@app.post("/api/auth/logout")
def api_logout() -> Response:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("ja_v2_session", path="/")
    return resp


@app.get("/api/me")
def api_me(req: Request) -> dict[str, Any]:
    user = require_user(req)
    prof = get_store().get_profile(int(user["id"]))
    prof.pop("resume_pdf_b64", None)
    return {
        "user": {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "plan": user["plan"],
            "tailor_count": user["tailor_count"],
        },
        "free_limit": FREE_TAILOR_LIMIT,
        "profile": prof,
        "presets": COMPANY_PRESETS,
    }


@app.post("/api/onboarding/upload-resume")
async def api_upload_resume(
    req: Request,
    file: UploadFile = File(...),
    career_goal: str = Form(""),
) -> dict[str, Any]:
    user = require_user(req)
    raw = await file.read()
    filename = (file.filename or "").lower()
    if filename.endswith(".pdf"):
        resume_text = _extract_pdf_text(raw)
        pdf_b64 = base64.b64encode(raw).decode("ascii")
    else:
        resume_text = raw.decode("utf-8", errors="ignore")
        pdf_b64 = ""

    if not resume_text.strip():
        raise HTTPException(status_code=400, detail="Could not extract text from resume file.")

    get_store().save_profile(int(user["id"]), resume_text=resume_text, resume_pdf_b64=pdf_b64)

    suggestion_dict: dict[str, Any] = {}
    try:
        suggestion = GeminiCareerAI().suggest_onboarding(resume_text, career_goal=career_goal)
        suggestion_dict = suggestion.model_dump()
    except Exception:
        pass
    return {"ok": True, "chars": len(resume_text), "suggestion": suggestion_dict}


@app.post("/api/profile")
async def api_save_profile(req: Request) -> dict[str, Any]:
    user = require_user(req)
    body = await req.json()
    companies = body.get("companies") or all_default_companies()
    get_store().save_profile(
        int(user["id"]),
        profile=body.get("profile") or {},
        companies=companies,
        onboarding_complete=True,
    )
    return {"ok": True}


@app.get("/api/jobs")
def api_list_jobs(req: Request) -> dict[str, Any]:
    user = require_user(req)
    return {"jobs": get_store().list_jobs(int(user["id"]))}


@app.get("/api/jobs/{job_id}")
def api_get_job(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    job = get_store().get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.get("description"):
        try:
            desc = fetch_job_description(job["url"])
            get_store().update_description(uid, job_id, desc)
            job["description"] = desc
        except Exception as exc:
            job["description"] = f"(Could not fetch description automatically: {exc})"
    return {"job": job}


@app.get("/api/jobs/{job_id}/resume.pdf")
def api_job_pdf(job_id: int, req: Request, mode: str = "tailored") -> Response:
    user = require_user(req)
    uid = int(user["id"])
    job = get_store().get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if mode == "tailored" and job.get("tailored_resume_json"):
        pdf_bytes = render_resume_pdf_bytes(json.loads(job["tailored_resume_json"]))
        filename = f"{job['company'].replace(' ', '_')}_Tailored_Resume.pdf"
        return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{filename}"'})

    prof = get_store().get_profile(uid)
    if prof.get("resume_pdf_b64"):
        pdf_bytes = base64.b64decode(prof["resume_pdf_b64"])
        return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="Master_Resume.pdf"'})
    raise HTTPException(status_code=404, detail="Upload a PDF resume in My Profile & Questionnaire first.")


@app.post("/api/discover")
async def api_discover(req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    body = await req.json()
    prof_row = get_store().get_profile(uid)
    prof = prof_row.get("profile") or {}
    companies = prof_row.get("companies") or all_default_companies()
    seen = {j["url"] for j in get_store().list_jobs(uid)}

    matches, scanned = discover_jobs(
        companies=companies,
        include_keywords=list(prof.get("include_keywords") or []),
        exclude_keywords=list(prof.get("exclude_keywords") or []),
        allowed_locations=list(prof.get("locations") or []),
        seen_urls=seen,
        limit=int(body.get("limit", 40)),
    )
    added = 0
    for m in matches:
        if get_store().insert_discovered(uid, url=m["url"], company=m["company"], role_title=m["title"], location=m["location"]):
            added += 1
    return {"scanned": scanned, "added": added}


@app.post("/api/jobs/{job_id}/status")
async def api_status(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    body = await req.json()
    get_store().update_status(int(user["id"]), job_id, str(body.get("status") or "skipped"))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/tailor")
def api_tailor(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    if user["plan"] == "free" and int(user["tailor_count"]) >= FREE_TAILOR_LIMIT:
        raise HTTPException(status_code=402, detail=f"Free plan limit reached ({FREE_TAILOR_LIMIT} tailored resumes). Upgrade to Pro for unlimited tailoring.")

    store = get_store()
    job = store.get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    prof_row = store.get_profile(uid)
    if not prof_row.get("resume_text"):
        raise HTTPException(status_code=400, detail="Please upload your resume in My Profile & Questionnaire first.")

    desc = job.get("description") or fetch_job_description(job["url"])
    ai = GeminiCareerAI()
    ev = ai.evaluate(prof_row["profile"], prof_row["resume_text"], job["url"], desc)
    cover = ai.tailor_cover(prof_row["profile"], prof_row["resume_text"], desc, ev)
    tailored_resume = ai.tailor_resume(prof_row["profile"], prof_row["resume_text"], desc, ev)

    store.save_tailored(
        uid,
        job_id,
        company=ev.company,
        role_title=ev.role_title,
        location=ev.location,
        match_score=ev.match_score,
        summary=ev.summary,
        description=desc,
        evaluation_json=ev.model_dump_json(),
        cover_letter=cover.cover_letter,
        tailored_resume_json=tailored_resume.model_dump_json(),
    )
    store.increment_tailor_count(uid)
    return {"ok": True, "match_score": ev.match_score}
