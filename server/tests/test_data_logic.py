"""Data-logic tests: how the candidate profile is assembled, and what the Job Search Recovery agent concludes.

Run from the server folder:   python -m pytest tests -q
Uses an in-memory MongoDB (mongomock). No MongoDB, Ollama or internet is needed.
"""
import uuid
from datetime import date, timedelta

import pytest
from bson import ObjectId

from app.agents.job_search_recovery import SEVERITY_ORDER, SUBMITTED, analyze_recovery
from app.services.candidate import load_candidate_context
from app.utils.helpers import utcnow


def new_user(db, name="Asha Verma"):
    return db.users.insert_one(
        {"email": f"{uuid.uuid4().hex}@example.com", "full_name": name, "password_hash": "x", "is_active": True, "created_at": utcnow()}
    ).inserted_id


# ====================================================================== candidate context
def add_profile(db, uid, **fields):
    db.candidate_profiles.insert_one({"user_id": uid, **fields})


def add_resume(db, uid, text="", primary=False, days_old=0, **fields):
    return db.resumes.insert_one(
        {"user_id": uid, "original_filename": "cv.pdf", "text": text, "is_primary": primary, "created_at": utcnow() - timedelta(days=days_old), **fields}
    ).inserted_id


def test_a_user_with_nothing_has_no_candidate_data(memdb):
    uid = new_user(memdb)
    ctx = load_candidate_context(uid, {"full_name": "Asha Verma", "email": "asha@example.com"})
    assert ctx["has_data"] is False and ctx["skills"] == {} and ctx["years_experience"] is None
    assert ctx["education_level"] == 0 and ctx["completeness"]["percent"] == 0
    assert ctx["full_name"] == "Asha Verma" and ctx["email"] == "asha@example.com"


def test_profile_skills_are_normalised_and_marked_as_coming_from_the_profile(memdb):
    uid = new_user(memdb)
    add_profile(memdb, uid, technical_skills=["reactjs", "Python"])
    ctx = load_candidate_context(uid)
    assert ctx["skills"] == {"React": "profile", "Python": "profile"} and ctx["has_data"] is True


def test_resume_skills_are_added_without_overriding_the_profile(memdb):
    uid = new_user(memdb)
    add_profile(memdb, uid, technical_skills=["Python"])
    add_resume(memdb, uid, "Worked with Python, Docker and Kubernetes.", primary=True)
    skills = load_candidate_context(uid)["skills"]
    assert skills["Python"] == "profile" and skills["Docker"] == "resume" and skills["Kubernetes"] == "resume"


def test_skills_found_by_the_resume_analysis_are_marked_as_such(memdb):
    uid = new_user(memdb)
    add_resume(memdb, uid, "Plain text.", primary=True, analysis={"ai": {"skills": ["terraform"]}})
    assert load_candidate_context(uid)["skills"] == {"Terraform": "resume_analysis"}


def test_skills_are_also_read_from_roles_and_projects(memdb):
    uid = new_user(memdb)
    add_profile(
        memdb, uid,
        experience=[{"title": "Backend Developer", "description": "Built services in Go", "achievements": ["Cut latency with Redis caching"]}],
        projects=[{"name": "API", "description": "demo", "technologies": ["fastapi"]}],
    )
    skills = load_candidate_context(uid)["skills"]
    assert skills["Go"] == "profile" and skills["Redis"] == "profile" and skills["FastAPI"] == "profile"


def test_experience_years_come_from_the_profile_then_fall_back_to_the_resume_analysis(memdb):
    uid = new_user(memdb)
    add_resume(memdb, uid, "cv", primary=True, analysis={"ai": {"years_experience": 7}})
    assert load_candidate_context(uid)["years_experience"] == 7
    add_profile(memdb, uid, experience=[{"title": "Dev", "company": "Acme", "start_date": "2020-01", "end_date": "2021-01"}])
    assert load_candidate_context(uid)["years_experience"] == 1.0


