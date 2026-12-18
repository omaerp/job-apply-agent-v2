"""Multi-user PBKDF2 authentication and signed stateless HMAC session cookies."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any

from .db import MultiTenantStore


def _hash_password(password: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000).hex()


class UserAuth:
    def __init__(self, store: MultiTenantStore) -> None:
        self.store = store

    def _session_secret(self) -> bytes:
        sec = self.store.get_kv("session_secret")
        if not sec:
            sec = secrets.token_hex(32)
            self.store.set_kv("session_secret", sec)
        return str(sec).encode("utf-8")

    def signup(self, *, email: str, password: str, full_name: str = "") -> dict[str, Any]:
        email_norm = email.strip().lower()
        if "@" not in email_norm or "." not in email_norm:
            raise ValueError("Please enter a valid email address.")
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")
        if self.store.get_user_by_email(email_norm):
            raise ValueError("An account with this email already exists.")
        salt = secrets.token_hex(16)
        pw_hash = _hash_password(password, salt)
        return self.store.create_user(email=email_norm, password_salt=salt, password_hash=pw_hash, full_name=full_name)

    def login(self, *, email: str, password: str) -> dict[str, Any] | None:
        user = self.store.get_user_by_email(email)
        if not user:
            return None
        if not hmac.compare_digest(_hash_password(password, user["password_salt"]), user["password_hash"]):
            return None
        return user

    def create_token(self, user_id: int) -> str:
        exp = int(time.time()) + 30 * 86400
        payload = f"{user_id}:{exp}"
        sig = hmac.new(self._session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{payload}.{sig}"

    def parse_token(self, token: str | None) -> int | None:
        if not token or "." not in token:
            return None
        payload, sig = token.split(".", 1)
        expected = hmac.new(self._session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        if ":" not in payload:
            return None
        uid_s, exp_s = payload.split(":", 1)
        try:
            uid, exp = int(uid_s), int(exp_s)
        except ValueError:
            return None
        if exp < int(time.time()):
            return None
        return uid
