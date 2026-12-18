"""Curated public ATS company presets (55+ top companies) for v2 onboarding."""

from __future__ import annotations

COMPANY_PRESETS: dict[str, list[dict[str, str]]] = {
    "AI & Frontier Tech": [
        {"name": "OpenAI", "ats": "ashby", "slug": "openai"},
        {"name": "Anthropic", "ats": "greenhouse", "slug": "anthropic"},
        {"name": "Perplexity", "ats": "ashby", "slug": "perplexity"},
        {"name": "Scale AI", "ats": "greenhouse", "slug": "scaleai"},
        {"name": "Databricks", "ats": "greenhouse", "slug": "databricks"},
        {"name": "Harvey", "ats": "ashby", "slug": "harvey"},
        {"name": "ElevenLabs", "ats": "ashby", "slug": "elevenlabs"},
        {"name": "Cohere", "ats": "ashby", "slug": "cohere"},
        {"name": "Cursor (Anysphere)", "ats": "ashby", "slug": "anysphere"},
        {"name": "Modal", "ats": "ashby", "slug": "modal"},
        {"name": "Mistral AI", "ats": "lever", "slug": "mistral"},
        {"name": "Anduril", "ats": "greenhouse", "slug": "andurilindustries"},
        {"name": "Palantir", "ats": "lever", "slug": "palantir"},
        {"name": "Glean", "ats": "greenhouse", "slug": "gleanwork"},
        {"name": "Sierra", "ats": "ashby", "slug": "sierra"},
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
        {"name": "Affirm", "ats": "greenhouse", "slug": "affirm"},
        {"name": "Carta", "ats": "ashby", "slug": "carta"},
        {"name": "Gusto", "ats": "greenhouse", "slug": "gusto"},
        {"name": "Rippling", "ats": "greenhouse", "slug": "rippling"},
        {"name": "Ripple", "ats": "greenhouse", "slug": "ripple"},
        {"name": "Navan", "ats": "greenhouse", "slug": "navan"},
        {"name": "Bilt", "ats": "ashby", "slug": "bilt"},
        {"name": "Rho", "ats": "ashby", "slug": "rho"},
        {"name": "Kalshi", "ats": "ashby", "slug": "kalshi"},
    ],
    "SaaS, Cloud & Consumer Tech": [
        {"name": "Figma", "ats": "greenhouse", "slug": "figma"},
        {"name": "Notion", "ats": "ashby", "slug": "notion"},
        {"name": "Airbnb", "ats": "greenhouse", "slug": "airbnb"},
        {"name": "Cloudflare", "ats": "greenhouse", "slug": "cloudflare"},
        {"name": "Vercel", "ats": "greenhouse", "slug": "vercel"},
        {"name": "Deel", "ats": "ashby", "slug": "deel"},
        {"name": "Linear", "ats": "ashby", "slug": "linear"},
        {"name": "Airtable", "ats": "greenhouse", "slug": "airtable"},
        {"name": "Retool", "ats": "greenhouse", "slug": "retool"},
        {"name": "Asana", "ats": "greenhouse", "slug": "asana"},
        {"name": "Dropbox", "ats": "greenhouse", "slug": "dropbox"},
        {"name": "Datadog", "ats": "greenhouse", "slug": "datadog"},
        {"name": "MongoDB", "ats": "greenhouse", "slug": "mongodb"},
        {"name": "Vanta", "ats": "ashby", "slug": "vanta"},
        {"name": "Pinterest", "ats": "greenhouse", "slug": "pinterest"},
        {"name": "Reddit", "ats": "greenhouse", "slug": "reddit"},
        {"name": "Instacart", "ats": "greenhouse", "slug": "instacart"},
        {"name": "Lyft", "ats": "greenhouse", "slug": "lyft"},
        {"name": "Discord", "ats": "greenhouse", "slug": "discord"},
        {"name": "Duolingo", "ats": "greenhouse", "slug": "duolingo"},
        {"name": "Flexport", "ats": "greenhouse", "slug": "flexport"},
        {"name": "Whatnot", "ats": "ashby", "slug": "whatnot"},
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
