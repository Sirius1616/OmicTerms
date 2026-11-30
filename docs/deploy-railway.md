# Deploying OmicTerms to Railway

OmicTerms deploys as **three Railway services** from this one repository:

| Service | Root directory | What runs |
| --- | --- | --- |
| `omicterms-db` | — (Railway Postgres plugin) | managed PostgreSQL |
| `backend` | `backend/` | FastAPI + migrations + seeding (`backend/Dockerfile`) |
| `frontend` | `frontend/` | nginx serving the built React app, proxying `/api/` (`frontend/Dockerfile`) |

The `railway.json` files in `backend/` and `frontend/` carry the
per-service build/deploy settings; Railway reads the one in the service's
root directory.

## 1. Project + database

1. Railway dashboard → **New Project** → *Deploy from GitHub repo* → pick
   `Sirius1616/OmicTerms`. Railway creates an empty project; add services
   as below (it may try to deploy the root — skip/remove that first
   service).
2. **+ New** → **Database** → **Add PostgreSQL**. Railway starts Postgres
   and injects `DATABASE_URL` into any service you reference it from.

## 2. Backend service

1. **+ New** → **GitHub Repo** → same repo, then in the service's
   *Settings*: **Root Directory = `backend`**. Railway picks up
   `backend/railway.json` (Dockerfile builder).
2. Set `PORT = 8000` in the service variables (pins the private-network
   port so the frontend can target it deterministically).
3. Reference the database: *Variables* → **New Variable** → add
   `DATABASE_URL = ${{Postgres.DATABASE_URL}}` (Railway resolves the
   reference; the backend decomposes it — see `app/core/config.py`
   `_expand_database_url`).
4. Required secrets:
   - `SECRET_KEY` — long random string (`openssl rand -hex 32`)
   - `FIRST_SUPERUSER` — admin email
   - `FIRST_SUPERUSER_PASSWORD` — admin password (seeded on first boot)
5. Optional but needed for password-reset emails:
   `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_TLS`,
   `EMAIL_FROM_EMAIL`, `EMAIL_FROM_NAME`.
   Without SMTP the app runs, but password recovery cannot deliver mail.
6. **Uploads volume**: Railway disks are ephemeral — uploaded documents
   would be lost on redeploy. In the service's *Settings → Volumes*, mount
   a volume at `/app/uploads`.
7. Networking: *Settings → Networking → Generate Domain* (public). Note
   the domain for the CORS step.
8. Deploy. The container runs `scripts/prestart.sh`: waits for the DB,
   applies all migrations, seeds the superuser, then serves on `$PORT`.

## 3. Frontend service

1. **+ New** → **GitHub Repo** → same repo, **Root Directory =
   `frontend`**. Railway uses `frontend/railway.json`.
2. Set `BACKEND_UPSTREAM = backend.railway.internal:8000` (Railway's
   private DNS name for the backend service + the port pinned above).
3. Networking → **Generate Domain** (public `*.up.railway.app` URL).
4. `start-nginx.sh` renders `nginx-railway.conf.template` with the listen
   port (Railway's `PORT`) and the upstream, then serves the built app;
   `/api/*` proxies to the backend over Railway's private network.

## 4. Wire CORS

On the **backend** service, set:

- `FRONTEND_HOST = https://<your-frontend-domain>.up.railway.app`
- `BACKEND_CORS_ORIGIN = https://<your-frontend-domain>.up.railway.app`

(`all_cors_origin` = `BACKEND_CORS_ORIGIN` + `FRONTEND_HOST`; both listed
explicitly so it never depends on one mechanism.)

## 5. Verify

1. Open the frontend domain → login page renders.
2. Log in with `FIRST_SUPERUSER` / `FIRST_SUPERUSER_PASSWORD`.
3. `https://<backend-domain>/api/v1/utils/health-check/` → `true`.
4. Upload a document (any small `.tsv`) → checksum + extraction status
   appear; the upload lands in the mounted volume.

## Notes & caveats

- **Migrations** run automatically on every backend deploy
  (`alembic upgrade head` in prestart) — a deploy that adds a migration
  applies it before the new code serves traffic.
- **Ephemeral without a volume**: no volume on the backend = uploaded
  documents vanish on every redeploy. Mount `/app/uploads`.
- **Single-URL config**: `DATABASE_URL` (when set) takes precedence over
  discrete `DATABASE_*` variables; private-network URLs from Railway
  usually have no `sslmode` requirement. If you use the *public* URL and
  it needs TLS, append `?sslmode=require` to the reference.
- **Cost**: three services + Postgres + volume. A cheaper single-service
  variant (backend serving the built frontend) is possible later but
  changes the architecture — not part of this setup.
- **Email**: without SMTP variables, password reset mails are not
  delivered (the API logs the failure; nothing else breaks).
