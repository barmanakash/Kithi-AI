"""Job Discovery Agent.

Only fetches from an explicit allow-list: public job-board APIs that publish listings for reuse
(Remotive, Arbeitnow, Adzuna) and the public careers feeds of Greenhouse, Lever and Ashby. Users
never supply a URL, only a company name that is reduced to a safe slug on those three fixed hosts.
Source failures are reported, never hidden.

How a search works:
  1. The query is understood, not passed through: "Reactjs Frontend Developer" becomes the skill
     React plus the role words frontend + developer (see app.utils.roles).
  2. Short search phrases are sent to each board. Results are cached for a while so repeated searches
     do not hit the boards again.
  3. Every listing is checked against what was asked. Unrelated listings are dropped and counted, and
     the rest are ranked by relevance. This works the same way for any field of work.
"""
import html
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.core.config import get_settings
from app.utils.html_text import html_to_text
from app.utils.roles import MIN_RELEVANCE, job_relevance, parse_query

logger = logging.getLogger("kithi.discovery")

HEADERS = {"User-Agent": "KithiAI/0.1 (local career assistant)", "Accept": "application/json"}
TIMEOUT = httpx.Timeout(15.0, connect=5.0)

CACHE_TTL_SECONDS = 1800      # keep results for 30 minutes to go easy on the job boards
CACHE_MAX_ENTRIES = 256       # company searches use up to three entries per company
REMOTIVE_FETCH = 100          # fetch a wide batch and rank it locally
ARBEITNOW_PAGES = 2
_ANYWHERE = ("worldwide", "anywhere", "global", "international")

_cache: dict[tuple, tuple[float, list[dict]]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cached(key: tuple, fetch):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]
    data = fetch()
    with _cache_lock:
        _cache[key] = (now, data)
        while len(_cache) > CACHE_MAX_ENTRIES:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    return data


# ---------------------------------------------------------------------- Remotive
def _remotive_job(item: dict) -> dict:
    return {
        "title": item.get("title") or "",
        "company": item.get("company_name") or "",
        "location": item.get("candidate_required_location") or "Worldwide",
        "remote": True,
        "job_type": item.get("job_type"),
        "url": item.get("url"),
        "salary_text": item.get("salary") or None,
        "description": html_to_text(item.get("description") or ""),
        "source": "remotive",
        "source_id": str(item.get("id")),
        "tags": item.get("tags") or [],
        "posted_at": item.get("publication_date"),
    }


