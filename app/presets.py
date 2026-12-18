"""Curated public ATS company presets (Greenhouse, Ashby, Lever) for quick onboarding."""

from __future__ import annotations

COMPANY_PRESETS: dict[str, list[dict[str, str]]] = {
    "AI & Frontier Tech": [
        {"name": "OpenAI", "ats": "ashby", "slug": "openai"},
        {"name": "Anthropic", "ats": "greenhouse", "slug": "anthropic"},
        {"name": "Perplexity", "ats": "ashby", "slug": "perplexity"},
        {"name": "Scale AI", "ats": "greenhouse", "slug": "scaleai"},
        {"name": "Databricks", "ats": "greenhouse", "slug": "databricks"},
        {"name": "Harvey", "ats": "ashby", "slug": "harvey"},
    ],
    "Fintech & Payments": [
        {"name": "Stripe", "ats": "greenhouse", "slug": "stripe"},
        {"name": "Ramp", "ats": "ashby", "slug": "ramp"},
        {"name": "Plaid", "ats": "ashby", "slug": "plaid"},
        {"name": "Brex", "ats": "greenhouse", "slug": "brex"},
        {"name": "Coinbase", "ats": "greenhouse", "slug": "coinbase"},
        {"name": "Robinhood", "ats": "greenhouse", "slug": "robinhood"},
        {"name": "Chime", "ats": "greenhouse", "slug": "chime"},
        {"name": "Mercury", "ats": "greenhouse", "slug": "mercury"},
    ],
    "SaaS, Cloud & Consumer Tech": [
        {"name": "Figma", "ats": "greenhouse", "slug": "figma"},
        {"name": "Notion", "ats": "ashby", "slug": "notion"},
        {"name": "Airbnb", "ats": "greenhouse", "slug": "airbnb"},
        {"name": "Cloudflare", "ats": "greenhouse", "slug": "cloudflare"},
        {"name": "Vercel", "ats": "greenhouse", "slug": "vercel"},
        {"name": "Deel", "ats": "ashby", "slug": "deel"},
        {"name": "Linear", "ats": "ashby", "slug": "linear"},
    ],
    "Healthcare & BioTech": [
        {"name": "Tempus", "ats": "greenhouse", "slug": "tempus"},
        {"name": "Ro", "ats": "greenhouse", "slug": "ro"},
        {"name": "Hims & Hers", "ats": "greenhouse", "slug": "himshers"},
        {"name": "Spring Health", "ats": "greenhouse", "slug": "springhealth"},
    ],
}


def all_default_companies() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for group in COMPANY_PRESETS.values():
        out.extend(group)
    return out
