"""Automated regression tests for InsuraLife customer registration & login validation.

Covers:
1. Valid usernames including 'Pravarchu', 'pravarchu_123', dots & hyphens, plus leading/trailing whitespace trimming.
2. Invalid username characters & too-short usernames return clean human-friendly messages (no raw Pydantic JSON).
3. Duplicate username protection (including case-insensitive duplicate check).
4. Email format validation (valid emails accepted, invalid emails rejected with friendly error, optional blank allowed).
5. Secure password hashing (stored passhash != plaintext) and successful login immediately after registration.
"""
from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

import main


def _cleanup_user(username: str):
    with main.DATABASE.connect() as con:
        row = con.execute("SELECT id FROM users WHERE LOWER(username)=LOWER(?)", (username,)).fetchone()
        if row:
            uid = row["id"]
            con.execute("DELETE FROM customer_profiles WHERE user_id=?", (uid,))
            con.execute("DELETE FROM audit WHERE user_id=?", (uid,))
            con.execute("DELETE FROM users WHERE id=?", (uid,))


def test_pravarchu_and_pravarchu_123_register_trim_and_login():
    # Ensure clean test slate for the exact requested usernames without touching other existing users
    _cleanup_user("Pravarchu")
    _cleanup_user("pravarchu_123")
    dot_hyphen_user = f"user.name-{uuid.uuid4().hex[:6]}"

    with TestClient(main.app) as client:
        # 1. Exact requested username "Pravarchu" with accidental leading/trailing whitespace
        r1 = client.post(
            "/api/auth/register",
            json={
                "username": "  Pravarchu  ",
                "password": "StrongPass!2026",
                "display_name": "  Pravarchu Bang  ",
                "email": "  pravarchu@example.com  ",
                "age": 26,
            },
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["user"]["username"] == "Pravarchu"
        assert d1["user"]["name"] == "Pravarchu Bang"
        assert d1["token"]

        # Verify password is securely hashed in SQLite (never stored in plaintext)
        with main.DATABASE.connect() as con:
            row = con.execute("SELECT username, passhash, email FROM users WHERE username='Pravarchu'").fetchone()
            assert row is not None
            assert row["passhash"] != "StrongPass!2026"
            assert "$" in row["passhash"] or ":" in row["passhash"] or len(row["passhash"]) >= 32
            assert row["email"] == "pravarchu@example.com"

        # Verify immediate login works (including with accidental whitespace)
        login1 = client.post("/api/login", json={"username": " Pravarchu ", "password": "StrongPass!2026"})
        assert login1.status_code == 200, login1.text
        assert login1.json()["user"]["username"] == "Pravarchu"

        # 2. Exact requested username "pravarchu_123"
        r2 = client.post(
            "/api/auth/register",
            json={
                "username": "pravarchu_123",
                "password": "AnotherPass!2026",
                "display_name": "Pravarchu Test",
                "email": "pravarchu_123@example.in",
                "age": 27,
            },
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["user"]["username"] == "pravarchu_123"

        login2 = client.post("/api/login", json={"username": "pravarchu_123", "password": "AnotherPass!2026"})
        assert login2.status_code == 200, login2.text
        assert login2.json()["token"]

        # 3. Dots and hyphens allowed
        r3 = client.post(
            "/api/auth/register",
            json={
                "username": dot_hyphen_user,
                "password": "StrongPass!2026",
                "display_name": "Dot Hyphen User",
                "email": "dot.hyphen@example.com",
                "age": 30,
            },
        )
        assert r3.status_code == 200, r3.text
        assert r3.json()["user"]["username"] == dot_hyphen_user

        # 4. Duplicate account protection (exact & case-insensitive)
        dup_exact = client.post(
            "/api/auth/register",
            json={
                "username": "Pravarchu",
                "password": "StrongPass!2026",
                "display_name": "Duplicate User",
                "email": "dup@example.com",
                "age": 26,
            },
        )
        assert dup_exact.status_code == 409
        assert "already taken" in dup_exact.json()["detail"].lower()

        dup_case = client.post(
            "/api/auth/register",
            json={
                "username": "pravarchu",
                "password": "StrongPass!2026",
                "display_name": "Duplicate Case User",
                "email": "dup2@example.com",
                "age": 26,
            },
        )
        assert dup_case.status_code == 409

    # Clean up temporary test users so local demo DB stays tidy
    _cleanup_user("Pravarchu")
    _cleanup_user("pravarchu_123")
    _cleanup_user(dot_hyphen_user)


def test_invalid_usernames_and_invalid_emails_return_friendly_messages():
    with TestClient(main.app) as client:
        # Invalid characters (spaces inside, !, @, /)
        for bad_username in ["bad user", "Pravarchu!", "user@name", "name/123"]:
            r = client.post(
                "/api/auth/register",
                json={
                    "username": bad_username,
                    "password": "StrongPass!2026",
                    "display_name": "Test User",
                    "email": "valid@example.com",
                    "age": 28,
                },
            )
            assert r.status_code == 422, f"Expected 422 for {bad_username}, got {r.status_code}"
            detail = r.json()["detail"]
            assert isinstance(detail, str), f"Expected friendly string detail, got {detail!r}"
            assert "string_pattern_mismatch" not in detail
            assert "Username can only contain letters, numbers, underscores, dots and hyphens." in detail

        # Too-short username (after trimming whitespace!)
        r_short = client.post(
            "/api/auth/register",
            json={
                "username": "  ab  ",
                "password": "StrongPass!2026",
                "display_name": "Test User",
                "email": "valid@example.com",
                "age": 28,
            },
        )
        assert r_short.status_code == 422
        assert isinstance(r_short.json()["detail"], str)
        assert "between 3 and 40 characters" in r_short.json()["detail"]

        # Invalid emails rejected cleanly
        for bad_email in ["not-an-email", "pravarchu@localhost", "@example.com", "a b@example.com"]:
            r_em = client.post(
                "/api/auth/register",
                json={
                    "username": f"valid_{uuid.uuid4().hex[:6]}",
                    "password": "StrongPass!2026",
                    "display_name": "Test User",
                    "email": bad_email,
                    "age": 28,
                },
            )
            assert r_em.status_code == 422, f"Expected 422 for email {bad_email}, got {r_em.status_code}"
            detail = r_em.json()["detail"]
            assert isinstance(detail, str)
            assert "valid email address" in detail.lower()