def test_education_level_is_the_highest_found_in_profile_or_resume(memdb):
    uid = new_user(memdb)
    add_profile(memdb, uid, education=[{"degree": "B.Tech", "field_of_study": "CS", "institution": "IIT"}])
    assert load_candidate_context(uid)["education_level"] == 2
    add_resume(memdb, uid, "Completed M.Tech in 2022.", primary=True)
    assert load_candidate_context(uid)["education_level"] == 3


def test_the_primary_resume_wins_over_a_newer_one_and_otherwise_the_latest_is_used(memdb):
    uid = new_user(memdb)
    old_primary = add_resume(memdb, uid, "old primary", primary=True, days_old=30)
    add_resume(memdb, uid, "newer", primary=False, days_old=1)
    assert load_candidate_context(uid)["resume"]["_id"] == old_primary
    memdb.resumes.update_one({"_id": old_primary}, {"$set": {"is_primary": False}})
    assert load_candidate_context(uid)["resume_text"] == "newer"


def test_one_users_profile_and_resume_are_never_used_for_another(memdb):
    alice, bob = new_user(memdb, "Alice"), new_user(memdb, "Bob")
    add_profile(memdb, bob, technical_skills=["Rust"], location="Delhi", summary="BOB-SECRET")
    add_resume(memdb, bob, "Bob knows Haskell", primary=True)
    ctx = load_candidate_context(alice)
    assert ctx["skills"] == {} and ctx["resume"] is None and ctx["location"] == "" and "BOB-SECRET" not in ctx["corpus"]


def test_the_text_used_for_matching_combines_profile_and_resume_text(memdb):
    uid = new_user(memdb)
    add_profile(memdb, uid, headline="Backend developer", summary="I build APIs", location="Pune", preferred_locations=["Pune", "Remote"])
    add_resume(memdb, uid, "Resume body text", primary=True)
    ctx = load_candidate_context(uid)
    assert all(part in ctx["corpus"] for part in ("Backend developer", "I build APIs", "Resume body text"))
    assert ctx["location"] == "Pune" and ctx["preferred_locations"] == ["Pune", "Remote"]


def test_target_roles_come_from_the_headline_recent_job_titles_and_the_resume_analysis(memdb):
    uid = new_user(memdb)
    assert load_candidate_context(uid)["target_roles"] == []
    add_profile(
        memdb, uid, headline="Frontend Developer",
        experience=[{"title": "Frontend Developer"}, {"title": "UI Engineer"}, {"title": "Intern"}, {"title": "Fourth Job"}],
    )
    add_resume(memdb, uid, "cv", primary=True, analysis={"ai": {"job_titles": ["React Developer", "ui engineer"]}})
    # headline first; only the first three jobs; duplicates ignored whatever their letter case
    assert load_candidate_context(uid)["target_roles"] == ["Frontend Developer", "UI Engineer", "Intern", "React Developer"]


def test_a_resume_alone_is_enough_to_count_as_having_data(memdb):
    uid = new_user(memdb)
    add_resume(memdb, uid, "Some resume text", primary=True)
    assert load_candidate_context(uid)["has_data"] is True


# ====================================================================== job search recovery
def days_ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


GOOD_CAND = {"resume": {"analysis": {"health_score": 85}}, "completeness": {"percent": 90, "missing": []}}


def add_app(db, uid, status="applied", days=3, **kw):
    doc = {
        "user_id": uid, "company": "Co", "job_title": "Dev", "status": status, "history": [],
        "created_at": utcnow(), "updated_at": utcnow(), "applied_at": None,
        "application_date": days_ago(days) if days is not None else None,
    }
    if status in SUBMITTED:
        doc["applied_at"] = utcnow() - timedelta(days=days or 0)
    doc.update(kw)
    return db.applications.insert_one(doc).inserted_id


def ids(report):
    return [f["id"] for f in report["findings"]]