def _remotive_request(term: str) -> list[dict]:
    response = httpx.get(
        "https://remotive.com/api/remote-jobs",
        params={"search": term, "limit": REMOTIVE_FETCH},
        headers=HEADERS,
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return [_remotive_job(item) for item in response.json().get("jobs", [])]


def fetch_remotive(profile, **_) -> list[dict]:
    """One request per search phrase (at most two). A phrase that fails does not lose the other."""
    jobs: dict[str, dict] = {}
    failures: list[httpx.HTTPError] = []
    for term in profile.search_terms:
        try:
            batch = _cached(("remotive", term), lambda t=term: _remotive_request(t))
        except httpx.HTTPError as exc:
            failures.append(exc)
            continue
        for job in batch:
            jobs.setdefault(job["source_id"], job)
    if failures and len(failures) == len(profile.search_terms):
        raise failures[0]
    return list(jobs.values())


# ---------------------------------------------------------------------- Arbeitnow
def _arbeitnow_page(page: int) -> list[dict]:
    response = httpx.get("https://www.arbeitnow.com/api/job-board-api", params={"page": page}, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    jobs = []
    for item in response.json().get("data", []):
        jobs.append(
            {
                "title": item.get("title") or "",
                "company": item.get("company_name") or "",
                "location": item.get("location") or "",
                "remote": bool(item.get("remote")),
                "job_type": (item.get("job_types") or [None])[0],
                "url": item.get("url"),
                "salary_text": None,
                "description": html_to_text(item.get("description") or ""),
                "source": "arbeitnow",
                "source_id": str(item.get("slug")),
                "tags": item.get("tags") or [],
                "posted_at": None,
            }
        )
    return jobs


def fetch_arbeitnow(profile, page: int = 1, **_) -> list[dict]:
    """Arbeitnow has no search option, so recent pages are fetched and filtered locally.
    Search page N reads Arbeitnow's pages (N-1)*2+1 and N*2, so scrolling goes further back in time."""
    jobs: list[dict] = []
    seen: set[str] = set()
    first = (page - 1) * ARBEITNOW_PAGES + 1
    for number in range(first, first + ARBEITNOW_PAGES):
        try:
            batch = _cached(("arbeitnow", number), lambda p=number: _arbeitnow_page(p))
        except httpx.HTTPError:
            if number == first:
                raise                      # nothing at all: report the source as unavailable
            logger.warning("Arbeitnow page %s failed; using the pages already fetched", number)
            break
        for job in batch:                  # pages can overlap when new listings arrive between requests
            if job["source_id"] not in seen:
                seen.add(job["source_id"])
                jobs.append(job)
    return jobs


SOURCES = {}   # filled in below, after every fetcher is defined

# Sources that already filter by place on their own side, so the local location check is skipped.
SERVER_FILTERED = {"adzuna", "jsearch"}


class SourceNotConfigured(Exception):
    """A source that needs setup (for example an API key) has not been set up."""


# ---------------------------------------------------------------------- Adzuna
# Adzuna is a licensed job-search API with an India index. It needs a free key (see .env.example).
ADZUNA_RESULTS = 50
_CURRENCY = {
    "in": "INR ", "gb": "GBP ", "us": "USD ", "au": "AUD ", "ca": "CAD ", "sg": "SGD ", "nz": "NZD ", "ch": "CHF ", "za": "ZAR ",
    "de": "EUR ", "nl": "EUR ", "fr": "EUR ", "at": "EUR ", "be": "EUR ", "es": "EUR ", "it": "EUR ", "pl": "PLN ", "br": "BRL ", "mx": "MXN ",
}
ADZUNA_WORKERS = 8
_COUNTRY_NAMES = {"india"}


def _adzuna_salary(item: dict, country: str) -> str | None:
    low, high = item.get("salary_min"), item.get("salary_max")
    if not low and not high:
        return None
    prefix = _CURRENCY.get(country, "")
    text = f"{prefix}{int(low):,}-{int(high):,} a year" if low and high and int(low) != int(high) else f"{prefix}{int(low or high):,} a year"
    return text + (" (estimated by Adzuna)" if str(item.get("salary_is_predicted")) == "1" else "")


def _adzuna_job(item: dict, country: str) -> dict:
    title = item.get("title") or ""
    location = ((item.get("location") or {}).get("display_name")) or ""
    return {
        "title": re.sub(r"</?strong>", "", title),
        "company": ((item.get("company") or {}).get("display_name")) or "",
        "location": location,
        "remote": "remote" in f"{title} {location}".lower(),
        "job_type": item.get("contract_time") or item.get("contract_type"),
        "url": item.get("redirect_url"),
        "salary_text": _adzuna_salary(item, country),
        "description": html_to_text(item.get("description") or ""),
        "source": "adzuna",
        "source_id": f"{country}:{item.get('id')}",
        "tags": [],
        "posted_at": item.get("created"),
    }


def _adzuna_request(country: str, app_id: str, app_key: str, term: str, where: str | None, page: int = 1) -> list[dict]:
    params = {"app_id": app_id, "app_key": app_key, "what": term, "results_per_page": ADZUNA_RESULTS, "content-type": "application/json"}
    if where:
        params["where"] = where
    response = httpx.get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}", params=params, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return [_adzuna_job(item, country) for item in response.json().get("results", [])]


def _adzuna_worldwide(profile, settings, home: str, page: int = 1) -> list[dict]:
    """No place typed: search every country in ADZUNA_GLOBAL_COUNTRIES at once, using the most specific phrase."""
    countries = [c.strip().lower() for c in (settings.adzuna_global_countries or "").split(",") if c.strip()] or [home]
    term = profile.search_terms[0]

    def one(country: str):
        try:
            return _cached(("adzuna", country, term, None, page), lambda: _adzuna_request(country, settings.adzuna_app_id, settings.adzuna_app_key, term, None, page))
        except httpx.HTTPError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=ADZUNA_WORKERS) as pool:
        results = list(pool.map(one, countries))
    failures = [r for r in results if isinstance(r, httpx.HTTPError)]
    if failures and len(failures) == len(countries):
        raise failures[0]
    jobs: dict[str, dict] = {}
    for result in results:
        if not isinstance(result, httpx.HTTPError):
            for job in result:
                jobs.setdefault(job["source_id"], job)
    return list(jobs.values())


