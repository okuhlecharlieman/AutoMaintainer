# AutoMaintainer

AutoMaintainer turns a GitHub issue into a reviewed code change and a pull request. A Next.js dashboard starts the run, a FastAPI backend orchestrates specialised agents, and a human approves the result before anything is published.

**Live frontend for this repository:** [https://automaintainer-frontend.vercel.app](https://automaintainer-frontend.vercel.app)  
**Live backend:** [https://automaintainer-backend.onrender.com](https://automaintainer-backend.onrender.com) (`/health` is public)

The GitHub homepage currently points at `https://auto-maintainer.vercel.app`. That deployment is a different application and is not this codebase. The old Render static frontend URL returns 404 and is omitted here.

## What it does

1. Sign in with the admin account, GitHub OAuth, or the recruiter demo.
2. Pick a repository you can write to and choose an issue.
3. Agents analyse the issue, plan the change, write code, check tests, scan security, review, and draft PR notes.
4. You approve or reject. Approval opens a GitHub pull request. Demo runs stop before any GitHub write.

## Architecture

```
Browser (Next.js)
    |  JWT
    v
FastAPI backend
    |-- Auth: admin login, GitHub OAuth, demo session
    |-- Access control: pipeline owner + repo write check
    |-- Orchestrator: analyst -> architect -> developer -> QA -> security -> reviewer -> docs
    |-- LLM registry with fallback when a provider/model is unavailable
    |-- Optional Docker worker for repository checks
    v
GitHub API (read issue/repo, open PR)     SQLite (pipelines, users, memory)
```

## Stack

- Frontend: Next.js 15, React 19, TypeScript, Tailwind CSS
- Backend: FastAPI, SQLAlchemy, SQLite
- Models: any OpenAI-compatible provider configured in `LLM_MODELS`
- GitHub: OAuth for user repos, optional server token for admin runs

## Demo for recruiters

1. Open the live frontend or run the app locally.
2. On the login page, choose **Try the recruiter demo**.
3. Click **Run Demo Pipeline**.
4. Watch the sample login-validation issue move through each agent.
5. Approve the demo result. No GitHub pull request is created.

Demo mode needs no GitHub account and no AI API key.

## Screenshots

Local demo screenshots are stored in `docs/screenshots/` after a demo run:

- `docs/screenshots/login.png` — sign-in and recruiter demo entry
- `docs/screenshots/demo-pipeline.png` — sample pipeline awaiting approval

## Local setup

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill in ADMIN_PASSWORD and, for live runs, LLM_MODELS plus a GitHub token or OAuth app.
uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

### Tests

```bash
cd backend && python -m pytest -q
cd frontend && npx tsc --noEmit && npm run lint && npm run build
```

## Environment variables

See [`.env.example`](.env.example) for the full list. Required values after merge:

| Variable | Where | Purpose |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Vercel | Backend URL including `/api` |
| `CORS_ORIGINS` | Render | Must include the frontend origin |
| `FRONTEND_URL` | Render | OAuth redirect back to the frontend |
| `ADMIN_PASSWORD` | Render | Admin login |
| `JWT_SECRET` | Render | Token signing |
| `LLM_MODELS` / provider keys | Render | Live agent runs |
| `GITHUB_OAUTH_CLIENT_ID` / `SECRET` / `REDIRECT_URI` | Render | GitHub sign-in |
| `GITHUB_TOKEN` | Render | Optional admin fallback token |
| `DEMO_ACCESS_ENABLED` | Render | Recruiter demo login (`true` by default) |
| `SANDBOX_*` | Render | Optional Docker verification worker |

Never put API keys in the frontend except `NEXT_PUBLIC_API_URL`.

## Live GitHub flow

1. Create a GitHub OAuth App with callback `https://automaintainer-backend.onrender.com/api/auth/github/callback`.
2. Sign in with GitHub.
3. Start a custom issue on a repository that account can push to.
4. Wait for **Awaiting Approval**, review the diff, then approve to open a PR.

If a configured model returns 404/5xx or times out, the backend tries the other configured models and surfaces a clear error if none work.

## Known limitations

- Demo mode is labelled sample data. It does not call GitHub or an LLM.
- Render's free web service does not include Docker, so repository checks are reported as **Not run** unless a separate worker image is configured. Failed executed checks still block approval.
- GitHub OAuth tokens are stored in the backend database. Pipeline rows no longer keep a copy of those tokens.
- The app opens pull requests; it does not merge them.
- Free-tier model providers can rate-limit or retire model IDs. The backend caches the live OpenRouter catalog and falls back to currently listed `:free` models when a configured ID disappears.
- This repository's current Vercel project is `automaintainer-frontend`. After merge, confirm that project is the one recruiters open.

## License

MIT. See the license text previously published with this repository.
