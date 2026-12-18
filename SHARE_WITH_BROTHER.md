# Job Apply Agent v2 — Share With Your Brother (or Anyone!)

This folder (`job-apply-agent-v2`) contains **zero personal information** and is built for **multiple users**. Each person creates their own account, uploads their own PDF resume, completes a 2-minute questionnaire (auto-filled by AI from their resume), and gets their own private job feed, match scores, cover letters, and 1-page tailored PDF resumes.

---

## Option 1: Deploy as a Separate Vercel Instance (Easiest — 3 Minutes)

1. Create a new GitHub repository named `job-apply-agent-v2` (can be Private or Public — no personal data is in this folder).
2. Upload all files inside `C:\Users\omaer\.gemini\antigravity\scratch\job-apply-agent-v2` (skip any `.venv` or `local_v2.db`).
3. Go to https://vercel.com/new → Import `job-apply-agent-v2`.
4. Add Environment Variables:
   - `GEMINI_API_KEY` = your Gemini API key
   - `GEMINI_MODEL` = `gemini-3.5-flash-lite`
   - `FREE_TAILOR_LIMIT` = `25` *(adjust anytime to control free-tier usage)*
5. Click **Deploy**, then attach a free **Neon Postgres** database in **Storage → Create Database → Neon** and **Redeploy** once.
6. Send the new `https://job-apply-agent-v2.vercel.app` link to your brother — he clicks **Create Account**, uploads his resume, and he's up and running in 2 minutes!

---

## Option 2: Copy-Paste Prompt (If He Wants to Recreate or Customize It Himself)

Send him this prompt to paste into Antigravity or Gemini:

```text
Build me a multi-user AI Job Application & Resume Tailoring Web App (Python FastAPI + Neon Postgres / SQLite fallback + ReportLab 1-page PDF generator + Google Gemini `google-genai` SDK using `gemini-3.5-flash-lite`), ready to deploy on Vercel's free Hobby plan.

Core features:
1. Multi-user Sign Up / Log In (email + salted PBKDF2 password + signed HttpOnly session cookies) where every user's profile, resume, target companies, and job list are strictly isolated by `user_id`.
2. Interactive 2-Minute Onboarding Questionnaire on first login:
   - Upload a `.pdf` or `.txt` resume → Gemini extracts text and auto-fills contact info, background summary, target role keywords, exclude keywords, preferred locations, and salary range.
   - Curated target company presets (AI, Fintech, SaaS, Healthcare) using public Greenhouse, Ashby, and Lever ATS APIs + ability to add custom companies.
3. Split-pane warm-neutral dashboard:
   - "Discover New Jobs" button scanning the user's selected ATS boards concurrently with keyword/location filtering and deduplication.
   - Clean Job Description viewer (strips nav/header/footer chrome and uses Greenhouse/Ashby/Lever API shortcuts).
   - "Tailor Resume & Score" button: Gemini scores fit (0-100) with strengths & gaps, drafts a tailored cover letter, and generates a truthful, role-specific 1-page executive PDF resume rendered via ReportLab with inline PDF preview and Download button.
   - Status workflow: New / Tailored / Approved / Submitted / Skip & Next.
   - Built-in free-tier tailoring counter (`FREE_TAILOR_LIMIT`) ready for Stripe monetization later.
```
