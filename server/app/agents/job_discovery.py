"""Job Discovery Agent.

Only fetches from an explicit allow-list of public job-board APIs that publish listings for reuse.
Users cannot point it at arbitrary URLs. Source failures are reported, never hidden.

How a search works:
  1. The query is understood, not passed through: "Reactjs Frontend Developer" becomes the skill
     React plus the role words frontend + developer (see app.utils.roles).
  2. Short search phrases are sent to each board. Results are cached for a while so repeated searches
     do not hit the boards again.
  3. Every listing is checked against what was asked. Unrelated listings are dropped and counted, and
     the rest are ranked by relevance. This works the same way for any field of work.
"""
import logging
import threading
import time

import httpx

from app.utils.html_text import html_to_text
from app.utils.roles import MIN_RELEVANCE, job_relevance, parse_query

logger = logging.getLogger("kithi.discovery")

HEADERS = {"User-Agent": "KithiAI/0.1 (local career assistant)", "Accept": "application/json"}
TIMEOUT = httpx.Timeout(15.0, connect=5.0)

CACHE_TTL_SECONDS = 1800      # keep results for 30 minutes to go easy on the job boards
CACHE_MAX_ENTRIES = 64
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


def fetch_remotive(profile) -> list[dict]:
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


def fetch_arbeitnow(profile) -> list[dict]:
    """Arbeitnow has no search option, so a few recent pages are fetched once and filtered locally."""
    jobs: list[dict] = []
    for page in range(1, ARBEITNOW_PAGES + 1):
        try:
            jobs.extend(_cached(("arbeitnow", page), lambda p=page: _arbeitnow_page(p)))
        except httpx.HTTPError:
            if page == 1:
                raise                      # nothing at all: report the source as unavailable
            logger.warning("Arbeitnow page %s failed; using the pages already fetched", page)
            break
    return jobs


SOURCES = {"remotive": fetch_remotive, "arbeitnow": fetch_arbeitnow}


# ---------------------------------------------------------------------- shared
def _location_ok(job: dict, location: str | None) -> bool:
    if not location:
        return True
    wanted = location.lower().strip()
    where = (job.get("location") or "").lower()
    if wanted in where:
        return True
    if job["source"] == "remotive":
        return any(word in where for word in _ANYWHERE)     # open to candidates anywhere
    return bool(job.get("remote"))


def discover(query: str, location: str | None, limit: int, sources: list[str]) -> tuple[list[dict], dict[str, str], dict]:
    """Return (jobs, errors_by_source, stats). Jobs are relevant to the query and sorted best first."""
    profile = parse_query(query, location)
    stats = {
        "considered": 0,
        "hidden": 0,
        "too_generic": profile.empty,
        "searched_for": {"skills": profile.skills, "role": profile.role_words, "terms": profile.search_terms},
    }
    errors: dict[str, str] = {}
    if profile.empty:
        return [], errors, stats

    kept: list[dict] = []
    for name in sources:
        try:
            candidates = SOURCES[name](profile)
        except httpx.HTTPError as exc:
            errors[name] = f"{type(exc).__name__}: source unavailable"
            logger.warning("Source %s failed: %s", name, exc)
            continue
        except (ValueError, KeyError, TypeError) as exc:
            errors[name] = "unexpected response format"
            logger.warning("Source %s returned unexpected data: %s", name, exc)
            continue

        usable = [j for j in candidates if j["title"] and j["company"] and len(j["description"]) >= 20 and _location_ok(j, location)]
        relevant = []
        for job in usable:
            verdict = job_relevance(job, profile)
            if verdict["score"] >= MIN_RELEVANCE:
                relevant.append({**job, "relevance": verdict["score"], "relevance_reasons": verdict["reasons"][:4]})
        stats["considered"] += len(usable)
        stats["hidden"] += len(usable) - len(relevant)

        relevant.sort(key=lambda j: j.get("posted_at") or "", reverse=True)      # newest first...
        relevant.sort(key=lambda j: j["relevance"], reverse=True)                 # ...then best match first (stable)
        kept.extend(relevant[:limit])

    kept.sort(key=lambda j: j["relevance"], reverse=True)
    return kept, errors, stats
