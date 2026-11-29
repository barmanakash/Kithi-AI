"""Security tests: registration, login, lockout, tokens, passwords, data export/deletion and per-user isolation.

Run from the server folder:   python -m pytest tests -q
Uses an in-memory MongoDB (mongomock). No MongoDB, Ollama, browser or internet is needed.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.constants import USER_COLLECTIONS
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.routes import account as account_routes
from app.routes import auth as auth_routes
from app.utils.helpers import utcnow

PASSWORD = "Kithi2026test"
HASH = hash_password(PASSWORD)  # one slow hash, reused
MARKER = "ALICE-PRIVATE-MARKER"
PUBLIC = {("GET", "/api/health"), ("POST", "/api/auth/register"), ("POST", "/api/auth/login"), ("POST", "/api/auth/token")}


@pytest.fixture()
def env(memdb):
    auth_routes._FAILS.clear()
    app = create_app()

    def make_user(email, name="Test User", active=True):
        uid = memdb.users.insert_one(
            {"email": email, "full_name": name, "password_hash": HASH, "is_active": active, "settings": {}, "created_at": utcnow(), "updated_at": utcnow()}
        ).inserted_id
        return SimpleNamespace(id=uid, email=email, headers={"Authorization": f"Bearer {create_access_token(str(uid))}"})

    return SimpleNamespace(app=app, client=TestClient(app), db=memdb, make_user=make_user)


def login(env, email, password=PASSWORD):
    return env.client.post("/api/auth/login", json={"email": email, "password": password})


def forge(payload, secret=None, algorithm="HS256"):
    return jwt.encode(payload, secret if secret is not None else get_settings().jwt_secret_key, algorithm=algorithm)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ====================================================================== every endpoint is protected
def test_every_endpoint_except_the_public_ones_requires_a_login(env):
    checked = 0
    for route in env.app.routes:
        if not isinstance(route, APIRoute):
            continue
        path = re.sub(r"\{[^}]+\}", "0" * 24, route.path)
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            if (method, path) in PUBLIC:
                continue
            response = env.client.request(method, path)
            assert response.status_code == 401, f"{method} {path} answered {response.status_code} without a login"
            checked += 1
    assert checked > 50


def test_responses_carry_basic_security_headers(env):
    headers = env.client.get("/api/auth/me").headers
    assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"


# ====================================================================== registration
def test_registration_stores_only_a_hash_and_never_returns_it(env):
    r = env.client.post("/api/auth/register", json={"email": "Asha@Example.com", "password": PASSWORD, "full_name": "  Asha Verma "})
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "asha@example.com" and body["full_name"] == "Asha Verma"
    assert "password" not in json.dumps(body).lower()
    stored = env.db.users.find_one({"email": "asha@example.com"})
    assert stored["password_hash"].startswith("$2") and PASSWORD not in stored["password_hash"] and stored["is_active"] is True


def test_the_same_email_cannot_register_twice_in_any_letter_case(env):
    payload = {"email": "asha@example.com", "password": PASSWORD, "full_name": "Asha"}
    assert env.client.post("/api/auth/register", json=payload).status_code == 201
    assert env.client.post("/api/auth/register", json={**payload, "email": "ASHA@example.com"}).status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"email": "a@example.com", "password": "short1", "full_name": "A"},                 # too short
        {"email": "a@example.com", "password": "onlyletters", "full_name": "A"},           # no digit
        {"email": "a@example.com", "password": "12345678", "full_name": "A"},              # no letter
        {"email": "a@example.com", "password": "a1" * 40, "full_name": "A"},               # over 72 bytes
        {"email": "not-an-email", "password": PASSWORD, "full_name": "A"},
        {"email": "a@example.com", "password": PASSWORD, "full_name": "   "},
        {"email": "a@example.com", "password": PASSWORD},
    ],
)
def test_invalid_registrations_are_rejected_and_nothing_is_stored(env, body):
    assert env.client.post("/api/auth/register", json=body).status_code == 422
    assert env.db.users.count_documents({}) == 0


# ====================================================================== login and lockout
def test_login_returns_a_working_token(env):
    user = env.make_user("asha@example.com", "Asha Verma")
    r = login(env, "Asha@Example.com")                       # email is case-insensitive
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == get_settings().access_token_expire_minutes * 60
    me = env.client.get("/api/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200 and me.json()["email"] == "asha@example.com"
    assert "password_hash" not in me.text
    assert env.db.activity_logs.count_documents({"user_id": user.id, "action": "login"}) == 1


def test_wrong_password_and_unknown_email_look_identical(env):
    env.make_user("asha@example.com")
    wrong = login(env, "asha@example.com", "WrongPass123")
    unknown = login(env, "nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() and wrong.headers["www-authenticate"] == "Bearer"


def test_failed_logins_are_recorded_for_real_accounts(env):
    user = env.make_user("asha@example.com")
    login(env, "asha@example.com", "WrongPass123")
    assert env.db.activity_logs.count_documents({"user_id": user.id, "action": "login_failed"}) == 1


def test_disabled_accounts_cannot_log_in(env):
    env.make_user("asha@example.com", active=False)
    assert login(env, "asha@example.com").status_code == 401


def test_five_failures_lock_that_email_out_even_with_the_right_password(env):
    env.make_user("asha@example.com")
    other = env.make_user("other@example.com")
    for _ in range(5):
        assert login(env, "asha@example.com", "WrongPass123").status_code == 401
    assert login(env, "asha@example.com").status_code == 429
    assert login(env, other.email).status_code == 200        # other accounts are unaffected


def test_a_successful_login_resets_the_failure_count(env):
    env.make_user("asha@example.com")
    for _ in range(4):
        login(env, "asha@example.com", "WrongPass123")
    assert login(env, "asha@example.com").status_code == 200
    for _ in range(4):
        assert login(env, "asha@example.com", "WrongPass123").status_code == 401
    assert login(env, "asha@example.com").status_code == 200


def test_the_swagger_form_login_uses_the_same_rules(env):
    env.make_user("asha@example.com")
    ok = env.client.post("/api/auth/token", data={"username": "asha@example.com", "password": PASSWORD})
    bad = env.client.post("/api/auth/token", data={"username": "asha@example.com", "password": "WrongPass123"})
    assert ok.status_code == 200 and bad.status_code == 401


# ====================================================================== tokens
def good_payload(uid, **kw):
    now = datetime.now(timezone.utc)
    return {"sub": str(uid), "type": "access", "iat": now, "exp": now + timedelta(minutes=30), **kw}


def test_only_valid_unexpired_access_tokens_are_accepted(env):
    user = env.make_user("asha@example.com")
    assert env.client.get("/api/auth/me", headers=bearer(forge(good_payload(user.id)))).status_code == 200
    rejected = {
        "no token": {},
        "garbage": bearer("not.a.token"),
        "expired": bearer(forge(good_payload(user.id, exp=datetime.now(timezone.utc) - timedelta(hours=1)))),
        "wrong secret": bearer(forge(good_payload(user.id), secret="another-secret-another-secret-another!")),
        "unsigned": bearer(forge(good_payload(user.id), secret="", algorithm="none")),
        "wrong type": bearer(forge(good_payload(user.id, type="refresh"))),
        "no subject": bearer(forge({"type": "access", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)})),
        "bad subject": bearer(forge(good_payload("not-an-object-id"))),
        "unknown user": bearer(forge(good_payload("0" * 24))),
    }
    for name, headers in rejected.items():
        r = env.client.get("/api/auth/me", headers=headers)
        assert r.status_code == 401, f"{name} was accepted"
        assert r.headers["www-authenticate"] == "Bearer"


def test_a_token_stops_working_when_the_account_is_disabled_or_deleted(env):
    user = env.make_user("asha@example.com")
    assert env.client.get("/api/auth/me", headers=user.headers).status_code == 200
    env.db.users.update_one({"_id": user.id}, {"$set": {"is_active": False}})
    assert env.client.get("/api/auth/me", headers=user.headers).status_code == 401
    env.db.users.delete_one({"_id": user.id})
    assert env.client.get("/api/auth/me", headers=user.headers).status_code == 401


# ====================================================================== changing the password
def test_changing_the_password(env):
    user = env.make_user("asha@example.com")
    new = "Better2027pass"
    wrong = env.client.post("/api/auth/change-password", headers=user.headers, json={"current_password": "WrongPass123", "new_password": new})
    assert wrong.status_code == 401 and env.db.users.find_one({"_id": user.id})["password_hash"] == HASH
    for weak in ("short1", "onlyletters", "12345678"):
        assert env.client.post("/api/auth/change-password", headers=user.headers, json={"current_password": PASSWORD, "new_password": weak}).status_code == 422
    assert env.client.post("/api/auth/change-password", headers=user.headers, json={"current_password": PASSWORD, "new_password": new}).status_code == 204
    assert login(env, "asha@example.com", PASSWORD).status_code == 401
    assert login(env, "asha@example.com", new).status_code == 200
    assert env.db.activity_logs.count_documents({"user_id": user.id, "action": "password_changed"}) == 1


# ====================================================================== data export and deletion
def seed(db, uid, marker=MARKER):
    """One document per user-owned collection, carrying a recognisable marker."""
    now = utcnow()
    for name in USER_COLLECTIONS:
        db[name].insert_one({"user_id": uid, "marker": marker, "created_at": now, "updated_at": now})


def test_export_contains_only_my_data_and_no_password_hash(env):
    alice, bob = env.make_user("alice@example.com", "Alice"), env.make_user("bob@example.com", "Bob")
    seed(env.db, alice.id)
    seed(env.db, bob.id, marker="BOB-MARKER")
    blob = json.dumps(env.client.get("/api/account/export", headers=bob.headers).json(), default=str)
    assert "BOB-MARKER" in blob and MARKER not in blob and "alice@example.com" not in blob
    assert "password_hash" not in blob and HASH not in blob


def test_deleting_an_account_removes_everything_it_owns_and_nothing_else(env, tmp_path, monkeypatch):
    monkeypatch.setattr(account_routes, "get_settings", lambda: SimpleNamespace(upload_path=tmp_path))
    alice, bob = env.make_user("alice@example.com", "Alice"), env.make_user("bob@example.com", "Bob")
    seed(env.db, alice.id)
    seed(env.db, bob.id, marker="BOB-MARKER")
    folder = tmp_path / str(alice.id)
    folder.mkdir()
    (folder / "resume.pdf").write_bytes(b"%PDF-1.4")

    assert env.client.post("/api/account/delete", headers=alice.headers, json={"password": PASSWORD, "confirm": "delete"}).status_code == 422
    assert env.client.post("/api/account/delete", headers=alice.headers, json={"password": "WrongPass123", "confirm": "DELETE"}).status_code == 401
    assert env.db.users.count_documents({"_id": alice.id}) == 1 and folder.exists()       # nothing happened yet

    assert env.client.post("/api/account/delete", headers=alice.headers, json={"password": PASSWORD, "confirm": "DELETE"}).status_code == 204
    assert env.db.users.count_documents({"_id": alice.id}) == 0 and not folder.exists()
    for name in USER_COLLECTIONS:
        assert env.db[name].count_documents({"user_id": alice.id}) == 0, name
        assert env.db[name].count_documents({"user_id": bob.id}) == 1, f"{name} lost another user's data"
    assert env.client.get("/api/auth/me", headers=alice.headers).status_code == 401
    assert env.db.users.count_documents({"_id": bob.id}) == 1


# ====================================================================== users cannot see or change each other's data
def owned_doc(uid, **kw):
    now = utcnow()
    doc = {
        "user_id": uid, "created_at": now, "updated_at": now, "status": "saved", "history": [],
        **{k: MARKER for k in ("company", "title", "name", "job_title", "original_filename", "text", "notes", "subject", "body")},
    }
    doc.update(kw)
    return doc


# (collection, url template, methods bob tries). Bob must get a 4xx and Alice's document must survive.
OTHER_USERS_RESOURCES = [
    ("jobs", "/api/jobs/{id}", ["GET", "DELETE"]),
    ("jobs", "/api/jobs/{id}/score", ["POST"]),
    ("jobs", "/api/scam/jobs/{id}", ["POST"]),
    ("scam_assessments", "/api/scam/assessments/{id}", ["DELETE"]),
    ("applications", "/api/applications/{id}", ["GET", "DELETE"]),
    ("applications", "/api/applications/{id}/quality-check", ["POST"]),
    ("company_research", "/api/company-research/{id}", ["GET", "DELETE"]),
    ("resumes", "/api/resumes/{id}", ["GET", "DELETE"]),
    ("resumes", "/api/resumes/{id}/primary", ["POST"]),
    ("resume_versions", "/api/generate/versions/{id}", ["GET", "DELETE"]),
    ("resume_versions", "/api/generate/versions/{id}/export", ["GET"]),
    ("recruiters", "/api/recruiters/{id}", ["GET", "DELETE"]),
    ("recruiter_messages", "/api/recruiter-messages/{id}", ["GET", "DELETE"]),
    ("recruiter_messages", "/api/recruiter-messages/{id}/mailto", ["GET"]),
    ("learning_plans", "/api/career/plans/{id}", ["DELETE"]),
    ("interviews", "/api/interviews/sessions/{id}", ["GET", "DELETE"]),
    ("salary_offers", "/api/salary/offers/{id}", ["DELETE"]),
]


@pytest.mark.parametrize("collection,template,methods", OTHER_USERS_RESOURCES, ids=lambda v: v if isinstance(v, str) else "")
def test_another_user_cannot_read_change_or_delete_my_documents(env, collection, template, methods):
    alice, bob = env.make_user("alice@example.com", "Alice"), env.make_user("bob@example.com", "Bob")
    doc_id = env.db[collection].insert_one(owned_doc(alice.id)).inserted_id
    for method in methods:
        r = env.client.request(method, template.format(id=doc_id), headers=bob.headers)
        assert r.status_code in (403, 404), f"{method} {template} let another user in ({r.status_code})"
        assert MARKER not in r.text
    assert env.db[collection].count_documents({"_id": doc_id, "user_id": alice.id}) == 1


LIST_ENDPOINTS = [
    "/api/jobs", "/api/job-matches", "/api/scam/assessments", "/api/applications", "/api/company-research", "/api/resumes",
    "/api/generate/versions", "/api/recruiters", "/api/recruiter-messages", "/api/career/plans", "/api/interviews/sessions", "/api/salary/offers",
]
LIST_COLLECTIONS = ["jobs", "scam_assessments", "applications", "company_research", "resumes", "resume_versions", "recruiters", "recruiter_messages", "learning_plans", "interviews", "salary_offers"]


@pytest.mark.parametrize("path", LIST_ENDPOINTS)
def test_lists_never_include_other_users_documents(env, path):
    alice, bob = env.make_user("alice@example.com", "Alice"), env.make_user("bob@example.com", "Bob")
    for name in LIST_COLLECTIONS:
        env.db[name].insert_one(owned_doc(alice.id))
    r = env.client.get(path, headers=bob.headers)
    assert r.status_code == 200, f"GET {path} answered {r.status_code}"
    assert MARKER not in r.text


@pytest.mark.parametrize("path", ["/api/jobs", "/api/applications", "/api/company-research"])
def test_the_owner_does_see_their_own_documents(env, path):
    alice = env.make_user("alice@example.com", "Alice")
    for name in LIST_COLLECTIONS:
        env.db[name].insert_one(owned_doc(alice.id))
    r = env.client.get(path, headers=alice.headers)
    assert r.status_code == 200 and MARKER in r.text


def test_the_owner_can_open_their_own_documents(env):
    alice = env.make_user("alice@example.com", "Alice")
    job = env.db.jobs.insert_one(owned_doc(alice.id, description="Python developer role")).inserted_id
    app = env.db.applications.insert_one(owned_doc(alice.id)).inserted_id
    research = env.db.company_research.insert_one(owned_doc(alice.id)).inserted_id
    for path in (f"/api/jobs/{job}", f"/api/applications/{app}", f"/api/company-research/{research}"):
        assert env.client.get(path, headers=alice.headers).status_code == 200, path


def test_other_users_documents_cannot_be_attached_to_my_records(env):
    alice, bob = env.make_user("alice@example.com", "Alice"), env.make_user("bob@example.com", "Bob")
    job = env.db.jobs.insert_one(owned_doc(alice.id)).inserted_id
    letter = env.db.resume_versions.insert_one(owned_doc(alice.id, kind="cover_letter")).inserted_id
    assert env.client.post(f"/api/applications/from-job/{job}", headers=bob.headers).status_code == 404
    body = {"company": "Acme", "job_title": "Dev"}
    assert env.client.post("/api/applications", headers=bob.headers, json={**body, "job_id": str(job)}).status_code == 404
    assert env.client.post("/api/applications", headers=bob.headers, json={**body, "cover_letter_version_id": str(letter)}).status_code == 404
    assert env.db.applications.count_documents({"user_id": bob.id}) == 0


def test_a_malformed_document_id_is_a_clean_error_not_a_crash(env):
    alice = env.make_user("alice@example.com")
    for path in ("/api/jobs/not-an-id", "/api/applications/123", "/api/company-research/zzz"):
        assert env.client.get(path, headers=alice.headers).status_code in (404, 422), path
