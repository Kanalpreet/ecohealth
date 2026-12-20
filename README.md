# EcoHealth

An agentic AI Climate Health Intelligence Platform (final-year B.Tech project). EcoHealth turns
environmental conditions (air pollution, heat, cold, UV, altitude) into personalised
climate-health awareness for a user and their family.

- `backend/`: FastAPI, SQLAlchemy, Alembic and Supabase PostgreSQL. The risk engine is
  deterministic Python.
- `frontend/`: Vite and React (plain JavaScript) with Tailwind.
- `docs/`: design and API documents. Start with [design.md](design.md) 

## Run the backend


In short, from `backend/`:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn main:app --reload   # http://127.0.0.1:8000
```

## Run the frontend

Requirements: Node.js 20.19+ (or 22.12+) and the backend running on http://localhost:8000.

```powershell
cd frontend
npm install
npm run dev          # http://localhost:5173 (calls the backend through the /api proxy)
npm run lint
npm run build        # production build in frontend/dist
npm run test:e2e     # end-to-end + accessibility test (first time: npx playwright install chromium)
```

No frontend environment file is needed. To use another backend while developing, copy
`frontend/.env.example` to `frontend/.env.local` and change `DEV_API_TARGET`.

- 

## Hourly alerts (after deployment)

The workflow [.github/workflows/hourly-alerts.yml](.github/workflows/hourly-alerts.yml) calls
`POST /internal/run-alerts` on the deployed backend at minute 7 of every hour (and on
**Actions -> Hourly alerts -> Run workflow**). After deploying the backend:

1. Generate the secret and VAPID keys into `backend/.env` (skip if already done):
   `backend\.venv\Scripts\python.exe scripts\generate_vapid_keys.py`, then copy
   `ALERTS_CRON_SECRET`, `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `VAPID_SUBJECT` into the
   backend's environment on the host (e.g. Render -> Environment).
2. In GitHub: **Settings -> Secrets and variables -> Actions -> New repository secret**, add
   - `BACKEND_URL`: the backend's public URL, e.g. `https://your-backend.onrender.com` (no trailing slash)
   - `ALERTS_CRON_SECRET`: exactly the same value as on the backend.
3. Run the workflow once by hand and check that it prints the counts.

Locally: `backend\.venv\Scripts\python.exe scripts\run_alerts_once.py --email you@example.com`
(dry run; add `--save` to store and push). Details: [docs/api-contract-phase4.md](docs/api-contract-phase4.md).
