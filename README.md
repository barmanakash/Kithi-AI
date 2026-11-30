# Kithi AI

**Find the right opportunity. Become the right candidate. Apply with confidence.**

Kithi AI is a privacy-first, local-AI career assistant. It helps you discover jobs, see exactly why a job does or does not fit you, tailor your resume, prepare applications and interviews, and track your whole search in one place. The AI runs on your own computer through Ollama, and your data stays in your own MongoDB. No paid AI service is used.

> Progress, test status and known gaps are tracked in [PROGRESS.md](PROGRESS.md).

## Safety rules the app follows

- **Nothing is submitted or sent for you.** Kithi never submits an application and never sends an email. An application only becomes "Applied" when you confirm you submitted it yourself. Recruiter messages are drafts that you approve and send yourself.
- **Nothing is invented.** Resumes and cover letters are built only from facts in your profile, and AI text is fact-checked against them before you see it. Scores show their evidence, and missing data is left out instead of guessed.
- **Outside text is never trusted.** Job posts, websites, emails and uploaded files are treated as data. Wording that tries to instruct the AI is flagged and ignored.
- **Your data is yours.** Every record belongs to one user, and other users cannot read or change it. You can export or permanently delete everything from Settings.

## What is where

| Sidebar page | What it does |
|---|---|
| **Overview** | Your real numbers: resume health, profile completeness, jobs found, matches, applications, interview and rejection counts |
| **AI Job Search** | Finds jobs on Remotive and Arbeitnow, lets you add jobs by hand, removes duplicates, scores each job and checks it for scam signals |
| **Job Matches** | Ranks saved jobs with a transparent score (skills, experience, responsibilities, education, location, preferences). You set the weights |
| **Company Research** | Reads a company's public website plus your saved jobs for it. Shows technologies, your strengths and gaps, and interview topics |
| **My Resume** | Upload PDF or DOCX resumes, edit your candidate profile, and create tailored resumes and cover letters (Word export included) |
| **Resume Intelligence** | Scores a resume with evidence for every point, and extracts skills with the local AI |
| **AI Career Coach** | Chat, skill-gap roadmap, progress tracking, GitHub portfolio analysis and Career Memory you can review, edit and delete |
| **Interview Lab** | Technical and HR questions, mock interviews, and feedback on your answers |
| **Recruiter Hub** | Contacts and drafts for messages, referrals and follow-ups, with an approval step |
| **Applications** | Kanban, table and timeline views, status history, and a pre-submission quality check |
| **Application Assistant** | Opens an application form in a visible browser and types your verified details into the fields you approve. You submit the form yourself |
| **Career Analytics** | Funnel, response rates and trends from your tracked data |
| **Search Recovery** | Finds likely reasons a search is stalling, using only your own data, with concrete next steps |
| **Salary Intelligence** | CTC breakdown, in-hand estimate, offer comparison and negotiation drafts |
| **Scam Detection** | Paste a listing or message. Shows each warning sign with its evidence and what is uncertain, never a verdict |
| **Settings** | Local AI status, password change, data export, account deletion |

## How it fits together

```
React dashboard (client/)  --->  FastAPI backend (server/)  --->  MongoDB (your data)
                                        |
                                        +--->  Ollama (local AI model)
                                        +--->  Playwright worker (visible browser, Application Assistant only)
                                        +--->  Public web: job boards, company sites you name, public GitHub profile
```

- **Frontend:** React (Create React App), JavaScript, Material UI, React Router, Axios, Recharts, Motion.
- **Backend:** Python 3.12, FastAPI, Pydantic, JWT login, bcrypt passwords.
- **AI:** Ollama with a Qwen 2.5 model, a LangGraph router for the Career Coach, and one shared AI service that runs one request at a time.
- **Data:** MongoDB Community Edition through PyMongo, with indexes and validators.
- **Documents:** PyMuPDF (PDF), python-docx (Word).
- **Network use:** only job boards, company websites you point it at, and your public GitHub profile. Private and local network addresses are always refused.

