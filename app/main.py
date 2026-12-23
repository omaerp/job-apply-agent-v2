"""Job Apply Agent v2 — Multi-User Career Copilot with AI Experience Enhancer, Track Resumes & Fast Batch Scoring."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from io import BytesIO
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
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
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"chrome-extension://.*|https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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


def _pick_default_track(role_title: str, track_names: list[str]) -> str:
    if not track_names:
        return "original"
    tl = (role_title or "").lower()
    best_name, best_hits = track_names[0], -1
    for name in track_names:
        words = [w for w in name.lower().replace("&", " ").replace("/", " ").split() if len(w) > 2]
        hits = sum(1 for w in words if w in tl)
        if hits > best_hits:
            best_hits = hits
            best_name = name
    return best_name


AUTH_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Job Apply Agent — Sign In</title>
<style>
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:#f7f6f3; color:#1c1917; min-height:100vh; display:flex; align-items:center; justify-content:center; padding:16px; }
  .card { background:#fff; border:1px solid #e4e2dc; border-radius:14px; padding:30px; width:400px; max-width:100%; box-shadow:0 6px 24px rgba(28,25,23,0.06); }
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
    <p>Upload your resume, answer 5 AI questions to uncover your best hidden projects, and get auto-scored job feeds + Role-Track 1-page PDF resumes.</p>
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
  header { display:flex; align-items:center; justify-content:space-between; padding:12px 20px; background:var(--panel); border-bottom:1px solid var(--border); gap:10px; flex-wrap:wrap; position:relative; z-index:20; }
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

  .main { display:grid; grid-template-columns:380px 1fr; flex:1; min-height:0; }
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
  .b-interviewing { background:#fef9c3; color:#854d0e; }
  .b-offer { background:#bbf7d0; color:#14532d; }
  .b-skipped { background:#f5f5f4; color:#a8a29e; }
  .score-badge { background:#e7e5e4; color:#1c1917; margin-right:4px; }
  .score-high { background:#dcfce7; color:#166534; }
  .score-mid { background:#fef3c7; color:#92400e; }
  .score-low { background:#fee2e2; color:#991b1b; }
  .mini-hl { margin-top:5px; font-size:11.5px; line-height:1.35; }
  .hl-pos { color:#166534; }
  .hl-neg { color:#92400e; }
  .why-card { margin-top:12px; padding:12px 14px; border-radius:10px; background:#fafaf9; border:1px solid var(--border); font-size:13px; }
  .why-card ul { margin:4px 0 0 18px; padding:0; }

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
  .wizard { background:var(--panel); border:1px solid var(--border); border-radius:14px; padding:24px; width:760px; max-width:100%; max-height:92vh; overflow-y:auto; box-shadow:0 16px 40px rgba(28,25,23,0.16); }
  .wizard h2 { margin:0 0 6px 0; font-size:20px; display:flex; justify-content:space-between; align-items:center; }
  .grid2 { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .field { margin-bottom:10px; }
  .field label { display:block; font-size:12px; font-weight:600; color:#57534e; margin-bottom:4px; }
  .field input, .field textarea { width:100%; padding:8px 10px; border-radius:8px; border:1px solid var(--border); background:#fafaf9; color:var(--text); font-size:13.5px; font-family:inherit; }
  .preset-group { margin-top:8px; padding:12px; border:1px solid var(--border); border-radius:8px; background:#fafaf9; }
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
    <span class="pill" id="stats-pill"></span>
    <button class="btn-soft" id="btn-score-all" onclick="runScoreAll()">Auto-Score New Jobs</button>
    <button class="btn-ghost" onclick="openExtModal()">Chrome Extension</button>
    <button class="btn-ghost" onclick="openWizard()">My Profile &amp; Enhancer</button>
    <button class="btn-dark" id="btn-disc" onclick="runDiscover()">Discover New Jobs</button>
    <button class="btn-ghost" onclick="logout()">Sign Out</button>
  </div>
</header>

<div class="wizard-backdrop" id="ext-modal">
  <div class="wizard" style="width:620px;">
    <h2>Chrome Extension — 1-Click Auto-Fill <button class="btn-ghost" style="padding:4px 10px;font-size:12px;" onclick="closeExtModal()">Close</button></h2>
    <p style="font-size:13.5px;color:var(--muted);margin:0 0 14px 0;line-height:1.5;">
      Everything on this website works with <b>zero installs</b> (job discovery, AI scoring, 3 tailored Role-Track PDFs, cover letters, and interview prep).
      To get <b>1-click form auto-fill</b> on Greenhouse, Ashby, and Lever applications inside Chrome, install our lightweight extension in 30 seconds:
    </p>
    <div style="margin-bottom:14px;">
      <a href="/api/extension/download" download="job-apply-agent-extension.zip" style="display:inline-block;background:#292524;color:#fafaf9;text-decoration:none;padding:10px 16px;border-radius:8px;font-size:13.5px;font-weight:600;">Download Chrome Extension (.zip)</a>
    </div>
    <div class="preset-group" style="line-height:1.65;font-size:13.5px;">
      <b>4-Step Install (30 seconds, no coding required)</b>
      <ol style="margin:6px 0 0 18px;padding:0;">
        <li><b>Unzip</b> the downloaded <code>job-apply-agent-extension.zip</code> file.</li>
        <li>Open a new Chrome tab and go to <code>chrome://extensions</code> <button class="btn-soft" style="padding:2px 8px;font-size:11.5px;margin-left:4px;" onclick="navigator.clipboard.writeText('chrome://extensions');toast('Copied chrome://extensions')">Copy</button></li>
        <li>Turn <b>Developer mode</b> ON (toggle in the top-right corner).</li>
        <li>Click <b>Load unpacked</b> (top-left) and select the unzipped <code>job-apply-agent-extension</code> folder.</li>
      </ol>
    </div>
    <div class="preset-group" style="margin-top:10px;font-size:13px;line-height:1.55;">
      <b>How to use it</b>
      <div style="margin-top:4px;color:#57534e;">
        1. Pin <b>Job Apply Agent</b> via the puzzle-piece icon in Chrome's toolbar.<br/>
        2. Stay signed in to this dashboard in a Chrome tab.<br/>
        3. Open any job application, click the extension icon, select <b>v2 (Multi-User)</b>, and hit <b>Auto-Fill This Application</b>.<br/>
        4. After you fill any extra custom questions, click <b>Save My New Answers</b> so the agent remembers them for future apps!
      </div>
    </div>
  </div>
</div>

<div class="wizard-backdrop" id="wizard">
  <div class="wizard">
    <h2>Personalize Your Job Agent <button class="btn-ghost" style="padding:4px 10px;font-size:12px;" onclick="closeWizard()">Close</button></h2>
    <p style="font-size:13px;color:var(--muted);margin:0 0 12px 0;">Upload your resume, answer 5 tailored AI questions to capture achievements that didn't fit on 1 page, and we'll build your <b>3 Role-Track Master Resume PDFs</b> automatically.</p>

    <div class="preset-group" style="margin-bottom:14px;">
      <b>Step 1 — Upload Your Resume (.pdf or .txt) &amp; Career Goal</b>
      <div class="field" style="margin-top:6px;"><input type="file" id="w-file" accept=".pdf,.txt,.md" /></div>
      <div class="field">
        <label>What is your career goal or pivot? (Optional)</label>
        <input id="w-goal" placeholder="e.g., Pivoting from Finance into Tech Strategic Finance / BizOps / Chief of Staff" />
      </div>
      <button class="btn-dark" id="btn-autofill" onclick="uploadAndAutoFill()">Upload Resume &amp; Generate Experience Questions</button>
      <span id="w-resume-status" style="font-size:12px;color:#166534;margin-left:10px;"></span>
    </div>

    <div class="preset-group" id="enhancer-box" style="margin-bottom:14px;">
      <b>Step 2 — AI Experience Enhancer (Capture Hidden Wins Missing From Your 1-Page Resume)</b>
      <p style="font-size:12px;color:var(--muted);margin:0 0 8px 0;">Rough notes are totally fine! Your answers become your personal <b>Master Experience Bank</b> so every Role-Track Resume PDF &amp; score is richer and more accurate.</p>
      <div id="w-questions"></div>
      <div class="field" style="margin-top:8px;">
        <label>Additional Experience Notes / Projects (Optional free-form)</label>
        <textarea id="w-dossier-extra" rows="3" placeholder="Any extra projects, metrics, dashboards, or cross-functional leadership wins you want included..."></textarea>
      </div>
    </div>

    <div class="grid2">
      <div class="field"><label>Full Name</label><input id="w-name" /></div>
      <div class="field"><label>Email</label><input id="w-email" /></div>
      <div class="field"><label>Phone</label><input id="w-phone" /></div>
      <div class="field"><label>Location (City, State)</label><input id="w-loc" /></div>
      <div class="field"><label>LinkedIn URL</label><input id="w-linkedin" /></div>
      <div class="field"><label>Desired Base Salary Range</label><input id="w-salary" placeholder="$130,000 - $170,000" /></div>
    </div>

    <div class="field">
      <label>Your 3 Role-Track Resume Names (comma-separated — we'll build 1 full-page PDF per track!)</label>
      <input id="w-tracks" placeholder="Strategic Finance, Strategy & Operations, Chief of Staff" />
    </div>

    <div class="grid2">
      <div class="field">
        <label>Target Role Keywords (comma-separated, includes generalist roles)</label>
        <textarea id="w-include" rows="3" placeholder="strategic finance, strategy & operations, bizops, chief of staff, generalist, special projects"></textarea>
      </div>
      <div class="field">
        <label>Exclude Keywords (comma-separated)</label>
        <textarea id="w-exclude" rows="3" placeholder="intern, internship, vp, director, software engineer"></textarea>
      </div>
    </div>

    <div class="field">
      <label>Preferred Locations / Remote (comma-separated, blank = anywhere)</label>
      <input id="w-locs" placeholder="New York, Remote, United States, San Francisco" />
    </div>

    <div class="field">
      <label>Step 3 — Target Companies to Scan</label>
      <div id="w-presets"></div>
    </div>

    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
      <button class="btn-dark" id="btn-save-wiz" onclick="saveQuestionnaire()">Save Profile &amp; Build My 3 Role-Track PDFs</button>
    </div>
  </div>
</div>

<div class="main">
  <aside class="sidebar">
    <div class="filters">
      <input class="search" id="search" placeholder="Search company, title, location..." oninput="renderList()" />
      <div class="tabs" id="filter-tabs">
        <button class="tab active" data-f="queue" onclick="setFilter('queue')">Queue</button>
        <button class="tab" data-f="approved" onclick="setFilter('approved')">Approved</button>
        <button class="tab" data-f="submitted" onclick="setFilter('submitted')">Submitted</button>
        <button class="tab" data-f="interviewing" onclick="setFilter('interviewing')">Interviewing</button>
        <button class="tab" data-f="offer" onclick="setFilter('offer')">Offer</button>
        <button class="tab" data-f="skipped" onclick="setFilter('skipped')">Skipped</button>
        <button class="tab" data-f="all" onclick="setFilter('all')">All</button>
      </div>
    </div>
    <div class="job-list" id="job-list"></div>
  </aside>
  <section class="detail" id="detail">
    <div class="empty">
      <h2>Welcome to Job Apply Agent v2</h2>
      <p>Finish your 2-minute onboarding &amp; Experience Enhancer, then click <b>Discover New Jobs</b> to pull the freshest roles, auto-scored and ranked with your Role-Track PDFs.</p>
    </div>
  </section>
</div>
<div class="toast" id="toast"></div>

<script>
let me = null, presets = {}, jobs = [], selectedId = null, currentFilter = 'queue', currentTab = 'description', currentJob = null, busy = false;
let enhancerQuestions = [];

function toast(m){const el=document.getElementById('toast');el.textContent=m;el.style.display='block';clearTimeout(el._t);el._t=setTimeout(()=>el.style.display='none',3800);}
function esc(s){return String(s||'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));}
function scoreClass(s){ if(s==null) return 'score-badge'; if(s>=80) return 'score-badge score-high'; if(s>=65) return 'score-badge score-mid'; return 'score-badge score-low'; }
function fmtPosted(ts){ if(!ts) return ''; const d=new Date(ts); return isNaN(d.getTime()) ? '' : ' • Posted '+d.toLocaleDateString(undefined,{month:'short',day:'numeric'}); }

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
  populateWizard();
  if(!d.profile.onboarding_complete){ openWizard(); }
  await loadJobs(false);
}

function renderEnhancerQuestions(qs, savedAnswers={}){
  enhancerQuestions = qs && qs.length ? qs : [
    'What is the biggest ambiguous / "blank page" problem you solved in your current or recent role, and what changed because of it?',
    'What forecasting, budgeting, capacity planning, or resource allocation decisions have you owned or influenced?',
    'What tools, dashboards, scripts, or automations (SQL, Python, Excel, BI, AI) have you built and how much time or impact did they drive?',
    'Tell us about a cross-functional project where you wrangled multiple teams or stakeholders to align on a single decision or metric.',
    'What high-impact projects, executive presentations, or competitive analyses did you have to leave off your 1-page resume?'
  ];
  document.getElementById('w-questions').innerHTML = enhancerQuestions.map((q, i) => `
    <div class="field">
      <label>${i+1}. ${esc(q)}</label>
      <textarea class="enh-ans" data-q="${esc(q)}" rows="2" placeholder="Jot rough notes or metrics here...">${esc(savedAnswers[q] || '')}</textarea>
    </div>
  `).join('');
}

function populateWizard(){
  const p = me.profile.profile || {};
  document.getElementById('w-name').value = p.full_name || me.user.full_name || '';
  document.getElementById('w-email').value = p.email || me.user.email || '';
  document.getElementById('w-phone').value = p.phone || '';
  document.getElementById('w-loc').value = p.location || '';
  document.getElementById('w-linkedin').value = p.linkedin || '';
  document.getElementById('w-salary').value = p.desired_salary || '';
  document.getElementById('w-tracks').value = (p.tracks || Object.keys(me.profile.track_resumes || {})).join(', ');
  document.getElementById('w-include').value = (p.include_keywords || []).join(', ');
  document.getElementById('w-exclude').value = (p.exclude_keywords || ['intern', 'internship']).join(', ');
  document.getElementById('w-locs').value = (p.locations || ['Remote', 'United States']).join(', ');
  document.getElementById('w-dossier-extra').value = p.dossier_extra || '';
  document.getElementById('w-resume-status').textContent = me.profile.resume_text ? 'Resume loaded ✓' : '';
  renderEnhancerQuestions(p.enhancer_questions || [], p.enhancer_answers || {});

  const selectedSlugs = new Set((me.profile.companies || []).map(c => `${c.ats}:${c.slug}`));
  const defaultAll = selectedSlugs.size === 0;
  document.getElementById('w-presets').innerHTML = Object.entries(presets).map(([group, list]) => `
    <div class="preset-group">
      <b>${esc(group)}</b>
      <div class="preset-items">
        ${list.map(c => {
          const checked = defaultAll || selectedSlugs.has(`${c.ats}:${c.slug}`);
          return `<label><input type="checkbox" class="co-chk" data-name="${esc(c.name)}" data-ats="${esc(c.ats)}" data-slug="${esc(c.slug)}" ${checked?'checked':''} /> ${esc(c.name)}</label>`;
        }).join('')}
      </div>
    </div>
  `).join('');
}

function openWizard(){ document.getElementById('wizard').style.display='flex'; }
function closeWizard(){ document.getElementById('wizard').style.display='none'; }
function openExtModal(){ document.getElementById('ext-modal').style.display='flex'; }
function closeExtModal(){ document.getElementById('ext-modal').style.display='none'; }

async function uploadAndAutoFill(){
  const fileEl = document.getElementById('w-file');
  if(!fileEl.files.length){ toast('Choose a .pdf or .txt resume file first.'); return; }
  const btn = document.getElementById('btn-autofill');
  btn.disabled = true; btn.textContent = 'Reading resume & generating custom questions...';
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
    if((s.suggested_tracks||[]).length) document.getElementById('w-tracks').value = s.suggested_tracks.join(', ');
    if((s.suggested_target_roles||[]).length) document.getElementById('w-include').value = s.suggested_target_roles.join(', ');
    if((s.suggested_exclude_keywords||[]).length) document.getElementById('w-exclude').value = s.suggested_exclude_keywords.join(', ');
    if((s.suggested_locations||[]).length) document.getElementById('w-locs').value = s.suggested_locations.join(', ');
    if((s.enhancer_questions||[]).length) renderEnhancerQuestions(s.enhancer_questions, {});
    document.getElementById('w-resume-status').textContent = 'Resume parsed & 5 custom questions generated ✓';
    toast('Auto-filled profile & generated 5 Experience Enhancer questions!');
  }catch(e){ toast('Error: '+e.message); }
  finally{ btn.disabled=false; btn.textContent='Upload Resume & Generate Experience Questions'; }
}

async function saveQuestionnaire(){
  const btn = document.getElementById('btn-save-wiz');
  btn.disabled = true; btn.textContent = 'Saving & building your 3 Role-Track 1-page PDFs...';
  try{
    const splitCsv = v => v.split(',').map(x=>x.trim()).filter(Boolean);
    const companies = Array.from(document.querySelectorAll('.co-chk:checked')).map(el => ({
      name: el.dataset.name, ats: el.dataset.ats, slug: el.dataset.slug
    }));
    const answers = {};
    const dossierParts = [];
    document.querySelectorAll('.enh-ans').forEach(el => {
      const q = el.dataset.q, a = el.value.trim();
      if(a){ answers[q] = a; dossierParts.push(`Q: ${q}\\nA: ${a}`); }
    });
    const extra = document.getElementById('w-dossier-extra').value.trim();
    if(extra) dossierParts.push(`Additional Notes:\\n${extra}`);
    const tracks = splitCsv(document.getElementById('w-tracks').value).slice(0, 3);

    await api('/api/profile', {method:'POST', body:JSON.stringify({
      profile: {
        full_name: document.getElementById('w-name').value.trim(),
        email: document.getElementById('w-email').value.trim(),
        phone: document.getElementById('w-phone').value.trim(),
        location: document.getElementById('w-loc').value.trim(),
        linkedin: document.getElementById('w-linkedin').value.trim(),
        desired_salary: document.getElementById('w-salary').value.trim(),
        tracks,
        include_keywords: splitCsv(document.getElementById('w-include').value),
        exclude_keywords: splitCsv(document.getElementById('w-exclude').value),
        locations: splitCsv(document.getElementById('w-locs').value),
        enhancer_questions: enhancerQuestions,
        enhancer_answers: answers,
        dossier_extra: extra,
      },
      dossier_text: dossierParts.join('\\n\\n'),
      companies,
      build_tracks: true,
    })});
    toast('Profile & Role-Track Resume PDFs ready! Click "Discover New Jobs".');
    closeWizard();
    await bootstrap();
  }catch(e){ toast('Error: '+e.message); }
  finally{ btn.disabled=false; btn.textContent='Save Profile & Build My 3 Role-Track PDFs'; }
}

async function loadJobs(keep=true){
  const d = await api('/api/jobs');
  jobs = d.jobs || [];
  const qCnt = jobs.filter(j=>j.status==='queued'||j.status==='prepped').length;
  const appCnt = jobs.filter(j=>j.status==='approved').length;
  const subCnt = jobs.filter(j=>j.status==='submitted').length;
  const intCnt = jobs.filter(j=>j.status==='interviewing').length;
  const offCnt = jobs.filter(j=>j.status==='offer').length;
  const skipCnt = jobs.filter(j=>j.status==='skipped').length;
  document.getElementById('stats-pill').innerHTML = `Queue: <b>${qCnt}</b> &bull; Approved: <b>${appCnt}</b> &bull; Submitted: <b>${subCnt}</b>${intCnt ? ` &bull; Interviews: <b>${intCnt}</b>` : ''}`;
  const labels = {queue:`Queue (${qCnt})`, approved:`Approved (${appCnt})`, submitted:`Submitted (${subCnt})`, interviewing:`Interviewing (${intCnt})`, offer:`Offer (${offCnt})`, skipped:`Skipped (${skipCnt})`, all:`All (${jobs.length})`};
  document.querySelectorAll('#filter-tabs .tab').forEach(b=>{ if(labels[b.dataset.f]) b.textContent = labels[b.dataset.f]; });
  renderList();
  const vis = filtered();
  if(keep && selectedId){ await selectJob(selectedId); }
  else if(!selectedId && vis.length){ await selectJob(vis[0].id); }
}

function setFilter(f){
  currentFilter = f;
  document.querySelectorAll('#filter-tabs .tab').forEach(b=>b.classList.toggle('active', b.dataset.f===f));
  renderList();
}
function filtered(){
  const q = document.getElementById('search').value.trim().toLowerCase();
  return jobs.filter(j=>{
    if(currentFilter==='queue' && j.status!=='queued' && j.status!=='prepped') return false;
    else if(currentFilter!=='all' && currentFilter!=='queue' && j.status!==currentFilter) return false;
    return !q || `${j.company} ${j.role_title} ${j.location}`.toLowerCase().includes(q);
  });
}

function renderList(){
  const list = filtered();
  const el = document.getElementById('job-list');
  if(!list.length){ el.innerHTML='<div style="padding:18px;color:var(--muted);font-size:13px;">No jobs in this tab. Click <b>Discover New Jobs</b> above!</div>'; return; }
  el.innerHTML = list.map(j=>{
    let ev = null;
    try{ ev = j.evaluation_json ? JSON.parse(j.evaluation_json) : null; }catch(e){}
    const topPos = ev && ev.strengths && ev.strengths[0] ? `<div class="hl-pos">+ ${esc(ev.strengths[0].slice(0,78))}${ev.strengths[0].length>78?'…':''}</div>` : '';
    const topNeg = ev && ev.gaps && ev.gaps[0] ? `<div class="hl-neg">− ${esc(ev.gaps[0].slice(0,78))}${ev.gaps[0].length>78?'…':''}</div>` : '';
    return `
    <div class="job-item ${j.id===selectedId?'selected':''}" onclick="selectJob(${j.id})">
      <div class="job-company">
        <span>${esc(j.company)}</span>
        <span>${j.match_score!=null?`<span class="badge ${scoreClass(j.match_score)}">${j.match_score}</span>`:''}<span class="badge b-${esc(j.status)}">${esc(j.status)}</span></span>
      </div>
      <div class="job-title">${esc(j.role_title)}</div>
      <div class="job-loc">${esc(j.location)}${esc(fmtPosted(j.posted_at))}</div>
      ${(topPos||topNeg) ? `<div class="mini-hl">${topPos}${topNeg}</div>` : ''}
    </div>`;
  }).join('');
}

async function selectJob(id){
  selectedId = id; currentTab = 'description'; renderList();
  const d = await api(`/api/jobs/${id}`);
  currentJob = d.job; renderDetail();
}
function setTab(t){ currentTab = t; renderDetail(); }

function renderDetail(){
  if(!currentJob) return;
  const j = currentJob;
  const ev = j.evaluation_json ? JSON.parse(j.evaluation_json) : null;
  const trackNames = Object.keys((me && me.profile && me.profile.track_resumes) || {});
  const track = j.resume_track || trackNames[0] || 'original';
  const t = Date.now();
  const pdfUrl = `/api/jobs/${j.id}/resume.pdf?track=${encodeURIComponent(track)}&t=${t}`;

  let body = '';
  if(currentTab==='description'){
    const whyBox = ev ? `
      <div class="why-card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <b>Why Scored ${ev.match_score}/100</b>
          <span class="badge ${scoreClass(ev.match_score)}">${ev.match_score>=80?'Strong Fit':ev.match_score>=65?'Solid Fit':'Stretch / Low Fit'}</span>
        </div>
        ${(ev.strengths||[]).length ? `<div class="hl-pos"><b>Highlights:</b><ul>${ev.strengths.slice(0,3).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
        ${(ev.gaps||[]).length ? `<div class="hl-neg" style="margin-top:6px;"><b>Watchouts / Gaps:</b><ul>${ev.gaps.slice(0,2).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
      </div>` : '';
    body = `${whyBox}<div class="section"><h2>Job Description</h2><div class="desc-text">${esc(j.description || 'No description loaded.')}</div></div>`;
  } else if(currentTab==='resume'){
    const opts = [...trackNames.map(n=>[n, 'Track: '+n]), ['original', 'Uploaded Master Resume.pdf']];
    body = `<div class="section">
      <h2>Auto-Tagged Role-Track Resume PDF
        <span style="display:flex;gap:8px;align-items:center;">
          <select style="padding:4px 8px;border-radius:6px;border:1px solid var(--border);background:var(--bg);font-size:12px;" onchange="changeTrack(${j.id}, this.value)">
            ${opts.map(([val, lbl])=>`<option value="${esc(val)}" ${track===val?'selected':''}>${esc(lbl)}</option>`).join('')}
          </select>
          <a href="${pdfUrl}" target="_blank"><button class="btn-ghost" style="padding:3px 9px;font-size:11px;" type="button">Download / Open PDF ↗</button></a>
        </span>
      </h2>
      <iframe class="pdf-frame" src="${pdfUrl}"></iframe>
    </div>`;
  } else if(currentTab==='prep'){
    body = `
      <div class="section">
        <h2>Role-Specific Interview Prep Sheet <button class="btn-dark" style="padding:4px 10px;font-size:11px;" ${busy?'disabled':''} onclick="runPrep(${j.id})">${busy ? 'Generating...' : (j.interview_prep ? 'Regenerate Prep' : 'Generate Interview Prep')}</button></h2>
        <div class="desc-text">${esc(j.interview_prep || 'Click "Generate Interview Prep" to get your 30-sec pitch, top 5 likely questions mapped to your real projects, key metrics, and smart questions to ask.')}</div>
      </div>
      <div class="section">
        <h2>My Notes (Recruiter, Referral, Interview Dates) <button class="btn-soft" style="padding:4px 10px;font-size:11px;" onclick="saveNotes(${j.id})">Save Notes</button></h2>
        <textarea id="job-notes" rows="4" style="width:100%;padding:8px 10px;border-radius:8px;border:1px solid var(--border);background:var(--bg);font-family:inherit;font-size:13px;" placeholder="Recruiter name, referral contact, call dates, comp notes...">${esc(j.notes || '')}</textarea>
      </div>`;
  } else {
    body = `${ev ? `<div class="section"><h2>AI Match Score: <b>${ev.match_score}/100</b></h2><p style="font-size:13.5px;margin:0 0 8px 0;">${esc(ev.summary)}</p>
      <div class="hl-pos" style="font-size:13px;"><b>Strengths:</b><ul>${(ev.strengths||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>
      <div class="hl-neg" style="font-size:13px;"><b>Gaps:</b><ul>${(ev.gaps||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div></div>` : '<div class="section"><p style="color:var(--muted);font-size:13px;">Click <b>1. Score &amp; Cover Letter</b> first.</p></div>'}
      ${j.cover_letter ? `<div class="section"><h2>Tailored Cover Letter <button class="btn-ghost" style="padding:3px 9px;font-size:11px;" onclick="copyCover()">Copy</button></h2><div class="desc-text" id="cl-txt">${esc(j.cover_letter)}</div></div>` : ''}`;
  }
  document.getElementById('detail').innerHTML = `
    <div class="detail-header">
      <h1>${esc(j.role_title)}</h1>
      <div class="detail-meta">${esc(j.company)} &bull; ${esc(j.location)}${esc(fmtPosted(j.posted_at))} &bull; <span class="badge b-${esc(j.status)}">${esc(j.status)}</span></div>
      <div class="actions">
        <button class="btn-dark" ${busy?'disabled':''} onclick="runTailor(${j.id})">${busy ? 'Scoring...' : '1. Score & Cover Letter (~4s)'}</button>
        <button class="btn-soft" onclick="setStatus(${j.id}, 'approved', true)">Approve</button>
        <button class="btn-soft" onclick="setStatus(${j.id}, 'submitted', true)">Submitted</button>
        <button class="btn-soft" onclick="setStatus(${j.id}, 'interviewing', false)">Interviewing</button>
        <button class="btn-soft" onclick="setStatus(${j.id}, 'offer', false)">Offer</button>
        <button class="btn-red" onclick="setStatus(${j.id}, 'skipped', true)">Skip / Next</button>
        <a href="${esc(j.url)}" target="_blank" rel="noopener"><button class="btn-ghost" type="button">Apply on Site ↗</button></a>
      </div>
    </div>
    <div class="view-tabs">
      <button class="vtab ${currentTab==='description'?'active':''}" onclick="setTab('description')">Job Description</button>
      <button class="vtab ${currentTab==='resume'?'active':''}" onclick="setTab('resume')">Resume PDF (${esc(track)})</button>
      <button class="vtab ${currentTab==='tailored'?'active':''}" onclick="setTab('tailored')">Score &amp; Cover Letter ${ev?`(${ev.match_score})`:''}</button>
      <button class="vtab ${currentTab==='prep'?'active':''}" onclick="setTab('prep')">Interview Prep &amp; Notes ${j.interview_prep?'✓':''}</button>
    </div>
    ${body}`;
}

function copyCover(){ navigator.clipboard.writeText(document.getElementById('cl-txt')?.innerText||''); toast('Copied cover letter!'); }

async function runScoreAll(){
  const b = document.getElementById('btn-score-all'); b.disabled = true;
  let total = 0;
  try{
    while(true){
      b.textContent = total ? `Scoring... (${total} done)` : 'Scoring batch (10 at once)...';
      const r = await api('/api/score-batch',{method:'POST',body:JSON.stringify({batch_size:10})});
      total += (r.scored || 0);
      await loadJobs(false);
      if(r.errors && r.errors.length && r.scored === 0){ toast('Scoring error: '+r.errors[0]); break; }
      if(!r.remaining || r.scored === 0) break;
    }
    if(total) toast(`Auto-scored ${total} job(s) and ranked highest matches first!`);
  }catch(e){ toast('Score error: '+e.message); }
  finally{ b.disabled=false; b.textContent='Auto-Score New Jobs'; }
}

async function runDiscover(){
  const b = document.getElementById('btn-disc'); b.disabled=true; b.textContent='Scanning boards...';
  try{
    const r = await api('/api/discover',{method:'POST',body:JSON.stringify({limit:40})});
    toast(`Scanned ${r.scanned} roles — added ${r.added} newest matches! Auto-scoring now...`);
    await loadJobs(false);
    b.disabled=false; b.textContent='Discover New Jobs';
    await runScoreAll();
  }catch(e){ toast('Error: '+e.message); b.disabled=false; b.textContent='Discover New Jobs'; }
}

async function runTailor(id){
  busy = true; renderDetail();
  try{
    const r = await api(`/api/jobs/${id}/tailor`,{method:'POST'});
    toast(`Scored ${r.match_score}/100 — Track: ${r.resume_track}`);
    currentTab = 'tailored';
    await loadJobs(true);
  }catch(e){ toast('Error: '+e.message); }
  finally{ busy = false; renderDetail(); }
}

async function changeTrack(id, track){
  await api(`/api/jobs/${id}/track`,{method:'POST',body:JSON.stringify({track})});
  currentJob.resume_track = track;
  toast(`Switched resume track to ${track}`);
  renderDetail();
}

async function runPrep(id){
  busy = true; renderDetail();
  try{
    const r = await api(`/api/jobs/${id}/prep`,{method:'POST',body:'{}'});
    currentJob.interview_prep = r.interview_prep;
    toast('Interview Prep Sheet ready!');
  }catch(e){ toast('Error: '+e.message); }
  finally{ busy = false; renderDetail(); }
}

async function saveNotes(id){
  const notes = document.getElementById('job-notes')?.value || '';
  await api(`/api/jobs/${id}/notes`,{method:'POST',body:JSON.stringify({notes})});
  currentJob.notes = notes;
  toast('Notes saved!');
}

async function setStatus(id, status, moveNext){
  const before = filtered(), idx = before.findIndex(x=>x.id===id);
  const nextCand = before[idx+1] || before[idx-1] || null;
  await api(`/api/jobs/${id}/status`,{method:'POST',body:JSON.stringify({status})});
  toast(`Marked as ${status}`);
  await loadJobs(false);
  if(moveNext){
    const after = filtered();
    const nxt = (nextCand && after.find(x=>x.id===nextCand.id)) || after[Math.min(idx, after.length-1)];
    if(nxt) await selectJob(nxt.id);
  }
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
    uid = int(user["id"])
    body = await req.json()
    profile = body.get("profile") or {}
    dossier_text = str(body.get("dossier_text") or "")
    companies = body.get("companies") or all_default_companies()
    build_tracks = bool(body.get("build_tracks", False))

    store = get_store()
    store.save_profile(
        uid,
        profile=profile,
        dossier_text=dossier_text,
        companies=companies,
        onboarding_complete=True,
    )

    if build_tracks:
        prof_row = store.get_profile(uid)
        resume_text = prof_row.get("resume_text") or ""
        track_names = [t.strip() for t in (profile.get("tracks") or []) if t.strip()][:3]
        if resume_text and track_names:
            ai = GeminiCareerAI()

            def _build_one(tname: str) -> tuple[str, dict[str, Any] | None]:
                try:
                    tr = ai.build_track_resume(
                        track_name=tname,
                        profile=profile,
                        resume_text=resume_text,
                        dossier_text=dossier_text,
                    )
                    return tname, tr.model_dump()
                except Exception:
                    return tname, None

            built: dict[str, Any] = {}
            with ThreadPoolExecutor(max_workers=3) as pool:
                for tname, data in pool.map(_build_one, track_names):
                    if data:
                        built[tname] = data
            if built:
                store.save_profile(uid, track_resumes=built)

    return {"ok": True}


@app.get("/api/jobs")
def api_list_jobs(req: Request) -> dict[str, Any]:
    user = require_user(req)
    return {"jobs": get_store().list_jobs(int(user["id"]))}


@app.get("/api/jobs/{job_id}")
def api_get_job(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    store = get_store()
    job = store.get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.get("description"):
        try:
            desc = fetch_job_description(job["url"])
            store.update_description(uid, job_id, desc)
            job["description"] = desc
        except Exception as exc:
            job["description"] = f"(Could not fetch description automatically: {exc})"
    if not job.get("resume_track"):
        prof = store.get_profile(uid)
        tname = _pick_default_track(job.get("role_title") or "", list((prof.get("track_resumes") or {}).keys()))
        store.update_track(uid, job_id, tname)
        job["resume_track"] = tname
    return {"job": job}


@app.post("/api/jobs/{job_id}/track")
async def api_set_track(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    body = await req.json()
    track = str(body.get("track") or "original")
    get_store().update_track(int(user["id"]), job_id, track)
    return {"ok": True, "resume_track": track}


@app.get("/api/jobs/{job_id}/resume.pdf")
def api_job_pdf(job_id: int, req: Request, track: str = "") -> Response:
    user = require_user(req)
    uid = int(user["id"])
    store = get_store()
    job = store.get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    prof = store.get_profile(uid)
    track_map = prof.get("track_resumes") or {}
    chosen = track or job.get("resume_track") or _pick_default_track(job.get("role_title") or "", list(track_map.keys()))

    if chosen in track_map:
        pdf_bytes = render_resume_pdf_bytes(track_map[chosen])
        safe = chosen.replace(" ", "_").replace("/", "_")
        return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{safe}_Resume.pdf"'})

    if prof.get("resume_pdf_b64"):
        pdf_bytes = base64.b64decode(prof["resume_pdf_b64"])
        return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="Master_Resume.pdf"'})
    raise HTTPException(status_code=404, detail="Upload a PDF resume in My Profile & Enhancer first.")


def _batch_score_user_jobs(store: MultiTenantStore, uid: int, rows: list[dict[str, Any]]) -> tuple[int, list[str]]:
    if not rows:
        return 0, []
    prof_row = store.get_profile(uid)
    if not prof_row.get("resume_text"):
        return 0, ["Upload your resume in My Profile & Enhancer first."]

    def _load_desc(row: dict[str, Any]) -> dict[str, Any]:
        jid = int(row["id"])
        full = store.get_job(uid, jid) or dict(row)
        desc = full.get("description") or ""
        if not desc:
            try:
                desc = fetch_job_description(full["url"])
            except Exception:
                desc = f"{full.get('role_title', '')} at {full.get('company', '')} ({full.get('location', '')})"
        full["description"] = desc
        return full

    with ThreadPoolExecutor(max_workers=10) as pool:
        enriched = list(pool.map(_load_desc, rows))

    by_id = {int(j["id"]): j for j in enriched}
    track_names = list((prof_row.get("track_resumes") or {}).keys())
    try:
        items = GeminiCareerAI().evaluate_batch(
            prof_row.get("profile") or {},
            prof_row.get("resume_text") or "",
            prof_row.get("dossier_text") or "",
            track_names,
            enriched,
        )
    except Exception as exc:
        return 0, [str(exc)]

    scored = 0
    for item in items:
        job = by_id.get(int(item.job_id))
        if not job:
            continue
        track = item.recommended_track if item.recommended_track in track_names else _pick_default_track(job.get("role_title") or "", track_names)
        ev_dict = {
            "company": job.get("company") or "",
            "role_title": job.get("role_title") or "",
            "location": job.get("location") or "",
            "match_score": item.match_score,
            "should_apply": item.should_apply,
            "strengths": item.strengths,
            "gaps": item.gaps,
            "summary": item.summary,
        }
        store.save_score_only(
            uid,
            int(item.job_id),
            match_score=item.match_score,
            summary=item.summary,
            description=job.get("description") or "",
            evaluation_json=json.dumps(ev_dict, ensure_ascii=False),
            resume_track=track,
        )
        scored += 1
    return scored, []


@app.post("/api/discover")
async def api_discover(req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    body = await req.json()
    store = get_store()
    prof_row = store.get_profile(uid)
    prof = prof_row.get("profile") or {}
    companies = prof_row.get("companies") or all_default_companies()
    seen = {j["url"] for j in store.list_jobs(uid)}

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
        if store.insert_discovered(uid, url=m["url"], company=m["company"], role_title=m["title"], location=m["location"], posted_at=m.get("posted_at") or ""):
            added += 1
    return {"scanned": scanned, "added": added}


@app.post("/api/score-batch")
async def api_score_batch(req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    try:
        body = await req.json()
    except Exception:
        body = {}
    batch_size = max(1, min(int(body.get("batch_size", 10)), 12))
    store = get_store()
    unscored = [j for j in store.list_jobs(uid) if j.get("match_score") is None and j.get("status") not in ("skipped", "submitted")]
    to_run = unscored[:batch_size]
    if not to_run:
        return {"scored": 0, "remaining": 0, "errors": []}
    scored, errors = _batch_score_user_jobs(store, uid, to_run)
    return {"scored": scored, "remaining": max(0, len(unscored) - len(to_run)), "errors": errors[:3]}


@app.post("/api/jobs/{job_id}/status")
async def api_status(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    body = await req.json()
    get_store().update_status(int(user["id"]), job_id, str(body.get("status") or "skipped"))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/notes")
async def api_notes(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    body = await req.json()
    get_store().update_notes(int(user["id"]), job_id, str(body.get("notes") or ""))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/prep")
def api_prep(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    store = get_store()
    job = store.get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    prof_row = store.get_profile(uid)
    desc = job.get("description") or fetch_job_description(job["url"])
    prep = GeminiCareerAI().generate_interview_prep(
        prof_row.get("profile") or {},
        prof_row.get("resume_text") or "",
        prof_row.get("dossier_text") or "",
        job.get("company") or "",
        job.get("role_title") or "",
        desc,
    )
    store.save_interview_prep(uid, job_id, prep)
    return {"ok": True, "interview_prep": prep}


@app.post("/api/ext/plan-fill")
async def api_ext_plan_fill(req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    body = await req.json()
    prof_row = get_store().get_profile(uid)
    qa = get_store().get_qa_library(uid)
    plan = GeminiCareerAI().plan_extension_fill(
        prof_row.get("profile") or {},
        prof_row.get("resume_text") or "",
        qa,
        body.get("fields") or [],
        str(body.get("page_title") or ""),
    )
    return plan.model_dump()


@app.get("/api/extension/download")
def api_extension_download() -> Response:
    bundle = Path(__file__).resolve().parent / "extension_bundle" / "job-apply-agent-extension.zip"
    if not bundle.exists():
        raise HTTPException(status_code=404, detail="Extension bundle not found")
    return Response(
        content=bundle.read_bytes(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="job-apply-agent-extension.zip"'},
    )


@app.post("/api/ext/learn-qa")
async def api_ext_learn_qa(req: Request) -> dict[str, Any]:
    user = require_user(req)
    body = await req.json()
    added = get_store().merge_qa_library(int(user["id"]), body.get("answers") or {})
    return {"ok": True, "learned": added}


@app.post("/api/jobs/{job_id}/tailor")
def api_tailor(job_id: int, req: Request) -> dict[str, Any]:
    user = require_user(req)
    uid = int(user["id"])
    store = get_store()
    job = store.get_job(uid, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    prof_row = store.get_profile(uid)
    if not prof_row.get("resume_text"):
        raise HTTPException(status_code=400, detail="Please upload your resume in My Profile & Enhancer first.")

    desc = job.get("description") or fetch_job_description(job["url"])
    ai = GeminiCareerAI()
    ev = ai.evaluate(prof_row["profile"], prof_row["resume_text"], job["url"], desc, dossier_text=prof_row.get("dossier_text") or "")
    cover = ai.tailor_cover(prof_row["profile"], prof_row["resume_text"], desc, ev, dossier_text=prof_row.get("dossier_text") or "")
    track_names = list((prof_row.get("track_resumes") or {}).keys())
    track = job.get("resume_track") or _pick_default_track(ev.role_title or job.get("role_title") or "", track_names)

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
        tailored_resume_json="",
    )
    store.update_track(uid, job_id, track)
    store.increment_tailor_count(uid)
    return {"ok": True, "match_score": ev.match_score, "resume_track": track}


@app.post("/api/cron/morning-refresh")
@app.get("/api/cron/morning-refresh")
def api_cron_morning_refresh(req: Request) -> dict[str, Any]:
    """Scheduled 8:00 AM ET refresh across all onboarded users."""
    cron_secret = (os.getenv("CRON_SECRET") or "").strip()
    if cron_secret:
        if req.headers.get("authorization") != f"Bearer {cron_secret}":
            raise HTTPException(status_code=401, detail="Unauthorized cron invocation")
    elif not req.headers.get("x-vercel-cron") and not current_user_id(req):
        raise HTTPException(status_code=401, detail="Unauthorized")

    store = get_store()
    total_added, total_scored = 0, 0
    for uid in store.list_active_user_ids():
        prof_row = store.get_profile(uid)
        prof = prof_row.get("profile") or {}
        companies = prof_row.get("companies") or all_default_companies()
        seen = {j["url"] for j in store.list_jobs(uid)}
        matches, _ = discover_jobs(
            companies=companies,
            include_keywords=list(prof.get("include_keywords") or []),
            exclude_keywords=list(prof.get("exclude_keywords") or []),
            allowed_locations=list(prof.get("locations") or []),
            seen_urls=seen,
            limit=20,
        )
        for m in matches:
            if store.insert_discovered(uid, url=m["url"], company=m["company"], role_title=m["title"], location=m["location"], posted_at=m.get("posted_at") or ""):
                total_added += 1
        unscored = [j for j in store.list_jobs(uid) if j.get("match_score") is None and j.get("status") not in ("skipped", "submitted")][:10]
        n, _ = _batch_score_user_jobs(store, uid, unscored)
        total_scored += n
    return {"ok": True, "added": total_added, "scored": total_scored}