def fetch_adzuna(profile, location=None, page: int = 1, **_) -> list[dict]:
    settings = get_settings()
    if not (settings.adzuna_app_id and settings.adzuna_app_key):
        raise SourceNotConfigured("not set up: add ADZUNA_APP_ID and ADZUNA_APP_KEY to server/.env, then restart the server. Get a free key at developer.adzuna.com")
    country = (settings.adzuna_country or "in").lower()
    where = None if (location or "").strip().lower() in _COUNTRY_NAMES else ((location or "").strip() or None)
    if not (location or "").strip():
        return _adzuna_worldwide(profile, settings, country, page)
    jobs: dict[str, dict] = {}
    failures: list[httpx.HTTPError] = []
    for term in profile.search_terms:
        try:
            batch = _cached(("adzuna", country, term, where, page), lambda t=term: _adzuna_request(country, settings.adzuna_app_id, settings.adzuna_app_key, t, where, page))
        except httpx.HTTPError as exc:
            failures.append(exc)
            continue
        for job in batch:
            jobs.setdefault(job["source_id"], job)
    if failures and len(failures) == len(profile.search_terms):
        raise failures[0]
    return list(jobs.values())


# ---------------------------------------------------------------------- Company career pages
# Many companies publish their openings through an applicant-tracking system that offers a public
# JSON feed meant for reuse. Only these three fixed hosts are ever contacted, and the company name is
# reduced to a safe slug first, so a user cannot point this at an arbitrary address.
MAX_COMPANIES = 15
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
_PREFIXES = ("greenhouse", "lever", "ashby")


def parse_company(entry: str) -> tuple[str | None, str, str] | None:
    """'Razorpay' -> (None, 'razorpay', 'Razorpay'); 'lever:postman' -> ('lever', 'postman', 'Postman'). None if unusable."""
    text = (entry or "").strip()
    ats = None
    if ":" in text:
        prefix, _, rest = text.partition(":")
        if prefix.strip().lower() not in _PREFIXES:
            return None
        ats, text = prefix.strip().lower(), rest.strip()
    slug = re.sub(r"[^a-z0-9]+", "", text.lower()) if " " in text.strip() else re.sub(r"[^a-z0-9-]+", "", text.lower())
    if not _SLUG.match(slug):
        return None
    display = text if any(ch.isupper() for ch in text) or " " in text else slug.replace("-", " ").title()
    return ats, slug, display


def _json_or_none(url: str, params: dict | None = None):
    response = httpx.get(url, params=params, headers=HEADERS, timeout=TIMEOUT, follow_redirects=False)
    if response.status_code in (404, 410):
        return None                      # this company is not on that system
    response.raise_for_status()
    return response.json()


