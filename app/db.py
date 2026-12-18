"""Multi-tenant dual-backend storage: Postgres (Neon/Vercel) in cloud, SQLite locally."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _database_url() -> str | None:
    for key in ("DATABASE_URL", "POSTGRES_URL", "POSTGRES_PRISMA_URL"):
        val = (os.getenv(key) or "").strip()
        if val:
            return val
    return None


class MultiTenantStore:
    def __init__(self, sqlite_path: Path | None = None) -> None:
        self.pg_url = _database_url()
        self.sqlite_path = sqlite_path or (Path("/tmp/local_v2.db") if os.getenv("VERCEL") else Path("local_v2.db"))
        self._init_schema()

    @property
    def is_postgres(self) -> bool:
        return bool(self.pg_url and psycopg is not None)

    def _pg_conn(self):
        assert psycopg is not None and self.pg_url is not None
        return psycopg.connect(self.pg_url, row_factory=dict_row, autocommit=True)

    def _sq_conn(self) -> sqlite3.Connection:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        if self.is_postgres:
            with self._pg_conn() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        email TEXT UNIQUE NOT NULL,
                        password_salt TEXT NOT NULL,
                        password_hash TEXT NOT NULL,
                        full_name TEXT NOT NULL DEFAULT '',
                        plan TEXT NOT NULL DEFAULT 'free',
                        tailor_count INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS profiles (
                        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                        profile_json TEXT NOT NULL DEFAULT '{}',
                        resume_text TEXT NOT NULL DEFAULT '',
                        resume_pdf_b64 TEXT NOT NULL DEFAULT '',
                        dossier_text TEXT NOT NULL DEFAULT '',
                        track_resumes_json TEXT NOT NULL DEFAULT '{}',
                        companies_json TEXT NOT NULL DEFAULT '[]',
                        onboarding_complete INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL
                    );
                    """
                )
                conn.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS dossier_text TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS track_resumes_json TEXT NOT NULL DEFAULT '{}'")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS jobs (
                        id SERIAL PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        url TEXT NOT NULL,
                        company TEXT NOT NULL DEFAULT '',
                        role_title TEXT NOT NULL DEFAULT '',
                        location TEXT NOT NULL DEFAULT '',
                        match_score INTEGER,
                        status TEXT NOT NULL DEFAULT 'queued',
                        resume_track TEXT NOT NULL DEFAULT '',
                        posted_at TEXT NOT NULL DEFAULT '',
                        notes TEXT NOT NULL DEFAULT '',
                        interview_prep TEXT NOT NULL DEFAULT '',
                        summary TEXT NOT NULL DEFAULT '',
                        description TEXT NOT NULL DEFAULT '',
                        evaluation_json TEXT NOT NULL DEFAULT '',
                        cover_letter TEXT NOT NULL DEFAULT '',
                        tailored_resume_json TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, url)
                    );
                    """
                )
                conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_track TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS posted_at TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS notes TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS interview_prep TEXT NOT NULL DEFAULT ''")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS kv_store (
                        k TEXT PRIMARY KEY,
                        v TEXT NOT NULL
                    );
                    """
                )
        else:
            with self._sq_conn() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        email TEXT UNIQUE NOT NULL,
                        password_salt TEXT NOT NULL,
                        password_hash TEXT NOT NULL,
                        full_name TEXT NOT NULL DEFAULT '',
                        plan TEXT NOT NULL DEFAULT 'free',
                        tailor_count INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS profiles (
                        user_id INTEGER PRIMARY KEY,
                        profile_json TEXT NOT NULL DEFAULT '{}',
                        resume_text TEXT NOT NULL DEFAULT '',
                        resume_pdf_b64 TEXT NOT NULL DEFAULT '',
                        dossier_text TEXT NOT NULL DEFAULT '',
                        track_resumes_json TEXT NOT NULL DEFAULT '{}',
                        companies_json TEXT NOT NULL DEFAULT '[]',
                        onboarding_complete INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS jobs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        url TEXT NOT NULL,
                        company TEXT NOT NULL DEFAULT '',
                        role_title TEXT NOT NULL DEFAULT '',
                        location TEXT NOT NULL DEFAULT '',
                        match_score INTEGER,
                        status TEXT NOT NULL DEFAULT 'queued',
                        resume_track TEXT NOT NULL DEFAULT '',
                        posted_at TEXT NOT NULL DEFAULT '',
                        notes TEXT NOT NULL DEFAULT '',
                        interview_prep TEXT NOT NULL DEFAULT '',
                        summary TEXT NOT NULL DEFAULT '',
                        description TEXT NOT NULL DEFAULT '',
                        evaluation_json TEXT NOT NULL DEFAULT '',
                        cover_letter TEXT NOT NULL DEFAULT '',
                        tailored_resume_json TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE(user_id, url)
                    );
                    CREATE TABLE IF NOT EXISTS kv_store (
                        k TEXT PRIMARY KEY,
                        v TEXT NOT NULL
                    );
                    """
                )

    def _exec(self, pg_sql: str, sq_sql: str, params: tuple[Any, ...] = (), fetch: str = "none") -> Any:
        if self.is_postgres:
            with self._pg_conn() as conn:
                cur = conn.execute(pg_sql, params)
                if fetch == "one":
                    row = cur.fetchone()
                    return dict(row) if row else None
                if fetch == "all":
                    return [dict(r) for r in cur.fetchall()]
                return None
        with self._sq_conn() as conn:
            cur = conn.execute(sq_sql, params)
            if fetch == "one":
                row = cur.fetchone()
                return dict(row) if row else None
            if fetch == "all":
                return [dict(r) for r in cur.fetchall()]
            return None

    # --- KV ---

    def get_kv(self, key: str, default: Any = None) -> Any:
        row = self._exec("SELECT v FROM kv_store WHERE k = %s", "SELECT v FROM kv_store WHERE k = ?", (key,), fetch="one")
        if not row:
            return default
        try:
            return json.loads(row["v"])
        except Exception:
            return default

    def set_kv(self, key: str, value: Any) -> None:
        raw = json.dumps(value, ensure_ascii=False)
        self._exec(
            "INSERT INTO kv_store (k, v) VALUES (%s, %s) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v",
            "INSERT INTO kv_store (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (key, raw),
        )

    # --- Users ---

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        return self._exec(
            "SELECT * FROM users WHERE email = %s",
            "SELECT * FROM users WHERE email = ?",
            (email.strip().lower(),),
            fetch="one",
        )

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        return self._exec(
            "SELECT * FROM users WHERE id = %s",
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
            fetch="one",
        )

    def create_user(self, *, email: str, password_salt: str, password_hash: str, full_name: str = "") -> dict[str, Any]:
        now = _utc_now()
        email_norm = email.strip().lower()
        if self.is_postgres:
            row = self._exec(
                "INSERT INTO users (email, password_salt, password_hash, full_name, plan, tailor_count, created_at) "
                "VALUES (%s, %s, %s, %s, 'free', 0, %s) RETURNING *",
                "",
                (email_norm, password_salt, password_hash, full_name.strip(), now),
                fetch="one",
            )
            assert row is not None
            return row
        with self._sq_conn() as conn:
            cur = conn.execute(
                "INSERT INTO users (email, password_salt, password_hash, full_name, plan, tailor_count, created_at) "
                "VALUES (?, ?, ?, ?, 'free', 0, ?)",
                (email_norm, password_salt, password_hash, full_name.strip(), now),
            )
            uid = int(cur.lastrowid)
        user = self.get_user_by_id(uid)
        assert user is not None
        return user

    def increment_tailor_count(self, user_id: int) -> None:
        self._exec(
            "UPDATE users SET tailor_count = tailor_count + 1 WHERE id = %s",
            "UPDATE users SET tailor_count = tailor_count + 1 WHERE id = ?",
            (user_id,),
        )

    # --- Profiles (Questionnaire + Resume + Target Companies) ---

    def list_active_user_ids(self) -> list[int]:
        rows = self._exec(
            "SELECT user_id FROM profiles WHERE onboarding_complete = 1",
            "SELECT user_id FROM profiles WHERE onboarding_complete = 1",
            fetch="all",
        )
        return [int(r["user_id"]) for r in rows]

    def get_profile(self, user_id: int) -> dict[str, Any]:
        row = self._exec(
            "SELECT * FROM profiles WHERE user_id = %s",
            "SELECT * FROM profiles WHERE user_id = ?",
            (user_id,),
            fetch="one",
        )
        if not row:
            return {
                "user_id": user_id,
                "profile": {},
                "resume_text": "",
                "dossier_text": "",
                "track_resumes": {},
                "has_resume_pdf": False,
                "companies": [],
                "onboarding_complete": False,
            }
        return {
            "user_id": user_id,
            "profile": json.loads(row["profile_json"] or "{}"),
            "resume_text": row["resume_text"] or "",
            "resume_pdf_b64": row["resume_pdf_b64"] or "",
            "dossier_text": row.get("dossier_text") or "",
            "track_resumes": json.loads(row.get("track_resumes_json") or "{}"),
            "has_resume_pdf": bool(row["resume_pdf_b64"]),
            "companies": json.loads(row["companies_json"] or "[]"),
            "onboarding_complete": bool(row["onboarding_complete"]),
        }

    def save_profile(
        self,
        user_id: int,
        *,
        profile: dict[str, Any] | None = None,
        resume_text: str | None = None,
        resume_pdf_b64: str | None = None,
        dossier_text: str | None = None,
        track_resumes: dict[str, Any] | None = None,
        companies: list[dict[str, str]] | None = None,
        onboarding_complete: bool | None = None,
    ) -> None:
        existing = self.get_profile(user_id)
        p_json = json.dumps(profile if profile is not None else existing["profile"], ensure_ascii=False)
        r_text = resume_text if resume_text is not None else existing["resume_text"]
        r_b64 = resume_pdf_b64 if resume_pdf_b64 is not None else existing.get("resume_pdf_b64", "")
        d_text = dossier_text if dossier_text is not None else existing.get("dossier_text", "")
        t_json = json.dumps(track_resumes if track_resumes is not None else existing.get("track_resumes", {}), ensure_ascii=False)
        c_json = json.dumps(companies if companies is not None else existing["companies"], ensure_ascii=False)
        ob = int(onboarding_complete if onboarding_complete is not None else existing["onboarding_complete"])
        now = _utc_now()
        self._exec(
            """
            INSERT INTO profiles (user_id, profile_json, resume_text, resume_pdf_b64, dossier_text, track_resumes_json, companies_json, onboarding_complete, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
              profile_json = EXCLUDED.profile_json,
              resume_text = EXCLUDED.resume_text,
              resume_pdf_b64 = EXCLUDED.resume_pdf_b64,
              dossier_text = EXCLUDED.dossier_text,
              track_resumes_json = EXCLUDED.track_resumes_json,
              companies_json = EXCLUDED.companies_json,
              onboarding_complete = EXCLUDED.onboarding_complete,
              updated_at = EXCLUDED.updated_at
            """,
            """
            INSERT INTO profiles (user_id, profile_json, resume_text, resume_pdf_b64, dossier_text, track_resumes_json, companies_json, onboarding_complete, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
              profile_json = excluded.profile_json,
              resume_text = excluded.resume_text,
              resume_pdf_b64 = excluded.resume_pdf_b64,
              dossier_text = excluded.dossier_text,
              track_resumes_json = excluded.track_resumes_json,
              companies_json = excluded.companies_json,
              onboarding_complete = excluded.onboarding_complete,
              updated_at = excluded.updated_at
            """,
            (user_id, p_json, r_text, r_b64, d_text, t_json, c_json, ob, now),
        )

    # --- Jobs (scoped strictly by user_id) ---

    def list_jobs(self, user_id: int) -> list[dict[str, Any]]:
        return self._exec(
            "SELECT id, url, company, role_title, location, match_score, status, resume_track, posted_at, summary, evaluation_json, created_at, updated_at "
            "FROM jobs WHERE user_id = %s ORDER BY match_score DESC NULLS LAST, posted_at DESC, updated_at DESC",
            "SELECT id, url, company, role_title, location, match_score, status, resume_track, posted_at, summary, evaluation_json, created_at, updated_at "
            "FROM jobs WHERE user_id = ? ORDER BY (match_score IS NULL), match_score DESC, posted_at DESC, updated_at DESC",
            (user_id,),
            fetch="all",
        )

    def get_job(self, user_id: int, job_id: int) -> dict[str, Any] | None:
        return self._exec(
            "SELECT * FROM jobs WHERE user_id = %s AND id = %s",
            "SELECT * FROM jobs WHERE user_id = ? AND id = ?",
            (user_id, job_id),
            fetch="one",
        )

    def insert_discovered(self, user_id: int, *, url: str, company: str, role_title: str, location: str, posted_at: str = "") -> bool:
        existing = self._exec(
            "SELECT id FROM jobs WHERE user_id = %s AND url = %s",
            "SELECT id FROM jobs WHERE user_id = ? AND url = ?",
            (user_id, url),
            fetch="one",
        )
        if existing:
            return False
        now = _utc_now()
        self._exec(
            "INSERT INTO jobs (user_id, url, company, role_title, location, posted_at, status, created_at, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, 'queued', %s, %s) ON CONFLICT (user_id, url) DO NOTHING",
            "INSERT OR IGNORE INTO jobs (user_id, url, company, role_title, location, posted_at, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
            (user_id, url, company, role_title, location, posted_at, now, now),
        )
        return True

    def update_track(self, user_id: int, job_id: int, track: str) -> None:
        self._exec(
            "UPDATE jobs SET resume_track = %s, updated_at = %s WHERE user_id = %s AND id = %s",
            "UPDATE jobs SET resume_track = ?, updated_at = ? WHERE user_id = ? AND id = ?",
            (track, _utc_now(), user_id, job_id),
        )

    def save_score_only(
        self,
        user_id: int,
        job_id: int,
        *,
        match_score: int,
        summary: str,
        description: str,
        evaluation_json: str,
        resume_track: str,
    ) -> None:
        self._exec(
            """
            UPDATE jobs
            SET match_score = %s,
                resume_track = COALESCE(NULLIF(%s, ''), resume_track),
                summary = %s,
                description = COALESCE(NULLIF(%s, ''), description),
                evaluation_json = %s,
                updated_at = %s
            WHERE user_id = %s AND id = %s
            """,
            """
            UPDATE jobs
            SET match_score = ?,
                resume_track = COALESCE(NULLIF(?, ''), resume_track),
                summary = ?,
                description = COALESCE(NULLIF(?, ''), description),
                evaluation_json = ?,
                updated_at = ?
            WHERE user_id = ? AND id = ?
            """,
            (match_score, resume_track, summary, description, evaluation_json, _utc_now(), user_id, job_id),
        )

    def update_description(self, user_id: int, job_id: int, description: str) -> None:
        self._exec(
            "UPDATE jobs SET description = %s, updated_at = %s WHERE user_id = %s AND id = %s",
            "UPDATE jobs SET description = ?, updated_at = ? WHERE user_id = ? AND id = ?",
            (description, _utc_now(), user_id, job_id),
        )

    def update_status(self, user_id: int, job_id: int, status: str) -> None:
        self._exec(
            "UPDATE jobs SET status = %s, updated_at = %s WHERE user_id = %s AND id = %s",
            "UPDATE jobs SET status = ?, updated_at = ? WHERE user_id = ? AND id = ?",
            (status, _utc_now(), user_id, job_id),
        )

    def update_notes(self, user_id: int, job_id: int, notes: str) -> None:
        self._exec(
            "UPDATE jobs SET notes = %s, updated_at = %s WHERE user_id = %s AND id = %s",
            "UPDATE jobs SET notes = ?, updated_at = ? WHERE user_id = ? AND id = ?",
            (notes, _utc_now(), user_id, job_id),
        )

    def save_interview_prep(self, user_id: int, job_id: int, prep: str) -> None:
        self._exec(
            "UPDATE jobs SET interview_prep = %s, updated_at = %s WHERE user_id = %s AND id = %s",
            "UPDATE jobs SET interview_prep = ?, updated_at = ? WHERE user_id = ? AND id = ?",
            (prep, _utc_now(), user_id, job_id),
        )

    def get_qa_library(self, user_id: int) -> dict[str, str]:
        return dict(self.get_kv(f"qa:{user_id}", {}) or {})

    def merge_qa_library(self, user_id: int, updates: dict[str, str]) -> int:
        cur = self.get_qa_library(user_id)
        added = 0
        for k, v in updates.items():
            kc, vc = " ".join(str(k).split()).strip().rstrip("*").strip(), str(v).strip()
            if kc and vc and cur.get(kc) != vc:
                cur[kc] = vc
                added += 1
        if added:
            self.set_kv(f"qa:{user_id}", cur)
        return added

    def save_tailored(
        self,
        user_id: int,
        job_id: int,
        *,
        company: str,
        role_title: str,
        location: str,
        match_score: int,
        summary: str,
        description: str,
        evaluation_json: str,
        cover_letter: str,
        tailored_resume_json: str,
    ) -> None:
        self._exec(
            """
            UPDATE jobs
            SET company = COALESCE(NULLIF(%s, ''), company),
                role_title = COALESCE(NULLIF(%s, ''), role_title),
                location = COALESCE(NULLIF(%s, ''), location),
                match_score = %s,
                status = 'prepped',
                summary = %s,
                description = COALESCE(NULLIF(%s, ''), description),
                evaluation_json = %s,
                cover_letter = %s,
                tailored_resume_json = %s,
                updated_at = %s
            WHERE user_id = %s AND id = %s
            """,
            """
            UPDATE jobs
            SET company = COALESCE(NULLIF(?, ''), company),
                role_title = COALESCE(NULLIF(?, ''), role_title),
                location = COALESCE(NULLIF(?, ''), location),
                match_score = ?,
                status = 'prepped',
                summary = ?,
                description = COALESCE(NULLIF(?, ''), description),
                evaluation_json = ?,
                cover_letter = ?,
                tailored_resume_json = ?,
                updated_at = ?
            WHERE user_id = ? AND id = ?
            """,
            (
                company,
                role_title,
                location,
                match_score,
                summary,
                description,
                evaluation_json,
                cover_letter,
                tailored_resume_json,
                _utc_now(),
                user_id,
                job_id,
            ),
        )
