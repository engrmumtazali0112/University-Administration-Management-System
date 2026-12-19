# Deploying UniAdmin on Railway

The app runs on Railway with Gunicorn, PostgreSQL and WhiteNoise. Locally it still uses
SQLite with no extra setup.

| File | What it does |
| --- | --- |
| `railway.json` | Build runs `collectstatic`; `migrate` runs before each deploy and again at start (`sh -c "python manage.py migrate --noinput && exec gunicorn ..."`), so the production database is always migrated; health check on `/healthz/`, which returns 503 (and fails the deploy) when the database is unreachable or has unapplied migrations. |
| `Procfile` | Same start and migrate commands, for builders that read a Procfile. |
| `.python-version` | Python 3.12 (Django 4.2 LTS supports up to 3.12). |
| `requirements.txt` | Pinned versions, including `gunicorn`, `whitenoise`, `dj-database-url`, `psycopg[binary]`. |

## 1. Services

1. In the Railway project, add **PostgreSQL** (New → Database → PostgreSQL).
2. The app service deploys from GitHub (`main`). Every push to `main` redeploys.
3. Optional, for uploaded photos: app service → **Volumes** → mount a volume at `/data`, then
   set `MEDIA_ROOT=/data/media` (below). Without a volume, uploads are lost on every redeploy.

## 2. Variables (app service → Variables → Raw Editor)

Paste this and fill in the blanks. Never commit these values.

```env
SECRET_KEY=<generate: python -c "import secrets; print(secrets.token_urlsafe(50))">
DEBUG=False
ALLOWED_HOSTS=university-administration-management-system-production.up.railway.app,127.0.0.1,healthcheck.railway.app,.railway.app
CSRF_TRUSTED_ORIGINS=https://university-administration-management-system-production.up.railway.app,https://*.railway.app
DATABASE_URL=${{Postgres.DATABASE_URL}}

# Uploaded files (only with a Volume mounted at /data)
MEDIA_ROOT=/data/media

# Email (Gmail: use an App Password). Leave blank to log emails instead of sending.
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
DEFAULT_FROM_EMAIL=UniAdmin <your-address@gmail.com>
PLATFORM_OWNER_EMAIL=

# Stripe (only if online payments are used)
STRIPE_PUBLIC_KEY=
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
```

Notes:

- `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are merged with safe defaults in `settings.py`
  (`.railway.app`, `.up.railway.app`, `healthcheck.railway.app`, the app's Railway domain and
  Railway's own `RAILWAY_PUBLIC_DOMAIN`/`RAILWAY_PRIVATE_DOMAIN`), so the site still answers if
  these two are missing. Add a custom domain to both when you attach one.
- The older names `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `EMAIL_FROM`
  also work.
- Without `SECRET_KEY` the build and app still start with an insecure fallback key and log a warning; set a real key before real use.
- `${{Postgres.DATABASE_URL}}` uses Railway's private network, which has no TLS; the settings
  detect `*.railway.internal` and turn `sslmode=require` off. Public Postgres URLs keep TLS on.
  Override with `DATABASE_SSL_REQUIRE=True/False` if needed.
- Optional: `SECURE_SSL_REDIRECT=True` (Railway already serves HTTPS, so it is off by default
  to avoid redirect loops) and `SECURE_HSTS_SECONDS=31536000` once HTTPS works.
- `WHITENOISE_MANIFEST=False` switches to non-hashed static files if a page ever fails on a
  missing static file.

## 3. Deploy and first-time setup

1. Push to `main` (or click **Deploy**). The build collects static files; the pre-deploy step
   runs `python manage.py migrate --noinput`.
2. Create the Platform Owner account once, from your PC with the Railway CLI:

   ```powershell
   npm i -g @railway/cli
   railway login
   railway link
   railway ssh
   python manage.py createsuperuser
   ```

   (`railway run python manage.py createsuperuser` runs locally with Railway's variables and
   needs the public database URL, so `railway ssh` into the service is simpler.)
3. Optional demo data: `python manage.py seed_demo_data` in the same shell.

## 4. Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `Bad Request (400)` | The host isn't allowed. Check the domain in Settings → Networking matches `ALLOWED_HOSTS`, or redeploy so the defaults apply. |
| `403 CSRF verification failed` on login | Add `https://<your-domain>` (no trailing slash) to `CSRF_TRUSTED_ORIGINS`. |
| Log says `SECRET_KEY is not set: using an insecure fallback` | The app runs, but add a real `SECRET_KEY` in Variables and redeploy. |
| `DATABASE_URL is not a valid connection URL` (pre-deploy/migrate) | The variable holds an unresolved reference such as `${{f0e6...DATABASE_URL}}` or has no `postgresql://`. Delete it, then add it again with **New Variable → Add Reference → Postgres → DATABASE_URL** so it reads `${{Postgres.DATABASE_URL}}`. The build itself no longer fails on this; only migrate/start do, on purpose, so data never goes to a throwaway SQLite file. |
| Login page loads but signing in gives `Server Error (500)` or "database isn't ready" | Postgres has no tables. Open `/healthz/`: it lists unapplied migrations. Redeploy (start runs `migrate`) or run `python manage.py migrate` in `railway ssh`. Don't run it in the Railway Agent sandbox: it has no `DATABASE_URL` and migrates a throwaway SQLite file. |
| Deploy fails in pre-deploy | Check `DATABASE_URL=${{Postgres.DATABASE_URL}}` and that the Postgres service is running. |
| Photos disappear after a deploy | Add a Volume at `/data` and set `MEDIA_ROOT=/data/media`. |
| Start command ignored | A custom start command in the service Settings overrides `railway.json`; clear it. |

## Local development (unchanged)

No `DATABASE_URL` means SQLite (`db.sqlite3`). Put `DEBUG=True` in `.env` for the debug pages.
Run the tests against PostgreSQL by setting `DATABASE_URL` to a local server before
`python manage.py test hostel`.
