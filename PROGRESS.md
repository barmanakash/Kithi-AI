# Kithi AI: Progress and Checklist

Last updated: 30 November 2026

This file tracks what is built, what is tested, and what you have checked yourself. It follows the development phases in the original master prompt. Nothing here is marked as verified unless it was actually run.

## How to read this

| Mark | Meaning |
|---|---|
| **Built** | The code exists and is registered in the app |
| **Passing** | Automated tests exist and were run and passed (in the author's environment, with a stand-in database where needed) |
| **Written, not run** | Tests exist but have not been run yet. Run them on your machine before trusting them |
| **None** | No automated tests cover this yet |
| ☐ / ☑ | Your own manual check. Tick it after you have tried the feature yourself |

Run the whole test suite with:

```powershell
cd C:\Users\ASUS\Downloads\codewithakash\AI_Projects\Kithi\server
pip install -r requirements-dev.txt
python -m pytest tests -q
```

## Phases from the master prompt

| Phase | Scope | Built | Automated tests | Your check |
|---|---|---|---|---|
| 1 | Foundation, dependencies, database, health endpoint | Built | Written, not run (app-builds smoke test) | ☐ |
| 2 | Authentication, candidate profile, resume upload | Built | Written, not run (login, tokens, lockout, isolation). None for upload | ☐ |
| 3 | Ollama and the shared AI service | Built | AI-failure handling Passing. None for retry and timeout logic | ☐ |
| 4 | Resume parsing and intelligence | Built | None | ☐ |
| 5 | Job discovery, analysis and matching (with scam detection) | Built | Passing (scoring, weights, scam rules, URL safety) | ☐ |
| 6 | Resume generation, applications, recruiter outreach | Built | Applications and recruiter files exist, not run by this author. Quality checker Passing. None for generation | ☐ |
| 7 | Career intelligence, interviews, recovery, salary, company research | Built | Recovery and salary Passing. None for the rest | ☐ |
| 8 | Browser assistance with human approval | Built | Passing for safety and planning. Route tests Written, not run | ☐ |
| 9 | Full dashboard and analytics | Built (Overview now uses live numbers for every metric) | Dashboard tests exist, not run by this author | ☐ |
| 10 | Testing, security, optimization, stabilization | In progress | See "Automated tests" below | ☐ |

## The twelve agents

| Agent | Built | Automated tests |
|---|---|---|
| Job Discovery (Remotive, Arbeitnow) | Built | None (needs live websites) |
| Job Analysis (evidence-based scoring) | Built | Passing |
| Resume Intelligence | Built | None |
| Resume Generation (fact-checked, Word export) | Built | None |
| Career Intelligence (skill gaps, roadmaps, progress) | Built | None |
| Application Agent (Application Assistant and Quality Checker) | Built | Passing. Route tests Written, not run |
| Recruiter Outreach (approval gate) | Built | File exists, not run by this author |
| Interview Preparation | Built | None |
| Job Search Recovery | Built | Passing |
| Salary Intelligence | Built | Passing (tax maths, take-home, negotiation checks) |
| Job Scam Detection | Built | Passing |
| Company Research | Built | None |

## The eight differentiators

| Feature | Built | Automated tests |
|---|---|---|
| Career Memory Engine (review, edit, delete) | Built (AI Career Coach, Memory tab) | None |
| Evidence-based job matching | Built | Passing |
| Job Search Recovery | Built | Passing |
| Privacy-first local AI | Built by design: all AI goes through Ollama, no external AI service | Manual check only |
| Career Growth agent (gaps to roadmap and projects) | Built | None |
| Application Quality Checker | Built | Passing |
| GitHub Portfolio Analyzer (public GitHub data, no AI) | Built | None |
| Career Progress Tracker | Built | None |

## Pages (manual check)

Tick each one after you have used it with the backend running.

- ☐ Login and Register
- ☐ Overview (all 11 cards show real numbers, or "-" if something failed to load)
- ☐ AI Job Search (discover, add by hand, saved jobs)
- ☐ Job Matches (ranking, weights editor, re-score)
- ☐ Company Research
- ☐ My Resume (upload, candidate profile, Generated documents tab)
- ☐ Resume Intelligence
- ☐ AI Career Coach (chat, roadmap, progress, GitHub, memory)
- ☐ Interview Lab
- ☐ Recruiter Hub
- ☐ Applications (Kanban, table, timeline, quality check)
- ☐ Application Assistant (needs Playwright, see README)
- ☐ Career Analytics
- ☐ Search Recovery
- ☐ Salary Intelligence
- ☐ Scam Detection
- ☐ Settings (AI status, password, export, delete)

## Security checklist (from the master prompt)

| Requirement | Built | Automated tests |
|---|---|---|
| JWT login and secure password hashing | Built | Written, not run |
| Input validation | Built | Partly covered |
| File upload restrictions (PDF and DOCX, content checked, size cap) | Built | None |
| Authorization checks and per-user data isolation | Built | Written, not run (about 17 record types and 12 lists) |
| Environment variables for secrets | Built | n/a |
| Audit logs | Built | Partly covered |
| Job posts, emails, web pages and uploads treated as untrusted | Built | Passing |
| Prompt-injection protection | Built | Passing |
| Untrusted content can never authorize an external action | Built | Passing for the Application Assistant. Written, not run for applications |
| Nothing submitted, sent or disclosed without explicit approval | Built (applied confirmation, message approval, form-fill approval) | Passing for form filling. Others Written, not run |

## Automated tests

| File | Covers | Status |
|---|---|---|
| `test_core_logic.py` | Injection guard, skill matching, scam rules, URL safety, job scoring and weights, quality checker, candidate helpers, salary maths | Passing (130) |
| `test_data_logic.py` | Candidate profile assembly, every Recovery finding and threshold | Passing (35, against a small in-memory stand-in database) |
| `test_form_assistant.py` | "Never clicks or submits" scan, field classification, plan building, approval checks, session control, real worker process | Passing (69) |
| `test_auth_and_isolation.py` | Every endpoint needs a login, registration, login, lockout, tokens, password change, export, deletion, cross-user access | Written, not run |
| `test_form_assist_routes.py` | Application Assistant routes: local-only access, confirmation, plan binding, isolation, logging | Written, not run |
| `test_applications_dashboard.py` | Applications API, status confirmation, dashboard stats, follow-ups | File exists, not run by this author |
| `test_recruiter_outreach.py` | Recruiter drafts and approval flow | File exists, not run by this author |

The real browser part of the Application Assistant was exercised once on a realistic test form in headless Chromium (reading, filling, refusals, no submission, blocked local requests). That check was not saved as a repository test, and the visible window on Windows has not been tried.

## Differences from the original master prompt

- Folders are `client/` and `server/`, not `frontend/` and `backend/`.
- The default AI model is `qwen2.5:3b`, not `qwen2.5:1.5b`. Switch with `OLLAMA_MODEL` in `server\.env`.
- `server/app/models/` is empty. Request and response shapes live in `schemas/`.
- LangChain is not used. LangGraph routes the Career Coach, and everything else is plain Python.
- The sidebar has three pages beyond the original 13: Company Research, Search Recovery and Application Assistant.
- The Application Assistant is stricter than the prompt required: it never submits at all, because you submit the form yourself.

## Known gaps and backlog

**Testing**
- Not covered at all: resume upload and parsing, resume generation fact-checking, the Career Coach router, career, interview, memory and company research routes, the GitHub analyzer, AI service retry and timeout logic.
- There are no automated frontend tests.
- Run the four "not run" test files and fix anything that fails.

**Verification**
- Try the Application Assistant with a visible window on a harmless public form before using it on a real application.
- No performance testing has been done on low-memory machines, and the first AI request after startup is slower while the model loads.

**Cleanup**
- Two similar pairs of components exist: `components/JobCard.js` and `components/jobs/JobCard.js`, and `components/ManualJobDialog.js` and `components/jobs/AddJobDialog.js`. Check which are still imported, then keep one of each.
- `components/ComingSoon.js` and the "pending pages" code in `App.js` and `navigation.js` are no longer needed now that every page is built.
- `schemas/applications.py` still contains unused `GenerateIn` and `DocumentUpdate` classes. The real ones live in `schemas/generation.py`.
- Check `yarn start` for lint warnings such as an unused `toast` in `Settings.js`.

**Security hardening to consider**
- The login lockout lives in memory, so it resets on restart and does not work across several server processes.
- Logging out does not cancel the token on the server, so a stolen token works until it expires (60 minutes by default).
- `/api/health` is public and shows the app version and database name.
- Web fetching does not defend against DNS rebinding. That is fine for a single-user local app and not for a public server.

**Behavior limits**
- The skill matcher treats a capitalized "Excel" or "Go" at the start of a sentence as the tool, which can cause a false match.
- Job discovery uses two public job boards only.
- GitHub analysis uses GitHub's anonymous limit of 60 requests per hour.
- AI-written text is only as good as the local model. It is fact-checked against your profile, so weak output is dropped or flagged, not invented.

## Quick end-to-end check

Do these in order with the backend, MongoDB and Ollama running.

- ☐ Register a new account, sign out, sign in again
- ☐ Upload a PDF resume and preview its extracted text
- ☐ Fill in the candidate profile and save it
- ☐ Run Resume Intelligence and read the evidence table
- ☐ Search for a job, open one, and read the match breakdown
- ☐ Add a job by hand by pasting a real posting
- ☐ Run a scam check on a pasted listing
- ☐ Tailor a resume and a cover letter for a job, edit one, download the Word file
- ☐ Track the job as an application and run the quality check
- ☐ Mark it Applied and confirm that Kithi asks you to confirm you submitted it yourself
- ☐ Draft a recruiter message, approve it, and open the email link
- ☐ Create a learning roadmap and tick a milestone
- ☐ Start a mock interview and answer one question
- ☐ Research a company, then open Search Recovery and Career Analytics
- ☐ Open the Application Assistant on a harmless public form, review the plan, fill it, and confirm nothing was submitted
- ☐ Export your data from Settings, then confirm the file has no password hash
- ☐ Sign in as a second user and confirm the first user's data is not visible
