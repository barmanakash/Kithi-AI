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
ALLOWED_HOSTS = ("https://api.adzuna.com/", "https://boards-api.greenhouse.io/", "https://api.lever.co/", "https://api.ashbyhq.com/", "https://jsearch.p.rapidapi.com/", "https://www.arbeitnow.com/")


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
        self.routes, self.calls, self.headers = routes, [], []

    def get(self, url, params=None, **kwargs):
        self.calls.append((url, params or {}))
        self.headers.append(kwargs.get("headers") or {})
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


def configure_adzuna(monkeypatch, app_id="id", key="key", country="in", rapidapi="", jsearch_country="in", global_countries="in,us,gb"):
    monkeypatch.setattr(
        job_discovery,
        "get_settings",
        lambda: SimpleNamespace(
            adzuna_app_id=app_id, adzuna_app_key=key, adzuna_country=country, adzuna_global_countries=global_countries,
            rapidapi_key=rapidapi, jsearch_country=jsearch_country,
        ),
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


def test_adzuna_with_no_place_typed_searches_every_listed_country(monkeypatch):
    configure_adzuna(monkeypatch, global_countries="in,us,gb")
    web = install(monkeypatch, {"https://api.adzuna.com/": (200, ADZUNA)})
    jobs, errors, _ = discover("react developer", None, 10, ["adzuna"])
    assert errors == {}
    assert sorted(c[0] for c in web.calls) == [f"https://api.adzuna.com/v1/api/jobs/{c}/search/1" for c in ("gb", "in", "us")]
    assert all(c[1]["what"] == "react developer" and "where" not in c[1] for c in web.calls)
    assert sorted(j["source_id"] for j in jobs) == ["gb:1", "in:1", "us:1"]      # same id in different countries stays separate


def test_a_worldwide_search_still_works_when_one_country_fails(monkeypatch):
    configure_adzuna(monkeypatch, global_countries="in,us")
    base = "https://api.adzuna.com/v1/api/jobs/"
    install(monkeypatch, {base + "in/": (200, ADZUNA), base + "us/": httpx.ConnectError("down")})
    jobs, errors, _ = discover("react developer", None, 10, ["adzuna"])
    assert errors == {} and [j["source_id"] for j in jobs] == ["in:1"]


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


# ====================================================================== JSearch (Google for Jobs)
JSEARCH = {
    "data": [
        {"job_id": "j1", "job_title": "Senior React Developer", "employer_name": "Globex Corporation", "job_publisher": "LinkedIn",
         "job_apply_link": "https://www.linkedin.com/jobs/view/1", "job_description": DESC, "job_city": "Bengaluru",
         "job_state": "Karnataka", "job_country": "IN", "job_is_remote": False, "job_employment_type": "FULLTIME",
         "job_posted_at_datetime_utc": "2026-12-03T08:00:00.000Z", "job_min_salary": 1500000, "job_max_salary": 2500000,
         "job_salary_currency": "INR", "job_salary_period": "YEAR"},
        {"job_id": "j2", "job_title": "Sales Executive", "employer_name": "Initech", "job_publisher": "Indeed",
         "job_apply_link": "https://in.indeed.com/viewjob?jk=2", "job_description": "Sell insurance products to retail customers every day.",
         "job_city": "Delhi", "job_country": "IN"},
    ]
}
JS = "https://jsearch.p.rapidapi.com/search"


def test_jsearch_without_a_key_says_how_to_set_it_up_and_makes_no_request(monkeypatch):
    configure_adzuna(monkeypatch, rapidapi="")
    web = install(monkeypatch, {})
    jobs, errors, _ = discover("react developer", None, 10, ["jsearch"])
    assert jobs == [] and web.calls == []
    assert "RAPIDAPI_KEY" in errors["jsearch"]


def test_jsearch_keeps_the_site_a_job_was_posted_on_and_hides_unrelated_ones(monkeypatch):
    configure_adzuna(monkeypatch, rapidapi="secret-key")
    web = install(monkeypatch, {JS: (200, JSEARCH)})
    jobs, errors, stats = discover("react developer", "india", 10, ["jsearch"])
    assert errors == {} and [j["title"] for j in jobs] == ["Senior React Developer"] and stats["hidden"] == 1
    job = jobs[0]
    assert job["tags"] == ["via LinkedIn"] and job["url"] == "https://www.linkedin.com/jobs/view/1"
    assert job["location"] == "Bengaluru, Karnataka, IN" and job["job_type"] == "Full-time"
    assert job["salary_text"] == "INR 1,500,000-2,500,000 per year"
    params = web.calls[0][1]
    assert params["query"] == "react developer in india" and params["country"] == "in" and params["date_posted"] == "month"
    assert web.headers[0]["X-RapidAPI-Key"] == "secret-key"
    assert "secret-key" not in str(params)               # the key travels in a header, never in the address


def test_jsearch_makes_one_request_per_search_and_caches_it(monkeypatch):
    configure_adzuna(monkeypatch, rapidapi="secret-key")
    web = install(monkeypatch, {JS: (200, JSEARCH)})
    discover("react developer", "india", 10, ["jsearch"])
    discover("react developer", "india", 10, ["jsearch"])
    assert len(web.calls) == 1


# ====================================================================== MNC preset
def test_the_mnc_list_skips_companies_without_a_feed_quietly(monkeypatch):
    monkeypatch.setattr(job_discovery, "MNC_PRESET", ("Acme", "Ghostco"))
    install(
        monkeypatch,
        {
            GH + "acme/jobs": (200, GREENHOUSE),
            GH + "ghostco/jobs": (404, None), LV + "ghostco": (404, None), AB + "ghostco": (404, None),
        },
    )
    jobs, errors, _ = discover("frontend engineer", "india", 10, ["mnc"])
    assert [j["source_id"] for j in jobs] == ["greenhouse:acme:11"]
    assert errors == {}                                   # a preset must not fill the screen with warnings


def test_the_mnc_list_reports_an_outage_when_nothing_could_be_reached(monkeypatch):
    monkeypatch.setattr(job_discovery, "MNC_PRESET", ("Acme", "Globex"))
    install(monkeypatch, {"https://boards-api.greenhouse.io/": httpx.ConnectError("down")})
    jobs, errors, _ = discover("frontend engineer", "india", 10, ["mnc"])
    assert jobs == [] and errors == {"mnc": "ConnectError: source unavailable"}


# ====================================================================== paging (infinite scroll)
AN = "https://www.arbeitnow.com/api/job-board-api"


def _gh_jobs(n):
    return {
        "jobs": [
            {"id": i, "title": "Frontend Engineer", "location": {"name": "Bengaluru, India"}, "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{i}",
             "updated_at": "2026-12-01T00:00:00Z", "content": "&lt;p&gt;Build React interfaces for our customers every day.&lt;/p&gt;"}
            for i in range(1, n + 1)
        ]
    }


def _unrelated(n, prefix="x"):
    return [
        {"id": f"{prefix}{i}", "slug": f"{prefix}{i}", "title": "Sales Executive", "company": {"display_name": "Beta"}, "company_name": "Beta",
         "location": {"display_name": "Delhi"}, "description": "Sell insurance products to retail customers every day.", "redirect_url": "https://x.test",
         "created": "2026-12-02T00:00:00Z", "url": "https://x.test", "job_types": [], "tags": [], "remote": False}
        for i in range(n)
    ]


def test_company_matches_are_handed_out_page_by_page_until_none_are_left(monkeypatch):
    install(monkeypatch, {GH + "acme/jobs": (200, _gh_jobs(5))})
    seen, flags = [], []
    for page in (1, 2, 3):
        jobs, _, stats = discover("frontend engineer", "india", 2, ["company"], companies=["Acme"], page=page)
        seen += [j["source_id"] for j in jobs]
        flags.append((len(jobs), stats["has_more"], stats["page"]))
    assert flags == [(2, True, 1), (2, True, 2), (1, False, 3)]
    assert len(set(seen)) == 5                                   # no job is repeated across pages


def test_arbeitnow_page_n_reads_further_back_and_says_when_more_may_exist(monkeypatch):
    web = install(monkeypatch, {AN: (200, {"data": _unrelated(100)})})
    _, _, first = discover("react developer", None, 10, ["arbeitnow"], page=1)
    _, _, second = discover("react developer", None, 10, ["arbeitnow"], page=2)
    assert [c[1]["page"] for c in web.calls] == [1, 2, 3, 4]
    assert first["has_more"] is True and second["has_more"] is True
    web2 = install(monkeypatch, {AN: (200, {"data": _unrelated(3, "y")})})
    job_discovery.clear_cache()
    _, _, small = discover("react developer", None, 10, ["arbeitnow"], page=1)
    assert small["has_more"] is False and len(web2.calls) == 2


def test_adzuna_page_n_asks_adzuna_for_its_page_n(monkeypatch):
    configure_adzuna(monkeypatch)
    web = install(monkeypatch, {"https://api.adzuna.com/": (200, {"results": _unrelated(50)})})
    _, _, stats = discover("react developer", "india", 10, ["adzuna"], page=2)
    assert web.calls and all(c[0].endswith("/search/2") for c in web.calls)
    assert stats["has_more"] is True and stats["page"] == 2
    install(monkeypatch, {"https://api.adzuna.com/": (200, {"results": _unrelated(7, "z")})})
    job_discovery.clear_cache()
    _, _, last = discover("react developer", "india", 10, ["adzuna"], page=3)
    assert last["has_more"] is False


def test_a_worldwide_adzuna_search_pages_every_country(monkeypatch):
    configure_adzuna(monkeypatch, global_countries="in,us")
    web = install(monkeypatch, {"https://api.adzuna.com/": (200, ADZUNA)})
    discover("react developer", None, 10, ["adzuna"], page=2)
    assert sorted(c[0] for c in web.calls) == [f"https://api.adzuna.com/v1/api/jobs/{c}/search/2" for c in ("in", "us")]


def test_jsearch_page_n_and_its_full_page_size(monkeypatch):
    configure_adzuna(monkeypatch, rapidapi="secret-key")
    web = install(monkeypatch, {JS: (200, {"data": [{"job_id": f"j{i}", "job_title": "Sales Executive", "employer_name": "Beta", "job_publisher": "Indeed",
                                                      "job_description": "Sell insurance products to retail customers every day.", "job_apply_link": "https://x.test"}
                                                     for i in range(10)]})})
    _, _, stats = discover("react developer", "india", 10, ["jsearch"], page=3)
    assert web.calls[0][1]["page"] == 3 and stats["has_more"] is True
    install(monkeypatch, {JS: (200, JSEARCH)})
    job_discovery.clear_cache()
    _, _, short = discover("react developer", "india", 10, ["jsearch"], page=1)
    assert short["has_more"] is False


def test_the_page_number_is_limited_and_validated():
    assert DiscoverIn(query="react developer").page == 1
    assert DiscoverIn(query="react developer", page=10).page == 10
    for bad in (0, 11, -1):
        with pytest.raises(ValidationError):
            DiscoverIn(query="react developer", page=bad)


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
