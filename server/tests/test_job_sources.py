"""Tests for the Adzuna and company-careers job sources.

Run from the server folder:   python -m pytest tests -q
No internet is used. Every request goes to a fake that records it, and fails the test if anything
other than the expected hosts is contacted.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import pytest
from pydantic import ValidationError

from app.agents import job_discovery
from app.agents.job_discovery import discover, parse_company
from app.schemas.jobs import DiscoverIn

DESC = "We build products used by thousands of customers. You will work on React interfaces and APIs."
ALLOWED_HOSTS = ("https://api.adzuna.com/", "https://boards-api.greenhouse.io/", "https://api.lever.co/", "https://api.ashbyhq.com/")


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=httpx.Request("GET", "https://example.test"), response=httpx.Response(self.status_code))


class FakeWeb:
    """routes: {url prefix: (status, payload)} or {url prefix: an Exception to raise}."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, **kwargs):
        self.calls.append((url, params or {}))
        assert url.startswith(ALLOWED_HOSTS), f"unexpected request to {url}"
        for prefix, reply in self.routes.items():
            if url.startswith(prefix):
                if isinstance(reply, Exception):
                    raise reply
                return FakeResponse(reply[1], reply[0])
        raise AssertionError(f"no fake route for {url}")


@pytest.fixture(autouse=True)
def fresh_cache():
    job_discovery.clear_cache()
    yield
    job_discovery.clear_cache()


def install(monkeypatch, routes):
    web = FakeWeb(routes)
    monkeypatch.setattr(job_discovery.httpx, "get", web.get)
    return web


def configure_adzuna(monkeypatch, app_id="id", key="key", country="in"):
    monkeypatch.setattr(
        job_discovery, "get_settings", lambda: SimpleNamespace(adzuna_app_id=app_id, adzuna_app_key=key, adzuna_country=country)
    )


# ====================================================================== Adzuna
ADZUNA = {
    "results": [
        {
            "id": "1", "title": "Senior <strong>React</strong> Developer", "company": {"display_name": "Acme"},
            "location": {"display_name": "Pune, Maharashtra"}, "description": DESC, "redirect_url": "https://www.adzuna.in/land/ad/1",
            "created": "2026-12-01T10:00:00Z", "salary_min": 1200000, "salary_max": 1800000, "salary_is_predicted": "1", "contract_time": "full_time",
        },
        {
            "id": "2", "title": "Sales Executive", "company": {"display_name": "Beta"}, "location": {"display_name": "Delhi"},
            "description": "Sell insurance products to retail customers every day.", "redirect_url": "https://www.adzuna.in/land/ad/2",
            "created": "2026-12-02T10:00:00Z",
        },
    ]
}


def test_adzuna_without_a_key_says_how_to_set_it_up_and_makes_no_request(monkeypatch):
    configure_adzuna(monkeypatch, app_id="", key="")
    web = install(monkeypatch, {})
    jobs, errors, _ = discover("react developer", None, 10, ["adzuna"])
    assert jobs == [] and web.calls == []
    assert "ADZUNA_APP_ID" in errors["adzuna"]


def test_adzuna_searches_the_country_index_and_hides_unrelated_listings(monkeypatch):
    configure_adzuna(monkeypatch)
    web = install(monkeypatch, {"https://api.adzuna.com/": (200, ADZUNA)})
    jobs, errors, stats = discover("react developer", "india", 10, ["adzuna"])
    assert errors == {}
    assert [j["title"] for j in jobs] == ["Senior React Developer"]
    assert stats["hidden"] == 1
    url, params = web.calls[0]
    assert url == "https://api.adzuna.com/v1/api/jobs/in/search/1"
    assert params["what"] == "react developer" and "where" not in params    # "india" is the country, not a place
    job = jobs[0]
    assert job["source"] == "adzuna" and job["location"] == "Pune, Maharashtra"
    assert job["salary_text"] == "INR 1,200,000-1,800,000 a year (estimated by Adzuna)"


def test_adzuna_is_given_a_city_when_one_is_typed(monkeypatch):
    configure_adzuna(monkeypatch)
    web = install(monkeypatch, {"https://api.adzuna.com/": (200, ADZUNA)})
    discover("react developer", "Pune", 10, ["adzuna"])
    assert web.calls[0][1]["where"] == "Pune"


