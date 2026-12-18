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
    suggested_target_roles: list[str] = Field(default_factory=list, description="5-7 target job title keywords")
    suggested_exclude_keywords: list[str] = Field(default_factory=list, description="5-8 irrelevant seniority/role words to exclude")
    suggested_locations: list[str] = Field(default_factory=list, description="Preferred cities + Remote")
    suggested_salary_range: str = ""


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
            system="Extract the candidate's real contact info and recommend tailored job-search keywords based on their resume and career goal.",
            prompt=f"CAREER GOAL:\n{career_goal or 'Not specified'}\n\nRESUME:\n{resume_text[:12000]}",
            schema=OnboardingSuggestion,
        )

    def evaluate(self, profile: dict[str, Any], resume_text: str, url: str, desc: str) -> JobEvaluation:
        return self._call(
            system="You are a candid recruiter. Evaluate candidate fit truthfully from 0 to 100.",
            prompt=(
                f"JOB URL: {url}\n\nJOB DESCRIPTION:\n{desc[:16000]}\n\n"
                f"CANDIDATE PROFILE:\n{json.dumps(profile, indent=2)}\n\nRESUME:\n{resume_text[:10000]}"
            ),
            schema=JobEvaluation,
        )

    def tailor_cover(self, profile: dict[str, Any], resume_text: str, desc: str, ev: JobEvaluation) -> TailoredMaterials:
        return self._call(
            system="Write a concise, authentic 200-280 word cover letter and short 'Why this company?' answer. Never fabricate experience.",
            prompt=(
                f"ROLE: {ev.role_title} at {ev.company}\nSTRENGTHS: {', '.join(ev.strengths)}\n\n"
                f"JOB DESCRIPTION:\n{desc[:14000]}\n\nRESUME:\n{resume_text[:10000]}"
            ),
            schema=TailoredMaterials,
        )

    def tailor_resume(self, profile: dict[str, Any], resume_text: str, desc: str, ev: JobEvaluation) -> TailoredResume:
        return self._call(
            system=(
                "Tailor this 1-page executive resume for the target role. NEVER fabricate employers, titles, "
                "dates, degrees, tools, or numbers. Reorder and sharpen existing bullets so the most relevant "
                "impact leads at the top and the resume fits cleanly on 1 page."
            ),
            prompt=(
                f"TARGET ROLE: {ev.role_title} at {ev.company}\nSTRENGTHS: {', '.join(ev.strengths)}\n\n"
                f"JOB DESCRIPTION:\n{desc[:14000]}\n\nORIGINAL RESUME:\n{resume_text[:10000]}"
            ),
            schema=TailoredResume,
        )
