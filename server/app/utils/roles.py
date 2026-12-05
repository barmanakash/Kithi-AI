"""Role and search-query understanding. Works for any field, not just software.

A search such as "Reactjs Frontend Developer" is split into
  * skills        words the skill vocabulary recognises (Reactjs -> React), and
  * role words    what the job is called (frontend, developer).
Common spellings and synonyms are treated as the same word (front-end, front end, frontend).
Role words are either *specific* (they define the field: frontend, nurse, accountant) or *generic*
(developer, manager, specialist: they only name the kind of position).

`job_relevance` then says how well a listing matches what was asked, and why. It is deterministic,
needs no AI, and is used both to filter job-board results and to judge a job against the roles in
a candidate's own profile.
"""
import re
from dataclasses import dataclass, field

from app.utils.skills import ALIASES, canonical, extract_skills

# Spelling variants written as two words or with a hyphen.
_COMPOUNDS = [
    (re.compile(r"\bfront[\s-]?end\b"), "frontend"),
    (re.compile(r"\bback[\s-]?end\b"), "backend"),
    (re.compile(r"\bfull[\s-]?stack\b"), "fullstack"),
    (re.compile(r"\bdev[\s-]?ops\b"), "devops"),
    (re.compile(r"\bmachine learning\b"), "machinelearning"),
    (re.compile(r"\bdata scien(?:ce|tist)s?\b"), "datascientist"),
    (re.compile(r"\bproduct owner\b"), "productowner"),
    (re.compile(r"\bproject manager\b"), "projectmanager"),
    (re.compile(r"\bproduct manager\b"), "productmanager"),
    (re.compile(r"\bhuman resources\b"), "hr"),
    (re.compile(r"\bcustomer (?:support|service|success)\b"), "customersupport"),
]

# Words that mean the same thing for search purposes. The first key is the shared name.
_SYNONYM_GROUPS = {
    "developer": {"developer", "dev", "engineer", "programmer", "coder", "swe", "sde"},
    "frontend": {"frontend", "clientside"},
    "backend": {"backend", "serverside"},
    "devops": {"devops", "sre", "reliability", "infrastructure"},
    "qa": {"qa", "tester", "testing", "sdet"},
    "machinelearning": {"machinelearning", "ml"},
    "datascientist": {"datascientist"},
    "mobile": {"mobile", "android", "ios"},
    "designer": {"designer", "ux"},
    "recruiter": {"recruiter", "recruitment", "talent"},
    "accountant": {"accountant", "accounting"},
    "nurse": {"nurse", "nursing"},
}
_CANON = {word: key for key, words in _SYNONYM_GROUPS.items() for word in words}

# Say what kind of position it is but not which field: they are matched, but weigh less.
GENERIC_ROLE_WORDS = {
    "developer", "manager", "specialist", "executive", "associate", "consultant", "officer", "coordinator", "assistant",
}

# Level, mode and filler words: never required to appear in a listing.
_IGNORED = set(
    "senior sr junior jr lead principal staff intern internship trainee entry mid level fresher experienced "
    "remote wfh hybrid onsite job jobs hiring wanted opening openings position positions role roles vacancy "
    "vacancies urgent work from home the a an and or in at for of with to on contract freelance full part time "
    "fulltime parttime software looking need needed required".split()
)

_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.]*")

MIN_RELEVANCE = 0.5
_IN_TITLE, _IN_TAGS, _IN_BODY = 1.0, 0.8, 0.35


def normalize(text: str | None) -> str:
    out = (text or "").lower()
    for pattern, replacement in _COMPOUNDS:
        out = pattern.sub(replacement, out)
    return out


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


def _words(text: str | None) -> list[str]:
    return [_stem(t.rstrip(".")) for t in _TOKEN.findall(normalize(text)) if t.rstrip(".")]


def _key(word: str) -> str:
    return _CANON.get(word, word)


def _keys(text: str | None) -> set[str]:
    return {_key(w) for w in _words(text)}


def _skill_names(skill: str) -> list[str]:
    names = {skill.lower()} | {alias for alias, target in ALIASES.items() if target == skill}
    return sorted(names, key=len, reverse=True)


@dataclass
class QueryProfile:
    skills: list[str] = field(default_factory=list)       # canonical skill names, e.g. "React"
    specific: list[str] = field(default_factory=list)     # field-defining role words, e.g. "frontend"
    generic: list[str] = field(default_factory=list)      # position words, e.g. "developer"
    role_words: list[str] = field(default_factory=list)   # the same role words as written, for display and search
    search_terms: list[str] = field(default_factory=list)  # short phrases to send to job boards (at most 2)

    @property
    def empty(self) -> bool:
        return not (self.skills or self.specific or self.generic)