def test_adzuna_outage_is_reported_and_other_sources_still_work(monkeypatch):
    configure_adzuna(monkeypatch)
    install(monkeypatch, {"https://api.adzuna.com/": httpx.ConnectError("down")})
    jobs, errors, _ = discover("react developer", None, 10, ["adzuna"])
    assert jobs == [] and errors == {"adzuna": "ConnectError: source unavailable"}


# ====================================================================== company careers feeds
GREENHOUSE = {
    "jobs": [
        {"id": 11, "title": "Frontend Engineer", "location": {"name": "Bengaluru, India"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/11",
         "updated_at": "2026-12-01T00:00:00Z", "departments": [{"name": "Engineering"}],
         "content": "&lt;p&gt;Build &lt;b&gt;React&lt;/b&gt; interfaces for our customers every day.&lt;/p&gt;"},
        {"id": 12, "title": "Account Executive", "location": {"name": "Bengaluru, India"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/12",
         "updated_at": "2026-12-01T00:00:00Z", "content": "&lt;p&gt;Sell our software to enterprise customers.&lt;/p&gt;"},
        {"id": 13, "title": "Frontend Engineer", "location": {"name": "New York, NY"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/13",
         "updated_at": "2026-12-01T00:00:00Z", "content": "&lt;p&gt;Build React interfaces in our New York office.&lt;/p&gt;"},
    ]
}
LEVER = [
    {"id": "abc", "text": "Frontend Engineer", "categories": {"location": "Bengaluru", "commitment": "Full-time", "team": "Engineering"},
     "hostedUrl": "https://jobs.lever.co/postman/abc", "descriptionPlain": "Build React interfaces for developers around the world.",
     "createdAt": 1764547200000, "workplaceType": "hybrid"}
]
ASHBY = {
    "jobs": [
        {"id": "a1", "title": "Frontend Engineer", "location": "Remote - India", "isRemote": True, "isListed": True,
         "descriptionPlain": "Build React interfaces for our customers.", "jobUrl": "https://jobs.ashbyhq.com/zed/a1",
         "publishedAt": "2026-12-02T00:00:00Z", "employmentType": "FullTime", "department": "Engineering"},
        {"id": "a2", "title": "Frontend Engineer", "location": "Remote - India", "isRemote": True, "isListed": False,
         "descriptionPlain": "An unlisted draft posting for React interfaces.", "jobUrl": "https://jobs.ashbyhq.com/zed/a2"},
    ]
}
GH = "https://boards-api.greenhouse.io/v1/boards/"
LV = "https://api.lever.co/v0/postings/"
AB = "https://api.ashbyhq.com/posting-api/job-board/"


def test_greenhouse_jobs_are_read_cleaned_and_filtered_by_relevance_and_place(monkeypatch):
    web = install(monkeypatch, {GH + "acme/jobs": (200, GREENHOUSE)})
    jobs, errors, stats = discover("frontend engineer", "india", 10, ["company"], companies=["Acme"])
    assert errors == {}
    assert [j["source_id"] for j in jobs] == ["greenhouse:acme:11"]       # sales role hidden, New York role outside India
    assert (stats["considered"], stats["hidden"]) == (2, 1)
    job = jobs[0]
    assert job["company"] == "Acme" and job["source"] == "company"
    assert "React" in job["description"] and "<" not in job["description"] and "&lt;" not in job["description"]
    assert web.calls[0][1] == {"content": "true"}


def test_a_company_not_on_greenhouse_is_looked_up_on_lever_next(monkeypatch):
    web = install(monkeypatch, {GH + "postman/jobs": (404, None), LV + "postman": (200, LEVER)})
    jobs, errors, _ = discover("frontend engineer", "india", 10, ["company"], companies=["Postman"])
    assert errors == {} and [j["source_id"] for j in jobs] == ["lever:postman:abc"]
    assert jobs[0]["job_type"] == "Full-time" and "2025-12" in jobs[0]["posted_at"]
    assert [c[0] for c in web.calls] == [GH + "postman/jobs", LV + "postman"]          # Ashby never asked


def test_a_prefix_goes_straight_to_that_system_and_unlisted_roles_are_skipped(monkeypatch):
    web = install(monkeypatch, {AB + "zed": (200, ASHBY)})
    jobs, errors, _ = discover("frontend engineer", "india", 10, ["company"], companies=["ashby:zed"])
    assert errors == {} and [j["source_id"] for j in jobs] == ["ashby:zed:a1"]
    assert [c[0] for c in web.calls] == [AB + "zed"]


def test_companies_without_a_feed_are_named_and_the_rest_still_return_jobs(monkeypatch):
    install(
        monkeypatch,
        {
            GH + "ghostco/jobs": (404, None), LV + "ghostco": (404, None), AB + "ghostco": (404, None),
            GH + "acme/jobs": (200, GREENHOUSE),
        },
    )
    jobs, errors, _ = discover("frontend engineer", "india", 10, ["company"], companies=["Ghostco", "Acme"])
    assert [j["source_id"] for j in jobs] == ["greenhouse:acme:11"]
    assert "Ghostco" in errors["company"] and "Acme" not in errors["company"]


def test_a_careers_outage_is_reported_not_hidden(monkeypatch):
    install(monkeypatch, {"https://boards-api.greenhouse.io/": httpx.ConnectError("down")})
    jobs, errors, _ = discover("frontend engineer", "india", 10, ["company"], companies=["Acme"])
    assert jobs == [] and errors == {"company": "ConnectError: source unavailable"}


def test_company_results_are_cached_so_a_repeat_search_makes_no_new_requests(monkeypatch):
    web = install(monkeypatch, {GH + "acme/jobs": (200, GREENHOUSE)})
    discover("frontend engineer", "india", 10, ["company"], companies=["Acme"])
    discover("react engineer", "india", 10, ["company"], companies=["Acme"])
    assert len(web.calls) == 1


# ====================================================================== safety
@pytest.mark.parametrize(
    "entry,expected",
    [
        ("Razorpay", (None, "razorpay", "Razorpay")),
        ("lever:cred", ("lever", "cred", "Cred")),
        ("Tata Consultancy", (None, "tataconsultancy", "Tata Consultancy")),
        ("http://169.254.169.254/latest", None),
        ("file:///etc/passwd", None),
        ("evil:thing", None),
        ("", None),
        ("--", None),
    ],
)
def test_company_names_become_safe_slugs_and_urls_are_refused(entry, expected):
    assert parse_company(entry) == expected


def test_a_slug_can_never_contain_a_path_or_dot():
    assert parse_company("a/b/c")[1] == "abc"
    assert parse_company("evil.com")[1] == "evilcom"


def test_company_source_needs_names_and_names_are_validated():
    with pytest.raises(ValidationError):
        DiscoverIn(query="react developer", sources=["company"])
    for bad in ["<script>alert(1)</script>", "a", "x" * 61, "https://evil.example/x"]:
        with pytest.raises(ValidationError):
            DiscoverIn(query="react developer", sources=["company"], companies=[bad])
    ok = DiscoverIn(query="react developer", sources=["company"], companies=[" Razorpay ", "lever:cred", "Razorpay"])
    assert ok.companies == ["Razorpay", "lever:cred"]


def test_only_the_listed_sources_are_accepted():
    for name in ["naukri", "linkedin", "indeed", "https://evil.example"]:
        with pytest.raises(ValidationError):
            DiscoverIn(query="react developer", sources=[name])
    assert DiscoverIn(query="react developer", sources=["adzuna", "adzuna"]).sources == ["adzuna"]


# ====================================================================== place matching
def test_indian_cities_and_states_match_an_india_search_but_other_places_do_not():
    ok = job_discovery._location_ok
    assert ok({"source": "arbeitnow", "location": "Hyderabad, Telangana", "remote": False}, "india") is True
    assert ok({"source": "company", "location": "Bengaluru", "remote": False}, "india") is True
    assert ok({"source": "arbeitnow", "location": "Berlin", "remote": False}, "india") is False
    assert ok({"source": "company", "location": "New York, NY", "remote": False}, "india") is False
    assert ok({"source": "company", "location": "Anywhere", "remote": True}, "india") is True
    assert ok({"source": "remotive", "location": "USA Only", "remote": True}, "india") is False