def test_with_no_applications_the_agent_says_there_is_too_little_data(memdb):
    report = analyze_recovery(new_user(memdb), GOOD_CAND)
    assert ids(report) == ["not_enough_data"] and report["summary"].startswith("There is not enough")
    m = report["metrics"]
    assert m["submitted"] == 0 and m["interview_rate_percent"] is None and m["response_rate_percent"] is None
    assert "cannot know why a recruiter did not reply" in report["limits"]


def test_rates_are_calculated_from_the_users_own_applications(memdb):
    uid = new_user(memdb)
    for status, count in (("applied", 7), ("interview_scheduled", 2), ("rejected", 1)):
        for _ in range(count):
            add_app(memdb, uid, status, days=3, resume_version_id=ObjectId())
    report = analyze_recovery(uid, GOOD_CAND)
    m = report["metrics"]
    assert (m["submitted"], m["interviews_or_offers"], m["rejections"]) == (10, 2, 1)
    assert (m["interview_rate_percent"], m["response_rate_percent"], m["submitted_last_14_days"]) == (20, 30, 10)
    assert report["findings"] == [] and report["summary"].startswith("No clear problems")


def test_many_applications_with_no_interviews_is_the_top_finding(memdb):
    uid = new_user(memdb)
    for _ in range(12):
        add_app(memdb, uid, "applied", days=30)
    report = analyze_recovery(uid, GOOD_CAND)
    assert {"low_interview_rate", "stale_applications", "low_recent_activity", "no_tailoring"} <= set(ids(report))
    assert report["findings"][0]["id"] == "low_interview_rate" and report["findings"][0]["severity"] == "high"
    assert "0 of 12" in report["findings"][0]["evidence"]
    assert report["summary"] == "4 issue(s) found. Start with: Very few applications are reaching interviews."


def test_the_interview_finding_needs_at_least_ten_applications(memdb):
    uid = new_user(memdb)
    for _ in range(9):
        add_app(memdb, uid, "applied", days=3)
    assert "low_interview_rate" not in ids(analyze_recovery(uid, GOOD_CAND))


def test_findings_are_sorted_most_serious_first(memdb):
    uid = new_user(memdb)
    for _ in range(12):
        add_app(memdb, uid, "applied", days=30)
    cand = {"resume": {"analysis": {"health_score": 30}}, "completeness": {"percent": 40, "missing": ["summary", "phone"]}}
    order = [SEVERITY_ORDER[f["severity"]] for f in analyze_recovery(uid, cand)["findings"]]
    assert order == sorted(order) and order[0] == 0


def test_stale_applications_need_three_or_more_older_than_two_weeks(memdb):
    uid = new_user(memdb)
    for _ in range(3):
        add_app(memdb, uid, "applied", days=3)
    for _ in range(2):
        add_app(memdb, uid, "applied", days=20)
    assert "stale_applications" not in ids(analyze_recovery(uid, GOOD_CAND))
    add_app(memdb, uid, "applied", days=20)
    assert "stale_applications" in ids(analyze_recovery(uid, GOOD_CAND))


def test_an_application_date_is_taken_from_the_timestamp_when_the_date_is_missing(memdb):
    uid = new_user(memdb)
    for _ in range(3):
        add_app(memdb, uid, "applied", days=20, application_date=None)
    assert "stale_applications" in ids(analyze_recovery(uid, GOOD_CAND))


def test_overdue_follow_ups_only_count_for_active_applications(memdb):
    uid = new_user(memdb)
    add_app(memdb, uid, "applied", days=2, follow_up_date=days_ago(1))
    assert "overdue_follow_ups" in ids(analyze_recovery(uid, GOOD_CAND))
    fresh = new_user(memdb)
    add_app(memdb, fresh, "applied", days=2, follow_up_date=(date.today() + timedelta(days=3)).isoformat())
    add_app(memdb, fresh, "saved", days=None, follow_up_date=days_ago(5))
    add_app(memdb, fresh, "rejected", days=2, follow_up_date=days_ago(5))
    assert "overdue_follow_ups" not in ids(analyze_recovery(fresh, GOOD_CAND))