## What you need first

| Tool | Notes |
|---|---|
| Python 3.12 | For the backend |
| Node.js 18 or newer, and Yarn (or npm) | For the frontend. The project has a `yarn.lock` |
| MongoDB Community Edition | Must be running on `localhost:27017` |
| Ollama | https://ollama.com. Needed for AI features |
| Chromium for Playwright | Optional. Only for the Application Assistant |

## Setup (Windows PowerShell)

### 1. Start MongoDB and Ollama

Make sure the **MongoDB** service is running (Services app, or `Get-Service MongoDB`). Then download the AI model once:

```powershell
ollama pull qwen2.5:3b
ollama list
```

`qwen2.5:3b` is the default. Your original design used the smaller `qwen2.5:1.5b`. If your computer is short on memory, run `ollama pull qwen2.5:1.5b` and set `OLLAMA_MODEL=qwen2.5:1.5b` in `server\.env`.

### 2. Backend

```powershell
cd C:\Users\ASUS\Downloads\codewithakash\AI_Projects\Kithi\server
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Open `server\.env` and replace `JWT_SECRET_KEY=CHANGE_ME` with a long random value. Generate one with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The backend refuses to start if the key is shorter than 32 characters or still starts with `CHANGE_ME`.

Optional: create a local test login (only works when `ENVIRONMENT=development`):

```powershell
python -m scripts.seed_test_user
```

This creates `test@kithi.ai` with password `Test12345`. It is a normal account with a real password hash. There is no login bypass anywhere in the app.

Start the server (keep the venv active):

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/docs to see the API. The docs page is only available in development.

### 3. Frontend

In a second PowerShell window:

```powershell
cd C:\Users\ASUS\Downloads\codewithakash\AI_Projects\Kithi\client
Copy-Item .env.example .env
yarn install
yarn start
```

`npm install` and `npm start` work too. Run these from the `client` folder, where `package.json` is. The app opens at http://localhost:3000. Click **Create an account**, or sign in with the test account.

### 4. Optional: Application Assistant

```powershell
cd C:\Users\ASUS\Downloads\codewithakash\AI_Projects\Kithi\server
.\venv\Scripts\Activate.ps1
playwright install chromium
```

Playwright is already in `requirements.txt`. Restart the backend afterwards. The assistant opens a browser window on the computer running the server, so it only works when you run Kithi on your own machine.

## Configuration

All backend settings live in `server\.env` (see `server\.env.example`).

| Variable | Default | Meaning |
|---|---|---|
| `JWT_SECRET_KEY` | none, required | Signing key. At least 32 random characters |
| `ENVIRONMENT` | `development` | Docs page and the test-user script only work in development |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated list of allowed frontend addresses |
| `MONGODB_URI` | `mongodb://localhost:27017` | Database server |
| `MONGODB_DB` | `kithi_ai` | Database name |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | How long a login lasts |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Where Ollama listens |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Model used for all AI features |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | Wait limit for one AI request |
| `OLLAMA_NUM_CTX` | `4096` | Model context size |
| `UPLOAD_DIR` | `uploads` | Where uploaded resumes are stored |
| `MAX_UPLOAD_MB` | `5` | Largest resume file allowed |

Frontend: `client\.env` has one setting, `REACT_APP_API_URL` (default `http://localhost:8000/api`).

## A good first session

1. Create an account and sign in.
2. **My Resume**: upload a PDF or DOCX, then fill in your candidate profile. The profile is the only source Kithi uses for tailored documents.
3. **Resume Intelligence**: run the analysis on your resume.
4. **AI Job Search**: search for a role, or add a job you found yourself. Open a job to see the match evidence.
5. **My Resume > Generated documents**: tailor a resume and cover letter for that job.
6. **Applications**: track the job, attach your documents, and run the quality check.
7. After you apply, mark it **Applied** and confirm you submitted it yourself.