def _greenhouse(slug: str, display: str) -> list[dict] | None:
    data = _json_or_none(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", {"content": "true"})
    if data is None:
        return None
    return [
        {
            "title": item.get("title") or "",
            "company": item.get("company_name") or display,
            "location": (item.get("location") or {}).get("name") or "",
            "remote": "remote" in ((item.get("location") or {}).get("name") or "").lower(),
            "job_type": None,
            "url": item.get("absolute_url"),
            "salary_text": None,
            "description": html_to_text(html.unescape(item.get("content") or "")),
            "source": "company",
            "source_id": f"greenhouse:{slug}:{item.get('id')}",
            "tags": [d.get("name") for d in item.get("departments") or [] if d.get("name")],
            "posted_at": item.get("updated_at"),
        }
        for item in data.get("jobs", [])
    ]


def _lever(slug: str, display: str) -> list[dict] | None:
    data = _json_or_none(f"https://api.lever.co/v0/postings/{slug}", {"mode": "json"})
    if data is None:
        return None
    jobs = []
    for item in data if isinstance(data, list) else []:
        categories = item.get("categories") or {}
        created = item.get("createdAt")
        jobs.append(
            {
                "title": item.get("text") or "",
                "company": display,
                "location": categories.get("location") or "",
                "remote": item.get("workplaceType") == "remote",
                "job_type": categories.get("commitment"),
                "url": item.get("hostedUrl"),
                "salary_text": None,
                "description": item.get("descriptionPlain") or html_to_text(item.get("description") or ""),
                "source": "company",
                "source_id": f"lever:{slug}:{item.get('id')}",
                "tags": [t for t in (categories.get("team"), categories.get("department")) if t],
                "posted_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(created / 1000)) if isinstance(created, (int, float)) else None,
            }
        )
    return jobs


def _ashby(slug: str, display: str) -> list[dict] | None:
    data = _json_or_none(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    if data is None:
        return None
    return [
        {
            "title": item.get("title") or "",
            "company": display,
            "location": item.get("location") or "",
            "remote": bool(item.get("isRemote")),
            "job_type": item.get("employmentType"),
            "url": item.get("jobUrl"),
            "salary_text": None,
            "description": item.get("descriptionPlain") or html_to_text(item.get("descriptionHtml") or ""),
            "source": "company",
            "source_id": f"ashby:{slug}:{item.get('id')}",
            "tags": [t for t in (item.get("department"), item.get("team")) if t],
            "posted_at": item.get("publishedAt"),
        }
        for item in data.get("jobs", [])
        if item.get("isListed", True)
    ]


_ATS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def _company_jobs(ats: str | None, slug: str, display: str) -> list[dict] | None:
    """Open roles for one company, or None if no supported careers feed exists for it. Misses are cached too."""
    for name in ([ats] if ats else list(_ATS)):
        jobs = _cached(("company", name, slug), lambda n=name: _ATS[n](slug, display))
        if jobs is not None:
            return jobs
    return None


def fetch_company_pages(profile, companies=None, **_) -> list[dict]:
    parsed = [p for p in (parse_company(c) for c in (companies or [])[:MAX_COMPANIES]) if p]
    if not parsed:
        raise ValueError("no usable company names were given")
    jobs: list[dict] = []
    not_found: list[str] = []
    failures: list[httpx.HTTPError] = []
    for ats, slug, display in parsed:
        try:
            found = _company_jobs(ats, slug, display)
        except httpx.HTTPError as exc:
            failures.append(exc)
            continue
        if found is None:
            not_found.append(display)
        else:
            jobs.extend(found)
    if failures and len(failures) == len(parsed):
        raise failures[0]
    if not_found:
        raise CompanyFeedsMissing(jobs, not_found)
    return jobs


class CompanyFeedsMissing(Exception):
    """Some companies have no supported public careers feed. Carries the jobs that were found."""

    def __init__(self, jobs: list[dict], names: list[str]):
        super().__init__(", ".join(names))
        self.jobs, self.names = jobs, names


# ---------------------------------------------------------------------- MNC career pages
# A ready-made list of multinational companies that publish openings through Greenhouse, Lever or Ashby.
# It is a starting point: edit it freely. A name with no public feed is skipped quietly, because a
# preset should not fill the screen with warnings. Many large firms (Microsoft, Google, Amazon, TCS,
# Infosys, Accenture) run private careers portals with no public feed, so they cannot be read this way.
MNC_PRESET = (
    "Stripe", "Databricks", "MongoDB", "Cloudflare", "Datadog", "Twilio", "Okta", "Elastic", "GitLab", "Coinbase",
    "Atlassian", "Rubrik", "Confluent", "Fivetran", "Zscaler", "Samsara", "Nutanix", "Snowflake", "HashiCorp", "New Relic",
)
MNC_WORKERS = 8


def fetch_mnc_pages(profile, **_) -> list[dict]:
    entries = [p for p in (parse_company(name) for name in MNC_PRESET) if p]

    def one(entry):
        ats, slug, display = entry
        try:
            return _company_jobs(ats, slug, display)
        except httpx.HTTPError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=MNC_WORKERS) as pool:
        results = list(pool.map(one, entries))
    jobs: list[dict] = []
    failures: list[httpx.HTTPError] = []
    for result in results:
        if isinstance(result, httpx.HTTPError):
            failures.append(result)
        elif result:
            jobs.extend(result)
    if failures and len(failures) == len(entries):
        raise failures[0]
    reachable = sum(1 for r in results if r is not None and not isinstance(r, httpx.HTTPError))
    logger.info("MNC career pages: %s of %s feeds found, %s listings", reachable, len(entries), len(jobs))
    return jobs


# ---------------------------------------------------------------------- JSearch (Google for Jobs)
# JSearch is a licensed API (via RapidAPI) that returns listings Google for Jobs collects from many
# boards, such as LinkedIn and Indeed. Each result keeps the name of the site it was posted on.
# It needs a RapidAPI key, and the free plan has a small monthly allowance, so one request is made per search.
_JSEARCH_TYPES = {"FULLTIME": "Full-time", "PARTTIME": "Part-time", "CONTRACTOR": "Contract", "INTERN": "Internship"}


def _jsearch_salary(item: dict) -> str | None:
    low, high = item.get("job_min_salary"), item.get("job_max_salary")
    if not low and not high:
        return None
    amount = f"{int(low):,}-{int(high):,}" if low and high and int(low) != int(high) else f"{int(low or high):,}"
    period = (item.get("job_salary_period") or "").lower()
    return f"{item.get('job_salary_currency') or ''} {amount}".strip() + (f" per {period}" if period else "")


def _jsearch_job(item: dict) -> dict:
    publisher = item.get("job_publisher")
    return {
        "title": item.get("job_title") or "",
        "company": item.get("employer_name") or "",
        "location": ", ".join(p for p in (item.get("job_city"), item.get("job_state"), item.get("job_country")) if p),
        "remote": bool(item.get("job_is_remote")),
        "job_type": _JSEARCH_TYPES.get(item.get("job_employment_type") or ""),
        "url": item.get("job_apply_link"),
        "salary_text": _jsearch_salary(item),
        "description": html_to_text(item.get("job_description") or ""),
        "source": "jsearch",
        "source_id": str(item.get("job_id")),
        "tags": [f"via {publisher}"] if publisher else [],
        "posted_at": item.get("job_posted_at_datetime_utc"),
    }


def _jsearch_request(key: str, country: str, term: str, location: str | None, page: int = 1) -> list[dict]:
    response = httpx.get(
        "https://jsearch.p.rapidapi.com/search",
        params={"query": f"{term} in {location}" if location else term, "page": page, "num_pages": 1, "country": country, "date_posted": "month"},
        headers={**HEADERS, "X-RapidAPI-Key": key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return [_jsearch_job(item) for item in response.json().get("data") or []]


def fetch_jsearch(profile, location=None, page: int = 1, **_) -> list[dict]:
    settings = get_settings()
    if not settings.rapidapi_key:
        raise SourceNotConfigured("not set up: add RAPIDAPI_KEY to server/.env, then restart the server. Subscribe to the JSearch API on rapidapi.com")
    country = (settings.jsearch_country or "in").lower()
    place = (location or "").strip() or None
    key = settings.rapidapi_key
    return _cached(("jsearch", country, profile.search_terms[0], place, page), lambda: _jsearch_request(key, country, profile.search_terms[0], place, page))


SOURCES.update(
    {
        "remotive": fetch_remotive,
        "arbeitnow": fetch_arbeitnow,
        "adzuna": fetch_adzuna,
        "jsearch": fetch_jsearch,
        "mnc": fetch_mnc_pages,
        "company": fetch_company_pages,
    }
)


# ---------------------------------------------------------------------- shared
_INDIA = {"india"}
_INDIA_PLACES = (
    "india", "bengaluru", "bangalore", "mumbai", "delhi", "gurgaon", "gurugram", "noida", "hyderabad", "pune", "chennai",
    "kolkata", "ahmedabad", "jaipur", "kochi", "cochin", "indore", "chandigarh", "coimbatore", "thiruvananthapuram",
    "karnataka", "maharashtra", "telangana", "tamil nadu", "haryana", "uttar pradesh",
)


def _location_ok(job: dict, location: str | None) -> bool:
    if not location:
        return True
    wanted = location.lower().strip()
    where = (job.get("location") or "").lower()
    if wanted in where:
        return True
    if wanted in _INDIA and any(place in where for place in _INDIA_PLACES):
        return True                                          # a city or state in India
    if job["source"] in ("remotive", "company"):
        return any(word in where for word in _ANYWHERE)     # open to candidates anywhere
    return bool(job.get("remote"))


# Sources that have a real "next page" on their side, and how many results a full page holds. For these,
# search page N asks the source for its page N. Every other source hands over everything it has once, and
# the ranked matches are given out in slices of `limit`.
API_PAGED = {"adzuna": 50, "jsearch": 10, "arbeitnow": 100}
MAX_PAGE = 10


def discover(
    query: str, location: str | None, limit: int, sources: list[str], companies: list[str] | None = None, page: int = 1
) -> tuple[list[dict], dict[str, str], dict]:
    """Return (jobs, errors_by_source, stats) for one page of results. stats["has_more"] says whether a later
    page may hold more. Jobs are relevant to the query and sorted best first."""
    page = max(1, min(int(page), MAX_PAGE))
    profile = parse_query(query, location)
    stats = {
        "considered": 0,
        "hidden": 0,
        "too_generic": profile.empty,
        "has_more": False,
        "page": page,
        "searched_for": {"skills": profile.skills, "role": profile.role_words, "terms": profile.search_terms},
    }
    errors: dict[str, str] = {}
    if profile.empty:
        return [], errors, stats

    kept: list[dict] = []
    for name in sources:
        try:
            candidates = SOURCES[name](profile, location=location, companies=companies, page=page)
        except CompanyFeedsMissing as exc:
            candidates = exc.jobs                     # keep what was found, and say which companies had no feed
            errors[name] = f"no public careers feed found for: {', '.join(exc.names)}. Use Add job to paste their postings"
        except SourceNotConfigured as exc:
            errors[name] = str(exc)
            continue
        except httpx.HTTPError as exc:
            errors[name] = f"{type(exc).__name__}: source unavailable"
            logger.warning("Source %s failed: %s", name, exc)
            continue
        except (ValueError, KeyError, TypeError) as exc:
            errors[name] = "unexpected response format" if name != "company" else str(exc)
            logger.warning("Source %s returned unexpected data: %s", name, exc)
            continue

        place = None if name in SERVER_FILTERED else location
        usable = [j for j in candidates if j["title"] and j["company"] and len(j["description"]) >= 20 and _location_ok(j, place)]
        relevant = []
        for job in usable:
            verdict = job_relevance(job, profile)
            if verdict["score"] >= MIN_RELEVANCE:
                relevant.append({**job, "relevance": verdict["score"], "relevance_reasons": verdict["reasons"][:4]})
        stats["considered"] += len(usable)
        stats["hidden"] += len(usable) - len(relevant)

        relevant.sort(key=lambda j: j.get("posted_at") or "", reverse=True)      # newest first...
        relevant.sort(key=lambda j: j["relevance"], reverse=True)                 # ...then best match first (stable)
        if name in API_PAGED:
            kept.extend(relevant)                                                 # the source already moved on to its page
            if len(candidates) >= API_PAGED[name]:
                stats["has_more"] = True
        else:
            start = (page - 1) * limit
            kept.extend(relevant[start:start + limit])
            if len(relevant) > start + limit:
                stats["has_more"] = True

    kept.sort(key=lambda j: j["relevance"], reverse=True)
    return kept, errors, stats