def parse_query(query: str | None, location: str | None = None) -> QueryProfile:
    raw = query or ""
    skills = list(extract_skills(raw))

    # Take the skills out of the text first, so only role words remain. Spelling variants are
    # merged afterwards ("front end" -> "frontend").
    text = raw.lower()
    for skill in skills:
        for name in _skill_names(skill):
            text = re.sub(rf"(?<![\w+#]){re.escape(name)}(?![\w+#])", " ", text)
    text = normalize(text)

    location_words = set(_words(location))
    role_words: list[str] = []
    for word in _words(text):
        if word in _IGNORED or word in location_words or len(word) < 2:
            continue
        if word not in role_words:
            role_words.append(word)

    specific: list[str] = []
    generic: list[str] = []
    for word in role_words:
        key = _key(word)
        bucket = generic if key in GENERIC_ROLE_WORDS else specific
        if key not in bucket:
            bucket.append(key)

    profile = QueryProfile(skills=skills, specific=specific, generic=generic, role_words=role_words)
    profile.search_terms = _search_terms(profile)
    return profile


def _search_terms(profile: QueryProfile) -> list[str]:
    skill = profile.skills[0].lower() if profile.skills else ""
    phrase = " ".join(profile.role_words)
    if profile.specific:
        terms = [phrase, skill]            # "frontend developer", then "react"
    else:
        terms = [f"{skill} {phrase}".strip(), skill]   # "python developer", then "python"
    unique: list[str] = []
    for term in terms:
        term = term.strip()
        if term and term not in unique:
            unique.append(term)
    return unique[:2]


def _credit(key: str, title: set[str], tags: set[str], body: set[str]) -> float:
    if key in title:
        return _IN_TITLE
    if key in tags:
        return _IN_TAGS
    if key in body:
        return _IN_BODY
    return 0.0


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _head_weighted(credits: list[float]) -> float:
    """Credit for the field-defining words of a role. The last word names the field ("nurse" in
    "registered nurse"); earlier words only narrow it, so matching the field alone is a close match."""
    if len(credits) == 1:
        return credits[0]
    return 0.7 * credits[-1] + 0.3 * _mean(credits[:-1])


def job_relevance(job: dict, profile: QueryProfile) -> dict:
    """How well a job matches a parsed search. Returns {score 0-1, role, skills, reasons}."""
    if profile.empty:
        return {"score": 1.0, "role": None, "skills": None, "reasons": []}

    title_text = job.get("title") or ""
    tags_text = " ".join(job.get("tags") or [])
    body_text = (job.get("description") or "")[:6000]
    title, tags, body = _keys(title_text), _keys(tags_text), _keys(body_text)
    reasons: list[str] = []

    role = None
    if profile.specific or profile.generic:
        specific = [_credit(k, title, tags, body) for k in profile.specific]
        generic = [_credit(k, title, tags, body) for k in profile.generic]
        for key, credit in zip(profile.specific + profile.generic, specific + generic):
            if credit == _IN_TITLE:
                reasons.append(f"title mentions '{key}'")
        if profile.specific:
            frac = _head_weighted(specific)
            role = 0.75 * frac + 0.25 * _mean(generic) if profile.generic else frac
        else:
            role = _mean(generic)

    skills_frac = None
    if profile.skills:
        found_title, found_tags, found_body = set(extract_skills(title_text)), set(extract_skills(tags_text)), set(extract_skills(body_text))
        credits = []
        for skill in profile.skills:
            credit = _IN_TITLE if skill in found_title else _IN_TAGS if skill in found_tags else _IN_BODY if skill in found_body else 0.0
            related = False
            group = normalize(skill.lower())
            if credit < _IN_TAGS and group in _SYNONYM_GROUPS:
                # A skill that is also a field (DevOps) is matched by its related titles (Site Reliability Engineer).
                # Only titles and tags count: related words in a long description prove very little.
                by_name = _credit(group, title, tags, set())
                if by_name > credit:
                    credit, related = by_name, True
            credits.append(credit)
            if credit >= _IN_TAGS:
                where = "title" if credit == _IN_TITLE else "tags"
                reasons.append(f"a {skill}-related term appears in the {where}" if related else f"{skill} appears in the {where}")
        skills_frac = _mean(credits)

    if role is not None and skills_frac is not None:
        score = 0.5 * role + 0.5 * skills_frac     # a skill the person typed counts as much as the role words
    elif role is not None:
        score = role
    else:
        score = skills_frac or 0.0
    # When the search names a skill but no field ("python developer"), the skill *is* the field:
    # a developer job that never mentions it is not a match.
    if skills_frac == 0 and not profile.specific:
        score = min(score, 0.3)
    return {"score": round(score, 3), "role": role, "skills": skills_frac, "reasons": reasons}


def is_relevant(job: dict, profile: QueryProfile) -> bool:
    return job_relevance(job, profile)["score"] >= MIN_RELEVANCE