## Application Assistant, step by step

1. Open **Application Assistant**. Pick a tracked application or paste the address of the application form.
2. A browser window opens and Kithi lists the form's fields. Each is marked *proposed*, *yours to answer*, or *never filled*.
3. Review and edit the values. Tick the fields you want filled.
4. Tick the approval box and press **Fill**. Kithi types into the ticked fields only.
5. Check the form yourself, finish it, and press the form's own submit button.

Kithi never presses submit and never touches passwords, file uploads, agreements, or sensitive questions such as gender or date of birth. It leaves open-ended questions and salary fields for you. Multi-step forms work: move to the next step in the browser, then press **Rescan page**.

## Tests

From the `server` folder with the venv active:

```powershell
pip install -r requirements-dev.txt
python -m pytest tests -q
```

The tests use an in-memory database, so they need no MongoDB, Ollama, browser or internet. The real browser window of the Application Assistant must be tried by hand. See [PROGRESS.md](PROGRESS.md) for what the tests cover and which files have not been run yet.

## Project layout

```
Kithi/
  client/                React dashboard
    src/pages/             one file per sidebar page
    src/components/        shared dialogs, cards, charts
    src/services/          Axios client and every API call (endpoints.js)
    src/config/            sidebar navigation
  server/
    app/main.py            FastAPI app and router registration
    app/routes/            HTTP endpoints, one file per feature
    app/agents/            the AI agents and their rules
    app/graph/             LangGraph router for the Career Coach
    app/automation/        Application Assistant (form_assistant.py + browser_worker.py)
    app/services/          AI service, matching, parsing, safe web fetching, audit log
    app/core/              settings, security, prompt-injection guard, constants
    app/database/          MongoDB connection, indexes, validators
    app/schemas/           request validation
    scripts/               seed_test_user.py
    tests/                 automated tests
  PROGRESS.md            checklist and status
```

## Security summary

- Passwords are hashed with bcrypt. Login tokens are signed JWTs.
- Five failed logins for the same email lock it out for 15 minutes. Unknown emails and wrong passwords get the same answer.
- Every endpoint except the health check, register and login needs a valid login. Every record is tied to its owner.
- Uploads are limited to PDF and DOCX, checked by their content and not just the file name, and capped by size.
- Web fetching refuses private, local and non-web addresses, including ones reached through redirects.
- An audit log records sensitive actions (sign-ins, status changes, deletions and similar) with the time and your computer's address. It does not store document contents, and it never stores the values the Application Assistant types.

Limits to know about: the login lockout is kept in memory (it resets when the server restarts and is per server process). Web fetching does not defend against DNS rebinding, which is acceptable for a single-user local app but not for a public server. Logging out clears the token in your browser but does not cancel it on the server, so a token stays valid until it expires. `/api/health` is public and shows the app version and database name.

## Troubleshooting

| Problem | What to do |
|---|---|
| "Cannot reach the Kithi server" | Start the backend, and check that `REACT_APP_API_URL` matches its address |
| Backend will not start: JWT secret error | Put a random 32+ character `JWT_SECRET_KEY` in `server\.env` |
| MongoDB not reachable | Start the MongoDB service, then restart the backend so it creates its indexes |
| Overview shows Ollama "Offline" or "No model" | Start Ollama and run `ollama pull qwen2.5:3b` |
| AI step times out | The model may still be loading or busy. Try again, or use a smaller model |
| `Activate.ps1` is blocked | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again |
| Application Assistant says Playwright is not installed | Run `playwright install chromium` in the backend venv, then restart the backend |
| Application Assistant refuses an address | Only public http(s) sites are allowed. Local and private addresses are always blocked |
| GitHub analysis says rate limit reached | GitHub allows 60 anonymous requests per hour. Try again later |
| Port 8000 already in use | Stop the other program, or start on another port and update `REACT_APP_API_URL` |
