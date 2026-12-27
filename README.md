# AutoMaintainer

AutoMaintainer turns a GitHub issue into a reviewed code change and a draft pull request. A Next.js dashboard starts the run, a FastAPI backend orchestrates specialised agents, and a human approves the result before anything is published.

**Live frontend for this repository:** [https://automaintainer-frontend.vercel.app](https://automaintainer-frontend.vercel.app)  
**Live backend:** [https://automaintainer-backend.onrender.com](https://automaintainer-backend.onrender.com) (`/health` and `/api/health` are public)

The GitHub homepage currently points at `https://auto-maintainer.vercel.app`. That deployment is a different application and is not this codebase. The old Render static frontend URL returns 404 and is omitted here.

## Features

- Recruiter demo with a public landing page and one-click sample pipeline
- Eight visible stages: Analyze, Plan, Develop, Test, Security, Review, Document, Approve
- Live OpenRouter catalog fallback when a configured free model is retired
- Pipeline ownership, repo write checks, and admin-only settings
- Status banner for Render cold starts, unreachable backends, and missing config
- Actionable stage errors that name the model used and suggest a fix
- Optional sandbox demo that opens draft pull requests only

## What it does

1. Open `/welcome` and click **Try the demo**, or sign in with admin or GitHub.
2. Pick a repository you can write to and choose an issue.
3. Agents analyse the issue, plan the change, write code, check tests, scan security, review, and draft PR notes.
4. You approve or reject. Approval opens a GitHub pull request. The canned demo shows a sample draft-PR link and does not write to GitHub.

## Architecture

```mermaid
flowchart TD
  Browser[Next.js dashboard] -->|JWT| API[FastAPI backend]
  API --> Auth[Admin login / GitHub OAuth / demo session]
  API --> Access[Owner checks and repo write access]
  API --> Agents[Analyze → Plan → Develop → Test → Security → Review → Document]
  Agents --> Models[OpenRouter catalog cache and live free-model fallback]
  Agents --> Worker[Optional Docker check worker]
  API --> GitHub[GitHub API: read issue, open draft or regular PR]
  API --> DB[(SQLite: pipelines, users, memory)]
```

## Stack

- Frontend: Next.js 15, React 19, TypeScript, Tailwind CSS
- Backend: FastAPI, SQLAlchemy, SQLite
- Models: OpenRouter free models, with live catalog fallback
- GitHub: OAuth for user repos, optional server token for admin runs

## Demo for recruiters

1. Open the live frontend or run the app locally.
2. On `/welcome`, click **Try the demo**.
3. Watch the sample login-validation issue move through all eight stages.
4. Review the diff, test results, and review notes.
5. Approve the demo result. The page shows a sample draft-PR link. No GitHub write happens.

Demo mode needs no GitHub account and no AI API key.

Optional real sandbox demo: set `DEMO_SANDBOX_ENABLED=true`, `DEMO_SANDBOX_REPO=https://github.com/owner/repo`, and a `GITHUB_TOKEN` that can write to that repo. Approval then opens a draft pull request only.

## Screenshots

- `docs/screenshots/welcome.png` — landing page and Try the demo
- `docs/screenshots/login.png` — sign-in
- `docs/screenshots/demo-pipeline.png` — sample pipeline
- `docs/screenshots/demo-approved.png` — approved demo with sample draft-PR link

## Demo video

Placeholder for a 60-second demo video or GIF:

`docs/demo-walkthrough.mp4` (not recorded in this change)

## Local setup

### Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open [http://localhost:3000/welcome](http://localhost:3000/welcome).

### Tests

```bash
cd backend && python -m pytest -q
cd frontend && npx tsc --noEmit && npm run lint && npm run build
```

## Environment variables

See [`.env.example`](.env.example). After merge, set:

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
| `DEMO_SANDBOX_ENABLED` | Render | Optional real demo against a sandbox repo |
| `DEMO_SANDBOX_REPO` | Render | Sandbox repo URL for that optional demo |
| `SANDBOX_*` | Render | Optional Docker verification worker |

`/api/health` reports whether LLM, GitHub OAuth, JWT, and CORS config are present or missing. It never returns the values.

## Known limitations

- The canned demo is labelled sample data. It does not call GitHub or an LLM.
- Render's free web service can sleep. The frontend waits and retries during that cold start.
- Render has no Docker worker, so repository checks stay **Not run** unless a worker image is added.
- GitHub OAuth tokens remain in the backend database.
- The app opens pull requests; it does not merge them.

## License

MIT.
