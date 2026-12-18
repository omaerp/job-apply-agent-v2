"""Public ATS job discovery (Greenhouse, Ashby, Lever) and clean job description extraction."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html import unescape
from typing import Any

import requests

USER_AGENT = "job-apply-agent-v2/0.1"
REQUEST_TIMEOUT = 15


def _norm_ts(raw: Any) -> str:
    if raw is None or raw == "":
        return ""
    if isinstance(raw, (int, float)):
        secs = raw / 1000.0 if raw > 1e12 else float(raw)
        try:
            return datetime.fromtimestamp(secs, tz=timezone.utc).isoformat(timespec="seconds")
        except Exception:
            return ""
    s = str(raw).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return s[:19]


def _fetch_greenhouse(company: str, slug: str) -> list[dict[str, str]]:
    r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return [
        {
            "company": company,
            "title": item.get("title") or "",
            "location": (item.get("location") or {}).get("name") or "",
            "url": item.get("absolute_url") or "",
            "posted_at": _norm_ts(item.get("first_published") or item.get("updated_at")),
        }
        for item in r.json().get("jobs", [])
    ]


def _fetch_ashby(company: str, slug: str) -> list[dict[str, str]]:
    r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    out = []
    for item in r.json().get("jobs", []):
        loc = item.get("location") or ""
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)".strip()
        out.append({
            "company": company,
            "title": item.get("title") or "",
            "location": loc,
            "url": item.get("jobUrl") or item.get("applyUrl") or "",
            "posted_at": _norm_ts(item.get("publishedAt") or item.get("updatedAt")),
        })
    return out


def _fetch_lever(company: str, slug: str) -> list[dict[str, str]]:
    r = requests.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    data = r.json()
    return [
        {
            "company": company,
            "title": item.get("text") or "",
            "location": (item.get("categories") or {}).get("location") or "",
            "url": item.get("hostedUrl") or item.get("applyUrl") or "",
            "posted_at": _norm_ts(item.get("createdAt")),
        }
        for item in (data if isinstance(data, list) else [])
    ]


def _fetch_remotive() -> list[dict[str, str]]:
    try:
        r = requests.get("https://remotive.com/api/remote-jobs?limit=150", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        return [
            {
                "company": item.get("company_name") or "Remote",
                "title": item.get("title") or "",
                "location": item.get("candidate_required_location") or "Remote",
                "url": item.get("url") or "",
                "posted_at": _norm_ts(item.get("publication_date")),
            }
            for item in r.json().get("jobs", [])
        ]
    except Exception:
        return []


def _fetch_remoteok() -> list[dict[str, str]]:
    try:
        r = requests.get("https://remoteok.com/api", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        data = r.json()
        out: list[dict[str, str]] = []
        for item in data[1:151] if isinstance(data, list) else []:
            if not isinstance(item, dict) or not item.get("position"):
                continue
            out.append(
                {
                    "company": item.get("company") or "Remote",
                    "title": item.get("position") or "",
                    "location": item.get("location") or "Remote",
                    "url": item.get("apply_url") or item.get("url") or "",
                    "posted_at": _norm_ts(item.get("date") or item.get("epoch")),
                }
            )
        return out
    except Exception:
        return []


def _fetch_one(entry: dict[str, Any]) -> tuple[str, list[dict[str, str]], str | None]:
    name = str(entry.get("name") or entry.get("slug") or "Unknown")
    ats = str(entry.get("ats") or "").strip().lower()
    slug = str(entry.get("slug") or "").strip()
    try:
        if ats == "greenhouse":
            return name, _fetch_greenhouse(name, slug), None
        if ats == "ashby":
            return name, _fetch_ashby(name, slug), None
        if ats == "lever":
            return name, _fetch_lever(name, slug), None
        return name, [], f"Unsupported ATS: {ats}"
    except Exception as exc:
        return name, [], str(exc)


def discover_jobs(
    *,
    companies: list[dict[str, Any]],
    include_keywords: list[str],
    exclude_keywords: list[str],
    allowed_locations: list[str],
    seen_urls: set[str],
    limit: int = 40,
) -> tuple[list[dict[str, str]], int]:
    matches: list[dict[str, str]] = []
    scanned = 0
    local_seen = set(seen_urls)
    seen_title_keys: set[tuple[str, str]] = set()

    with ThreadPoolExecutor(max_workers=14) as pool:
        futs = [pool.submit(_fetch_one, c) for c in companies]
        futs.append(pool.submit(lambda: ("Remotive", _fetch_remotive(), None)))
        futs.append(pool.submit(lambda: ("RemoteOK", _fetch_remoteok(), None)))
        for fut in as_completed(futs):
            _, jobs, err = fut.result()
            if err:
                continue
            scanned += len(jobs)
            for j in jobs:
                url = j["url"].strip()
                if not url or url in local_seen:
                    continue
                tl = j["title"].lower()
                tkey = (j["company"].lower(), re.sub(r"[^a-z0-9]+", " ", tl).strip())
                if tkey in seen_title_keys:
                    continue
                if any(b.lower() in tl for b in exclude_keywords if b.strip()):
                    continue
                if include_keywords and not any(k.lower() in tl for k in include_keywords if k.strip()):
                    continue
                loc_l = j["location"].lower()
                if allowed_locations and loc_l and not any(a.lower() in loc_l for a in allowed_locations if a.strip()):
                    continue
                local_seen.add(url)
                seen_title_keys.add(tkey)
                matches.append(j)

    matches.sort(key=lambda x: (x.get("posted_at") or "", x["company"].lower()), reverse=True)
    return matches[:limit], scanned


def _html_to_text(raw_html: str) -> str:
    text = unescape(raw_html)
    text = re.sub(r"(?is)<(script|style|noscript|svg|nav|header|footer|form|aside)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|h1|h2|h3|h4|tr|section|article)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "• ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = re.sub(r"[\ue000-\uf8ff]", "", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    noise = {"apply", "apply now", "apply for this job", "share", "back to jobs", "cookie settings", "accept all"}
    cleaned = "\n".join(ln for ln in lines if ln and ln.lower() not in noise)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def fetch_job_description(url: str) -> str:
    gh_match = re.search(r"greenhouse\.io/([^/?#]+)/jobs/(\d+)", url)
    if not gh_match:
        gh_jid = re.search(r"[?&]gh_jid=(\d+)", url)
        if gh_jid and "airbnb.com" in url:
            gh_match = ("airbnb", gh_jid.group(1))
    if gh_match:
        board, job_id = (gh_match.group(1), gh_match.group(2)) if hasattr(gh_match, "group") else gh_match
        try:
            r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            if r.ok and r.json().get("content"):
                return _html_to_text(r.json()["content"])[:16000]
        except Exception:
            pass

    ashby_match = re.search(r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-fA-F-]+)", url)
    if ashby_match:
        board, job_id = ashby_match.group(1), ashby_match.group(2)
        try:
            r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            if r.ok:
                for item in r.json().get("jobs", []):
                    if item.get("id") == job_id or (item.get("jobUrl") and job_id in item["jobUrl"]):
                        if item.get("descriptionPlain"):
                            return item["descriptionPlain"].strip()[:16000]
                        if item.get("descriptionHtml"):
                            return _html_to_text(item["descriptionHtml"])[:16000]
        except Exception:
            pass

    lever_match = re.search(r"jobs\.lever\.co/([^/?#]+)/([0-9a-fA-F-]+)", url)
    if lever_match:
        board, job_id = lever_match.group(1), lever_match.group(2)
        try:
            r = requests.get(f"https://api.lever.co/v0/postings/{board}/{job_id}", timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            if r.ok:
                d = r.json()
                parts = [d.get("descriptionPlain") or ""]
                for lst in d.get("lists", []):
                    parts.append(f"\n{lst.get('text', '')}\n" + _html_to_text(lst.get("content", "")))
                if d.get("additionalPlain"):
                    parts.append(d["additionalPlain"])
                combined = "\n\n".join(p.strip() for p in parts if p and p.strip())
                if combined:
                    return combined[:16000]
        except Exception:
            pass

    r = requests.get(url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    m = re.search(r"(?is)<main[^>]*>(.*?)</main>", r.text) or re.search(r"(?is)<article[^>]*>(.*?)</article>", r.text)
    return _html_to_text(m.group(1) if m else r.text)[:16000]