@pytest.mark.parametrize("tailored,expected", [(4, False), (2, False), (1, True), (0, True)])
def test_generic_resumes_are_flagged_when_under_30_percent_are_tailored(memdb, tailored, expected):
    uid = new_user(memdb)
    for i in range(6):
        add_app(memdb, uid, "applied", days=3, resume_version_id=ObjectId() if i < tailored else None)
    assert ("no_tailoring" in ids(analyze_recovery(uid, GOOD_CAND))) is expected


def test_weak_targeting_is_found_from_the_match_scores_of_submitted_jobs(memdb):
    uid = new_user(memdb)
    for score in (30, 30, 30, 30, 80, 80):
        job_id = ObjectId()
        add_app(memdb, uid, "applied", days=3, job_id=job_id, resume_version_id=ObjectId())
        memdb.job_matches.insert_one({"user_id": uid, "job_id": job_id, "score": score})
    report = analyze_recovery(uid, GOOD_CAND)
    assert "low_match_targeting" in ids(report) and report["metrics"]["average_match_score_submitted"] == 47
    assert "4 of 6" in next(f for f in report["findings"] if f["id"] == "low_match_targeting")["evidence"]


def test_weak_targeting_needs_at_least_five_scored_applications(memdb):
    uid = new_user(memdb)
    for _ in range(4):
        job_id = ObjectId()
        add_app(memdb, uid, "applied", days=3, job_id=job_id, resume_version_id=ObjectId())
        memdb.job_matches.insert_one({"user_id": uid, "job_id": job_id, "score": 10})
    assert "low_match_targeting" not in ids(analyze_recovery(uid, GOOD_CAND))


@pytest.mark.parametrize("score,flagged", [(59, True), (60, False), (30, True), (95, False)])
def test_a_low_resume_health_score_is_flagged_as_high_priority(memdb, score, flagged):
    cand = {"resume": {"analysis": {"health_score": score}}, "completeness": {"percent": 90, "missing": []}}
    report = analyze_recovery(new_user(memdb), cand)
    assert ("weak_resume" in ids(report)) is flagged
    if flagged:
        assert next(f for f in report["findings"] if f["id"] == "weak_resume")["severity"] == "high"


def test_an_unanalyzed_resume_is_not_called_weak(memdb):
    assert "weak_resume" not in ids(analyze_recovery(new_user(memdb), {"resume": {}, "completeness": {"percent": 90, "missing": []}}))
    assert "weak_resume" not in ids(analyze_recovery(new_user(memdb), {"resume": None, "completeness": {"percent": 90, "missing": []}}))


@pytest.mark.parametrize("percent,flagged", [(69, True), (70, False), (0, True)])
def test_incomplete_profiles_are_flagged_with_what_is_missing(memdb, percent, flagged):
    cand = {"resume": None, "completeness": {"percent": percent, "missing": ["summary", "phone"]}}
    report = analyze_recovery(new_user(memdb), cand)
    assert ("incomplete_profile" in ids(report)) is flagged
    if flagged:
        assert "summary, phone" in next(f for f in report["findings"] if f["id"] == "incomplete_profile")["evidence"]


def test_only_the_users_own_applications_are_analysed(memdb):
    alice, bob = new_user(memdb, "Alice"), new_user(memdb, "Bob")
    for _ in range(12):
        add_app(memdb, bob, "applied", days=30)
    report = analyze_recovery(alice, GOOD_CAND)
    assert report["metrics"]["applications_total"] == 0 and ids(report) == ["not_enough_data"]


def test_every_finding_has_evidence_and_concrete_actions(memdb):
    uid = new_user(memdb)
    for _ in range(12):
        add_app(memdb, uid, "applied", days=30, follow_up_date=days_ago(2))
    cand = {"resume": {"analysis": {"health_score": 30}}, "completeness": {"percent": 40, "missing": ["summary"]}}
    findings = analyze_recovery(uid, cand)["findings"]
    assert len(findings) >= 6
    for f in findings:
        assert f["evidence"] and f["title"] and len(f["actions"]) >= 1 and f["severity"] in SEVERITY_ORDER
