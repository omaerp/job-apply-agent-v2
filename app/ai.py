"""Gemini AI engine: resume onboarding auto-fill, job match scoring, cover letters, and 1-page resume tailoring."""

from __future__ import annotations

import json
import os
from typing import Any, TypeVar

from google import genai
from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class OnboardingSuggestion(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin: str = ""
    current_background: str = Field(description="1-2 sentence summary of candidate's current experience")
    suggested_target_roles: list[str] = Field(default_factory=list, description="8-12 target job title keywords including generalist/adjacent roles")
    suggested_exclude_keywords: list[str] = Field(default_factory=list, description="5-8 irrelevant seniority/role words to exclude")
    suggested_locations: list[str] = Field(default_factory=list, description="Preferred cities + Remote")
    suggested_salary_range: str = ""
    suggested_tracks: list[str] = Field(
        default_factory=list,
        description="3 distinct career track names tailored to this user (e.g., ['Strategic Finance', 'Strategy & Operations', 'Chief of Staff'])",
    )
    enhancer_questions: list[str] = Field(
        default_factory=list,
        description=(
            "5 sharp, tailored interview questions specifically about THIS candidate's resume to uncover "
            "hidden projects, metrics, leadership, automation/tools, and cross-functional wins they left off their 1-page resume"
        ),
    )


class BatchScoreItem(BaseModel):
    job_id: int
    match_score: int = Field(ge=0, le=100)
    should_apply: bool
    recommended_track: str = Field(default="", description="Exact track name from the candidate's available tracks")
    strengths: list[str] = Field(default_factory=list, description="2-3 crisp highlight bullets (<=12 words each)")
    gaps: list[str] = Field(default_factory=list, description="1-2 crisp watchout/gap bullets (<=12 words each)")
    summary: str = Field(description="1 concise sentence explaining the score")


class BatchScoreResult(BaseModel):
    scores: list[BatchScoreItem] = Field(default_factory=list)


class ExtFillAction(BaseModel):
    field_id: str
    value: str = ""
    skip: bool = False


class ExtFillPlan(BaseModel):
    actions: list[ExtFillAction] = Field(default_factory=list)
    needs_attention: list[str] = Field(default_factory=list)


class JobEvaluation(BaseModel):
    company: str
    role_title: str
    location: str = "Unspecified"
    match_score: int = Field(ge=0, le=100)
    should_apply: bool
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    summary: str


class TailoredMaterials(BaseModel):
    cover_letter: str
    why_this_company: str


class ResumeRoleEntry(BaseModel):
    title: str
    dates: str


class ResumeExperienceBlock(BaseModel):
    company: str
    location: str
    roles: list[ResumeRoleEntry] = Field(default_factory=list)
    highlight_note: str = ""
    bullets: list[str] = Field(default_factory=list)


class TailoredResume(BaseModel):
    full_name: str
    contact_line: str
    experience: list[ResumeExperienceBlock] = Field(default_factory=list)
    education_school: str = ""
    education_location: str = ""
    education_degree: str = ""
    certifications: list[str] = Field(default_factory=list)
    skills_primary: str = Field(default="", description="Core domain skills")
    skills_tools: str = Field(default="", description="Technical tools & software")
    languages: str = ""


class GeminiCareerAI:
    def __init__(self) -> None:
        api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY environment variable is not configured.")
        self.client = genai.Client(api_key=api_key)
        self.model = (os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()

    def _call(self, *, system: str, prompt: str, schema: type[T]) -> T:
        interaction = self.client.interactions.create(
            model=self.model,
            system_instruction=system,
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema_": schema.model_json_schema(),
            },
        )
        if not interaction.output_text:
            raise RuntimeError("Empty response from Gemini.")
        return schema.model_validate_json(interaction.output_text)

    def suggest_onboarding(self, resume_text: str, career_goal: str = "") -> OnboardingSuggestion:
        return self._call(
            system=(
                "Extract the candidate's real contact info, recommend 8-12 target job keywords (including generalist/adjacent roles), "
                "suggest 3 distinct Role-Track names for their resume library, AND generate 5 targeted 'Experience Enhancer' "
                "questions specifically designed to pull out impactful real projects, metrics, tools, and leadership wins "
                "that didn't fit on their 1-page resume."
            ),
            prompt=f"CAREER GOAL:\n{career_goal or 'Not specified'}\n\nRESUME:\n{resume_text[:12000]}",
            schema=OnboardingSuggestion,
        )

    def evaluate_batch(
        self,
        profile: dict[str, Any],
        resume_text: str,
        dossier_text: str,
        tracks: list[str],
        jobs: list[dict[str, Any]],
    ) -> list[BatchScoreItem]:
        jobs_payload = [
            {
                "job_id": j["id"],
                "company": j.get("company") or "",
                "role_title": j.get("role_title") or "",
                "location": j.get("location") or "",
                "excerpt": (j.get("description") or "")[:2400],
            }
            for j in jobs
        ]
        cand = (
            f"Candidate: {profile.get('full_name', '')} ({profile.get('location', '')})\n"
            f"Goal/Background: {profile.get('current_background', '')}\n"
            f"Resume:\n{resume_text[:3200]}\n\n"
            f"Additional Experience Bank:\n{dossier_text[:3200]}"
        )
        res = self._call(
            system=(
                "You are a candid recruiter batch-scoring multiple jobs for one candidate. "
                "For EVERY job_id, return match_score (0-100), should_apply, recommended_track (pick the best exact match "
                f"from {tracks or ['Primary']}), 2-3 short highlight strengths (<=12 words each), 1-2 short watchouts/gaps "
                "(<=12 words each), and a 1-sentence summary. Be strict on years-of-experience mismatches."
            ),
            prompt=f"CANDIDATE:\n{cand}\n\nJOBS TO SCORE:\n{json.dumps(jobs_payload, ensure_ascii=False)}",
            schema=BatchScoreResult,
        )
        return res.scores

    def evaluate(self, profile: dict[str, Any], resume_text: str, url: str, desc: str, dossier_text: str = "") -> JobEvaluation:
        return self._call(
            system="You are a candid recruiter. Evaluate candidate fit truthfully from 0 to 100 using both resume and experience bank.",
            prompt=(
                f"JOB URL: {url}\n\nJOB DESCRIPTION:\n{desc[:16000]}\n\n"
                f"CANDIDATE PROFILE:\n{json.dumps(profile, indent=2)}\n\nRESUME:\n{resume_text[:10000]}\n\n"
                f"EXPERIENCE BANK:\n{dossier_text[:10000]}"
            ),
            schema=JobEvaluation,
        )

    def tailor_cover(self, profile: dict[str, Any], resume_text: str, desc: str, ev: JobEvaluation, dossier_text: str = "") -> TailoredMaterials:
        return self._call(
            system=(
                "Write a concise, authentic 220-280 word cover letter and short 'Why this company?' answer. "
                "Format the cover letter as 3-4 clean paragraphs separated by blank lines (\\n\\n). Never fabricate experience."
            ),
            prompt=(
                f"ROLE: {ev.role_title} at {ev.company}\nSTRENGTHS: {', '.join(ev.strengths)}\n\n"
                f"JOB DESCRIPTION:\n{desc[:14000]}\n\nRESUME:\n{resume_text[:10000]}\n\n"
                f"EXPERIENCE BANK:\n{dossier_text[:10000]}"
            ),
            schema=TailoredMaterials,
        )

    def build_track_resume(
        self,
        *,
        track_name: str,
        profile: dict[str, Any],
        resume_text: str,
        dossier_text: str,
    ) -> TailoredResume:
        return self._call(
            system=(
                f"Build a crisp, full-page 1-page executive resume tailored for the '{track_name}' career track "
                "using BOTH the candidate's original resume AND their Experience Enhancer answers. STRICT RULES:\n"
                "1. NEVER fabricate employers, titles, dates, degrees, tools, or numbers.\n"
                "2. Preserve all work experience blocks, education, certifications, and skills.\n"
                "3. Select and elevate 7-8 strong bullets (20-30 words each) for the primary role so the resume "
                "fills ~90-96% of 1 US Letter page cleanly without spilling to page 2."
            ),
            prompt=(
                f"TARGET CAREER TRACK: {track_name}\n\n"
                f"PROFILE:\n{json.dumps(profile, indent=2)}\n\n"
                f"ORIGINAL RESUME:\n{resume_text[:10000]}\n\n"
                f"EXPERIENCE ENHANCER ANSWERS (EXTRA REAL PROJECTS):\n{dossier_text[:10000]}"
            ),
            schema=TailoredResume,
        )

    def generate_interview_prep(self, profile: dict[str, Any], resume_text: str, dossier_text: str, company: str, role_title: str, desc: str) -> str:
        interaction = self.client.interactions.create(
            model=self.model,
            system_instruction=(
                "You are an elite interview coach. Produce a sharp, scannable Interview Prep Sheet tailored to THIS "
                "exact company and role, mapping the candidate's REAL projects from their resume & Experience Bank. "
                "Include:\n1. 30-Second Positioning Pitch\n"
                "2. Top 5 Likely Interview Questions + Exact Real Story to Tell\n"
                "3. Key Company/Role Metrics & Concepts to Know\n"
                "4. 3 High-Signal Questions to Ask the Interviewer."
            ),
            input=(
                f"COMPANY: {company}\nROLE: {role_title}\n\nJOB DESCRIPTION:\n{desc[:10000]}\n\n"
                f"RESUME:\n{resume_text[:6000]}\n\nEXPERIENCE BANK:\n{dossier_text[:6000]}"
            ),
        )
        return interaction.output_text or "Could not generate interview prep."

    def plan_extension_fill(self, profile: dict[str, Any], resume_text: str, qa_library: dict[str, str], fields: list[dict[str, Any]], page_title: str = "") -> ExtFillPlan:
        return self._call(
            system=(
                "Map the candidate's truthful profile & learned Q&A library onto visible job application form fields. "
                "PRIORITY: If a field matches LEARNED Q&A LIBRARY, always use that exact answer. "
                "Never fabricate credentials or legal acknowledgments — set skip=true and add the label to needs_attention."
            ),
            prompt=(
                f"PAGE: {page_title}\nLEARNED Q&A LIBRARY:\n{json.dumps(qa_library, indent=2)}\n\n"
                f"PROFILE:\n{json.dumps(profile, indent=2)}\n\nRESUME EXCERPT:\n{resume_text[:4000]}\n\n"
                f"FORM FIELDS:\n{json.dumps(fields[:60], indent=2)}"
            ),
            schema=ExtFillPlan,
        )
