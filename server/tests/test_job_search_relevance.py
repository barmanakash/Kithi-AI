"""Job search relevance tests: query understanding, discovery filtering and honest scoring, across many roles.

Run from the server folder:   python -m pytest tests -q
No internet is used. Job boards are replaced by a fake that records every request.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import pytest

from app.agents import job_discovery
from app.agents.job_analysis import DEFAULT_WEIGHTS, score_job
from app.agents.job_discovery import discover
from app.utils.roles import MIN_RELEVANCE, job_relevance, parse_query


# ====================================================================== understanding a search
@pytest.mark.parametrize(
    "query,location,skills,specific,generic,terms",
    [
        ("Reactjs Frontend Developer", "india", ["React"], ["frontend"], ["developer"], ["frontend developer", "react"]),
        ("front-end developer", None, [], ["frontend"], ["developer"], ["frontend developer"]),
        ("Front End Engineer", None, [], ["frontend"], ["developer"], ["frontend engineer"]),
        ("react developer", None, ["React"], [], ["developer"], ["react developer", "react"]),
        ("Python Backend Engineer", None, ["Python"], ["backend"], ["developer"], ["backend engineer", "python"]),
        ("Full Stack Developer (Node.js)", None, ["Node.js"], ["fullstack"], ["developer"], ["fullstack developer", "node.js"]),
        ("Senior Data Scientist", None, [], ["datascientist"], [], ["datascientist"]),
        ("machine learning engineer", None, ["Machine Learning"], [], ["developer"], ["machine learning engineer", "machine learning"]),
        ("python", None, ["Python"], [], [], ["python"]),
        ("nurse", None, [], ["nurse"], [], ["nurse"]),
        ("Registered Nurses", None, [], ["registered", "nurse"], [], ["registered nurse"]),
        ("remote marketing manager in india", "india", [], ["marketing"], ["manager"], ["marketing manager"]),
        ("Senior Accountant", None, [], ["accountant"], [], ["accountant"]),
    ],
)
def test_a_search_is_split_into_skills_and_role_words(query, location, skills, specific, generic, terms):
    p = parse_query(query, location)
    assert (p.skills, p.specific, p.generic, p.search_terms) == (skills, specific, generic, terms)


@pytest.mark.parametrize("query", ["", "   ", "remote jobs", "senior remote hiring", None])
def test_a_search_with_no_job_title_or_skill_is_recognised_as_too_generic(query):
    assert parse_query(query).empty is True


def test_at_most_two_search_phrases_are_ever_produced():
    assert len(parse_query("senior react typescript frontend developer remote").search_terms) <= 2


# ====================================================================== which listings are relevant
def J(title, desc="A role with plenty of detail about the work and the team.", tags=None):
    return {"title": title, "description": desc, "tags": tags or []}


def kept(query, jobs, location=None):
    profile = parse_query(query, location)
    return [j["title"] for j in jobs if job_relevance(j, profile)["score"] >= MIN_RELEVANCE]


SCREENSHOT_JOBS = [
    J("Inside Sales Contractor", "financial services start up seeking KPI driven sales representatives earning up to 45K remotely"),
    J("Freelance Writer", "content writers create articles and blog posts on a variety of topics"),
    J("Senior React Developer", "Build interfaces with React and TypeScript.", ["react", "javascript"]),
    J("Frontend Engineer", "We build web apps. Experience with React preferred."),
    J("Front-End Developer (Vue)", "Vue and CSS work on our product."),
    J("Backend Developer", "Python services; occasionally touch the React admin panel."),
    J("Full Stack Developer", "React and Node.js. Front-end and back-end work.", ["react", "node"]),
    J("UX Designer", "Design interfaces in Figma."),
    J("Marketing Manager", "Lead our campaigns."),
]


def test_the_jobs_from_the_bug_report_are_hidden_and_the_real_matches_kept():
    result = kept("Reactjs Frontend Developer", SCREENSHOT_JOBS, "india")
    assert "Inside Sales Contractor" not in result and "Freelance Writer" not in result
    assert set(result) == {"Senior React Developer", "Frontend Engineer", "Front-End Developer (Vue)", "Full Stack Developer"}


def test_relevance_ranks_the_closest_match_first_and_explains_why():
    profile = parse_query("Reactjs Frontend Developer")
    best = job_relevance(SCREENSHOT_JOBS[2], profile)
    other = job_relevance(SCREENSHOT_JOBS[4], profile)           # frontend, but not React
    assert best["score"] > other["score"] >= MIN_RELEVANCE
    assert "React appears in the title" in best["reasons"]


@pytest.mark.parametrize(
    "query,wanted,unwanted",
    [
        ("data scientist", ["Senior Data Scientist", "Data Scientist II"], ["Data Entry Clerk", "Data Analyst", "Backend Developer"]),
        ("nurse", ["Registered Nurse", "Nurse Practitioner"], ["Software Engineer", "Sales Executive"]),
        ("marketing manager", ["Digital Marketing Manager", "Marketing Coordinator"], ["Sales Manager", "Backend Developer"]),
        ("python developer", ["Python Engineer", "Python Developer"], ["Marketing Manager", "Backend Developer"]),
        ("devops engineer", ["DevOps Engineer", "Senior DevOps Developer", "Site Reliability Engineer"], ["Sales Engineer", "Graphic Designer"]),
        ("accountant", ["Senior Accountant", "Accounting Assistant"], ["Account Executive", "Chef"]),
        ("ux designer", ["UX Designer", "Senior UX Designer"], ["Backend Developer", "Accountant"]),
    ],
)
def test_it_works_for_any_field_not_just_software(query, wanted, unwanted):
    pool = [J(t) for t in wanted + unwanted]
    result = kept(query, pool)
    assert set(wanted) <= set(result), f"missing: {set(wanted) - set(result)}"
    assert not set(unwanted) & set(result), f"wrongly kept: {set(unwanted) & set(result)}"


def test_a_skill_only_search_needs_the_skill_in_the_title_or_tags():
    pool = [J("Python Engineer"), J("Backend Developer", tags=["python"]), J("Marketing Manager", "Python is a plus.")]
    assert kept("python", pool) == ["Python Engineer", "Backend Developer"]


def test_a_skill_that_defines_the_search_cannot_be_skipped():
    # "python developer": a developer job that never mentions Python is not a match.
    assert kept("python developer", [J("Backend Developer", "Services written in Java.")]) == []


def test_a_search_with_no_constraints_does_not_filter_anything():
    assert job_relevance(J("Anything"), parse_query("remote jobs"))["score"] == 1.0


# ====================================================================== discovery with a fake job board
class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class FakeWeb:
    def __init__(self, remotive=(), arbeitnow=(), fail_remotive_terms=(), fail_arbeitnow=False):
        self.remotive, self.arbeitnow = list(remotive), list(arbeitnow)
        self.fail_remotive_terms, self.fail_arbeitnow = set(fail_remotive_terms), fail_arbeitnow
        self.calls = []

    def get(self, url, params=None, **kwargs):
        self.calls.append((url, dict(params or {})))
        if "remotive" in url:
            if params["search"] in self.fail_remotive_terms:
                raise httpx.HTTPError("remotive is down")
            return FakeResponse({"jobs": self.remotive})
        if self.fail_arbeitnow:
            raise httpx.HTTPError("arbeitnow is down")
        return FakeResponse({"data": self.arbeitnow})

    def searches(self):
        return [p["search"] for url, p in self.calls if "remotive" in url]


def remotive(job_id, title, company="Acme", location="Worldwide", tags=(), desc="<p>We are hiring for this role and offer a great team.</p>", posted="2026-11-20T10:00:00"):
    return {"id": job_id, "title": title, "company_name": company, "candidate_required_location": location, "tags": list(tags),
            "description": desc, "url": f"https://remotive.com/jobs/{job_id}", "publication_date": posted, "job_type": "full_time", "salary": ""}


def arbeitnow(slug, title, company="Acme GmbH", location="Berlin", remote=False, tags=(), desc="<p>We are hiring for this role and offer a great team.</p>"):
    return {"slug": slug, "title": title, "company_name": company, "location": location, "remote": remote, "job_types": ["full_time"],
            "description": desc, "url": f"https://arbeitnow.com/{slug}", "tags": list(tags)}


@pytest.fixture()
def web(monkeypatch):
    job_discovery.clear_cache()

    def install(**kwargs):
        fake = FakeWeb(**kwargs)
        monkeypatch.setattr(job_discovery.httpx, "get", fake.get)
        return fake

    yield install
    job_discovery.clear_cache()


BOARD = [
    remotive(1, "Inside Sales Contractor", desc="<p>Sales representatives earning up to 45K working remotely for a finance start up.</p>"),
    remotive(2, "Freelance Writer", desc="<p>Create articles and blog posts on a variety of topics for our clients.</p>"),
    remotive(3, "Senior React Developer", tags=["react", "javascript"], desc="<p>Build interfaces with React and TypeScript for our product.</p>"),
    remotive(4, "Frontend Engineer", desc="<p>Build web apps. Experience with React preferred for this role.</p>"),
    remotive(5, "Frontend Developer", location="USA Only", desc="<p>Build web apps in React, US residents only for this role.</p>"),
]


def test_searching_for_a_role_returns_only_relevant_jobs_best_first(web):
    fake = web(remotive=BOARD)
    jobs, errors, stats = discover("Reactjs Frontend Developer", "india", 15, ["remotive"])
    assert errors == {}
    assert {j["title"] for j in jobs} == {"Senior React Developer", "Frontend Engineer"}
    assert [j["relevance"] for j in jobs] == sorted((j["relevance"] for j in jobs), reverse=True)
    assert stats["considered"] == 4 and stats["hidden"] == 2           # the USA-only job is excluded by location first
    assert stats["searched_for"] == {"skills": ["React"], "role": ["frontend", "developer"], "terms": ["frontend developer", "react"]}


def test_short_phrases_are_sent_to_the_board_and_not_the_raw_sentence(web):
    fake = web(remotive=BOARD)
    discover("Reactjs Frontend Developer", None, 15, ["remotive"])
    assert fake.searches() == ["frontend developer", "react"]
    assert all(p["limit"] == 100 for url, p in fake.calls)


def test_repeated_searches_use_the_cache_and_do_not_hit_the_board_again(web):
    fake = web(remotive=BOARD)
    discover("Reactjs Frontend Developer", None, 15, ["remotive"])
    assert len(fake.calls) == 2
    discover("Reactjs Frontend Developer", None, 15, ["remotive"])
    assert len(fake.calls) == 2
    discover("react developer", None, 15, ["remotive"])                  # "react" is cached, "react developer" is new
    assert fake.searches() == ["frontend developer", "react", "react developer"]


def test_jobs_found_by_both_phrases_are_not_duplicated(web):
    web(remotive=BOARD)
    jobs, _, _ = discover("Reactjs Frontend Developer", None, 15, ["remotive"])
    assert len([j["source_id"] for j in jobs]) == len({j["source_id"] for j in jobs})


def test_a_failed_phrase_does_not_lose_the_other(web):
    fake = web(remotive=BOARD, fail_remotive_terms={"frontend developer"})
    jobs, errors, _ = discover("Reactjs Frontend Developer", None, 15, ["remotive"])
    assert errors == {} and jobs


def test_a_source_that_fails_completely_is_reported_and_the_other_still_works(web):
    web(remotive=BOARD, fail_remotive_terms={"frontend developer", "react"}, arbeitnow=[arbeitnow("a1", "React Developer", location="Berlin", tags=["react"])])
    jobs, errors, _ = discover("Reactjs Frontend Developer", None, 15, ["remotive", "arbeitnow"])
    assert list(errors) == ["remotive"] and "source unavailable" in errors["remotive"]
    assert [j["title"] for j in jobs] == ["React Developer"]


def test_arbeitnow_listings_are_found_even_though_the_listing_never_says_reactjs(web):
    fake = web(arbeitnow=[
        arbeitnow("a1", "React Developer", tags=["react"]),
        arbeitnow("a2", "Warehouse Operator", desc="<p>Pick and pack orders in our warehouse every day.</p>"),
        arbeitnow("a3", "Frontend Entwickler (Remote)", location="Hamburg", remote=True, desc="<p>Frontend team using React and TypeScript daily.</p>"),
    ])
    jobs, _, stats = discover("Reactjs Frontend Developer", None, 15, ["arbeitnow"])
    assert {j["title"] for j in jobs} == {"React Developer", "Frontend Entwickler (Remote)"}
    assert stats["hidden"] == 1
    assert sorted(p["page"] for url, p in fake.calls) == [1, 2]


def test_a_location_keeps_only_matching_or_remote_jobs_on_arbeitnow(web):
    web(arbeitnow=[arbeitnow("a1", "React Developer", location="Berlin", tags=["react"]), arbeitnow("a2", "React Developer II", location="Pune", tags=["react"]),
                   arbeitnow("a3", "React Developer III", location="Munich", remote=True, tags=["react"])])
    jobs, _, _ = discover("react developer", "pune", 15, ["arbeitnow"])
    assert {j["title"] for j in jobs} == {"React Developer II", "React Developer III"}


def test_worldwide_remote_jobs_are_kept_for_any_location(web):
    web(remotive=[remotive(1, "React Developer", location="Worldwide", tags=["react"]), remotive(2, "React Developer", location="Germany Only", tags=["react"]),
                  remotive(3, "React Engineer", location="Anywhere", tags=["react"]), remotive(4, "React Engineer II", location="India", tags=["react"])])
    jobs, _, _ = discover("react developer", "india", 15, ["remotive"])
    assert {j["source_id"] for j in jobs} == {"1", "3", "4"}


def test_the_limit_is_applied_after_ranking_not_before(web):
    web(remotive=[remotive(1, "Developer", desc="<p>General role with plenty of detail about the work here.</p>"),
                  remotive(2, "Senior React Developer", tags=["react"]), remotive(3, "React Developer", tags=["react"]), remotive(4, "Frontend Engineer")])
    jobs, _, _ = discover("Reactjs Frontend Developer", None, 2, ["remotive"])
    assert len(jobs) == 2 and all("React" in j["title"] or "Frontend" in j["title"] for j in jobs)


def test_a_search_with_nothing_meaningful_makes_no_requests(web):
    fake = web(remotive=BOARD)
    jobs, errors, stats = discover("remote jobs", None, 15, ["remotive", "arbeitnow"])
    assert jobs == [] and errors == {} and stats["too_generic"] is True and fake.calls == []


def test_the_same_pipeline_serves_non_software_roles(web):
    web(remotive=[remotive(1, "Registered Nurse", desc="<p>Provide patient care on our ward and support the team.</p>"),
                  remotive(2, "Backend Developer", tags=["python"]), remotive(3, "Nurse Practitioner", desc="<p>Lead a clinic and see patients each day here.</p>")])
    jobs, _, stats = discover("registered nurse", None, 15, ["remotive"])
    assert {j["title"] for j in jobs} == {"Registered Nurse", "Nurse Practitioner"} and stats["hidden"] == 1


def test_listings_missing_a_company_or_a_real_description_are_dropped(web):
    web(remotive=[remotive(1, "React Developer", company="", tags=["react"]), remotive(2, "React Developer", desc="<p>short</p>", tags=["react"]),
                  remotive(3, "React Developer", tags=["react"])])
    jobs, _, _ = discover("react developer", None, 15, ["remotive"])
    assert [j["source_id"] for j in jobs] == ["3"]


# ====================================================================== honest scoring
def cand(**kw):
    base = {"skills": {}, "years_experience": None, "corpus": "", "education_level": 0, "location": "", "preferred_locations": [],
            "employment_preferences": [], "target_roles": []}
    base.update(kw)
    return base


def job(title, description, **kw):
    base = {"title": title, "company": "Acme", "description": description, "location": "Worldwide", "remote": True, "job_type": "full_time"}
    base.update(kw)
    return base


FRONTEND = cand(
    skills={"React": "profile", "JavaScript": "profile", "CSS": "profile"}, target_roles=["Frontend Developer"],
    corpus="react components accessibility design systems testing", employment_preferences=["full_time", "remote"],
)
SALES_JOB = job(
    "Inside Sales Contractor",
    "About us. We are a financial services start up focusing on helping consumers improve credit profiles. We are seeking KPI driven "
    "sales representatives looking to earn up to 45K in their first year while working remotely. We offer comprehensive training "
    "and continuous support for every representative on the team.",
)


def comp(result, key):
    return next(c for c in result["components"] if c["key"] == key)


def test_a_remote_full_time_job_in_another_field_is_not_a_good_match():
    result = score_job(SALES_JOB, FRONTEND)
    assert comp(result, "location")["score"] == 1.0 and comp(result, "preferences")["score"] == 1.0   # the old inflation
    assert comp(result, "role")["score"] == 0.0
    assert result["score"] == 30 and result["label"] == "weak"
    assert any("Capped at 30" in n for n in result["notes"])


def test_a_job_that_fits_the_role_and_skills_scores_strong():
    result = score_job(job("Senior Frontend Developer", "Build interfaces with React, JavaScript and CSS in a design system team."), FRONTEND)
    assert comp(result, "role")["score"] == 1.0 and comp(result, "skills")["score"] == 1.0
    assert result["score"] >= 75 and result["label"] == "strong"


def test_a_job_title_that_names_one_of_your_skills_counts_as_relevant():
    result = score_job(job("React Engineer", "Work with React and JavaScript every day on our product."), FRONTEND)
    assert comp(result, "role")["score"] >= 0.6


def test_a_differently_titled_job_is_not_capped_when_your_skills_match():
    result = score_job(job("Software Engineer", "We use React, JavaScript and CSS across the product."), FRONTEND)
    assert comp(result, "skills")["score"] == 1.0 and result["score"] > 30 and not any("Capped" in n for n in result["notes"])


def test_the_role_factor_is_left_out_when_the_candidate_has_no_target_role():
    result = score_job(job("Senior Frontend Developer", "Build interfaces with React and JavaScript daily."), cand(skills={"React": "profile"}))
    assert comp(result, "role")["score"] is None and result["score"] is not None          # skills alone still give a score


def test_location_and_job_type_alone_never_produce_a_score():
    result = score_job(job("Great Opportunity", "A remote role."), cand(employment_preferences=["full_time", "remote"]))
    assert comp(result, "location")["score"] == 1.0 and comp(result, "preferences")["score"] == 1.0
    assert result["score"] is None and result["label"] == "unknown"
    assert "Location and job type alone are not enough" in result["notes"][0]


def test_the_same_rules_apply_to_other_professions():
    nurse = cand(skills={}, target_roles=["Registered Nurse"], corpus="patient care ward nursing", employment_preferences=["full_time"])
    close = score_job(job("Staff Nurse", "Provide patient care on our busy ward alongside an experienced nursing team.", remote=False, location="Pune"), nurse)
    far = score_job(job("Backend Developer", "Build Python services and APIs for our platform team every day.", remote=False, location="Pune"), nurse)
    assert comp(close, "role")["score"] >= 0.7
    assert comp(far, "role")["score"] < 0.15 and far["score"] <= 30


def test_the_new_role_weight_is_part_of_the_defaults():
    assert DEFAULT_WEIGHTS["role"] == 20 and sum(DEFAULT_WEIGHTS.values()) == 100
