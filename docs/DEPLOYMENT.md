# Deployment Guide

How to run the University Administration Management System on a developer machine, what "build" means for this project, and
how to put it on a production server safely.

> **Read first.** The code as it is today is configured for development only (`DEBUG=True`, empty
> `ALLOWED_HOSTS`, secrets with committed fallbacks, several admin views without role checks). Do **not** expose
> it on the internet until you have worked through [section 3](#3-production-hardening-checklist). Some items there
> need small code changes in `settings.py` and `views.py`; this guide describes them but does not apply them.

## Contents

1. [Deployment topology](#1-deployment-topology)
2. [Local setup](#2-local-setup)
3. [Production hardening checklist](#3-production-hardening-checklist)
4. [Build and release](#4-build-and-release)
5. [Fingerprint service (optional)](#5-fingerprint-service-optional)
6. [Production deployment](#6-production-deployment)
7. [Upgrading dependencies](#7-upgrading-dependencies)
8. [Backups and data protection](#8-backups-and-data-protection)
9. [Troubleshooting](#9-troubleshooting)

---

## 1. Deployment topology

```mermaid
flowchart LR
    U["Browser"] -->|HTTPS| N["Reverse proxy<br/>Nginx / IIS"]
    N -->|/static, /media| FS[("staticfiles/ and media/")]
    N -->|proxy_pass| G["Gunicorn (Linux) or Waitress (Windows)<br/>hostel_management_system.wsgi"]
    G --> DB[("SQLite, or PostgreSQL recommended")]
    G -->|HTTPS API| ST["Stripe"]
    ST -->|webhook| N
    K["Mess kiosk PC"] -->|127.0.0.1:5000| F["Flask fingerprint service"]
    F --> R["DigitalPersona reader"]
```

| Component | Required | Notes |
|:--|:--|:--|
| Django app (WSGI) | Yes | `hostel_management_system.wsgi:application` |
| Database | Yes | SQLite by default. Use PostgreSQL for more than one concurrent writer. |
| Static files | Yes | Collected into `staticfiles/` (`STATIC_ROOT`). |
| Media storage | Yes | `media/` (`MEDIA_ROOT`): profile photos, payment proofs and screenshots, receipts. |
| Stripe account | For online payments | Test keys for development, live keys plus a webhook endpoint in production. |
| Flask fingerprint service | Optional | Runs **on the machine the reader is plugged into**, because the browser calls `127.0.0.1:5000`. |
| SMTP server | Optional | Only for bulk fee reminders. |

---

## 2. Local setup

The short version is in [README.md §7](README.md#7-installation). This is the complete sequence on Windows,
starting from a fresh clone.

```powershell
cd D:\Internship\SmartHostelManagmentSystem_FYP

# 1. Virtual environment (Python 3.10 or 3.11 for Django 4.1)
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip

# 2. Dependencies (requirments.txt is incomplete; install the missing ones too)
pip install -r requirments.txt
pip install python-dotenv django-crispy-forms crispy-bootstrap4 django-select2 requests
# optional, for the fingerprint service
pip install flask flask-cors

# 3. Environment (fix .gitignore first, see section 3)
copy NUL .env
notepad .env        # add DJANGO_SECRET_KEY, STRIPE_* (see README §6)

# 4. Database
python manage.py migrate
python manage.py check

# 5. Seed room types and the first admin (README §8), then:
python manage.py runserver
```

macOS and Linux follow the same steps: use `python3 -m venv .venv`, `source .venv/bin/activate` and `touch .env`.

**Stripe in development.** Use test keys (`pk_test_…`, `sk_test_…`) and forward webhooks with the Stripe CLI:

```bash
stripe login
stripe listen --forward-to 127.0.0.1:8000/hostel/stripe-webhook/
# copy the printed whsec_… into STRIPE_WEBHOOK_SECRET in .env and restart runserver
```

Pay with the test card `4242 4242 4242 4242`, any future expiry date and any CVC.

**Starting from an empty database.** The repository contains a populated `db.sqlite3`. Rename it
(`db.sqlite3.bak`) before `migrate` if you want a clean start.

---

## 3. Production hardening checklist

Work through this list before any deployment that real students or staff will use. IDs refer to
[ARCHITECTURE.md §9](ARCHITECTURE.md#9-known-issues--technical-debt).

### 3.1 Secrets and repository hygiene

- [ ] **Rotate the Stripe keys** that are written as fallbacks in `settings.py` (S1). Delete the fallback values so
      that a missing variable fails loudly:
      ```python
      SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
      STRIPE_PUBLISHABLE_KEY = os.environ["STRIPE_PUBLISHABLE_KEY"]
      STRIPE_SECRET_KEY = os.environ["STRIPE_SECRET_KEY"]
      STRIPE_WEBHOOK_SECRET = os.environ["STRIPE_WEBHOOK_SECRET"]
      ```
- [ ] **Rewrite `.gitignore`** (S2). The current last line merges `.env` with other text, so `.env` is not ignored.
      A minimal working version:
      ```gitignore
      .env
      .venv/
      __pycache__/
      *.pyc
      db.sqlite3
      media/
      staticfiles/
      node_modules/
      *.log
      ~$*
      ```
- [ ] **Remove personal data from version control** (S3): `db.sqlite3` and `media/` contain student records,
      photos and payment proofs. Use `git rm --cached` and, if they were pushed to a public remote, purge history
      (e.g. `git filter-repo`) and treat the data as exposed.

### 3.2 Django settings

Make these values come from the environment:

```python
DEBUG = os.getenv("DJANGO_DEBUG", "False") == "True"
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
CSRF_TRUSTED_ORIGINS = os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")

LOGIN_URL = "login"                      # fixes the /accounts/login/ 404

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = 31536000           # start lower (e.g. 3600) and raise once HTTPS is stable
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_CONTENT_TYPE_NOSNIFF = True

TIME_ZONE = "Asia/Karachi"               # currently UTC; set to the campus time zone
```

Then run Django's own audit and fix every warning:

```bash
python manage.py check --deploy
```

### 3.3 Access control

- [ ] Add a staff check to every admin view (S4). Today `delete_hostel`, `add_hostel`, `edit_hostel`, `list_hostels`,
      `view_hostel_rooms`, `list_rooms`, `delete_room`, `delete_student`, `update_visitor_request` and
      `search_students` have **no** check, and most student/room/fee admin views only require login. The full matrix
      is in [ARCHITECTURE.md §5](ARCHITECTURE.md#5-access-control-matrix).
- [ ] Make destructive views `POST`-only (`@require_POST`), starting with `delete_hostel`, which deletes on `GET`.
- [ ] Remove the **Admin** option from public registration and stop writing passwords into `Admin.Password` (S5).
- [ ] Restrict `list_complaints`, `view_complaint`, `fee_management` and `student_mess_payment_details` to staff,
      or to the student who owns the record (S9).

### 3.4 Known crash before go-live

- [ ] Fix `std_profile` (`today.replace(month=today.month + 1)` raises `ValueError` in December, C13). The pattern
      used in `student_dashboard` and `payment_request_form` already handles December correctly.

### 3.5 Payments

- [ ] Switch to **live** Stripe keys only on the production server.
- [ ] Create a webhook endpoint in the Stripe Dashboard for `https://<your-domain>/hostel/stripe-webhook/` with the
      event `checkout.session.completed` and put its signing secret in `STRIPE_WEBHOOK_SECRET` (S8).
- [ ] Decide on the currency. The code charges in `inr` while the UI shows rupees (`Rs`/`PKR`). Use `pkr` if the
      hostel bills in Pakistani rupees and your Stripe account supports it (C15).

### 3.6 Biometric data

- [ ] Treat `Fingerprint.fingerprint_template` as sensitive personal data: restrict database access, encrypt backups,
      and document consent and retention (S7).
- [ ] Keep the Flask service bound to `127.0.0.1` on the kiosk, never on a public interface.

---

## 4. Build and release

There is **no compile or bundling step**:

- Templates load Tailwind, Font Awesome and Bootstrap from CDNs. `package.json` only lists Tailwind/PostCSS dev
  dependencies that are not used by any script, so `npm install` is not needed.
- The "build" for a release is: install pinned Python dependencies, run migrations, collect static files.

```bash
pip install -r requirements.txt          # a pinned file you create with `pip freeze` (see section 7)
python manage.py migrate --noinput
python manage.py collectstatic --noinput # copies hostel/static and static/ into staticfiles/
python manage.py check --deploy
```

Before tagging a release, also run:

```bash
python manage.py makemigrations --check --dry-run   # must report "No changes detected"
python manage.py test hostel
```

`hostel/tests.py` currently contains no tests, so the second command only proves that the test runner starts.

---

## 5. Fingerprint service (optional)

The mess application form and the enrolment page call a small Flask service from the **browser**, so the service
has to run on the same computer as the browser and the reader (for example the mess kiosk PC).

```powershell
.venv\Scripts\Activate.ps1
pip install flask flask-cors
python hostel\fingerprint_service.py      # listens on http://127.0.0.1:5000
```

| Check | Expected |
|:--|:--|
| `http://127.0.0.1:5000/test` | JSON with `"status": "Flask service is running"` |
| `http://127.0.0.1:5000/status` | `"sdk_available": true` when the DigitalPersona SDK is installed |
| `http://127.0.0.1:5000/mock/capture` | A fake template. Use it to demonstrate enrolment without a reader. |

**With a real reader.** Install the DigitalPersona U.are.U SDK/runtime for Windows so that the service can load
`dpfpdd` and `dpfj` (the service tries `from dpfpverify import *`). Without the SDK, the service still starts and
reports `sdk_available: false`.

**Limitations to know before a demo.**

- The staff page `fingerprint/attendance/` captures on the **server**, through `import digitalpersona`, and calls
  `digitalpersona.verify()`. The bundled `hostel/digitalpersona.py` is only a mock without `verify()`, so the page
  shows *"Fingerprint system is not available"*. Student self-attendance (`mess/attendance/`) works without a reader.
- The Django proxy views (`check_flask_service_status`, `capture_fingerprint_api`, `verify_fingerprint_api`) exist in
  `views.py` but are not routed. See [API_REFERENCE.md §5.5](API_REFERENCE.md#55-fingerprint-proxy-views-defined-not-routed).

To keep the service running on a Windows kiosk, register it as a scheduled task that runs at logon, or wrap it with
a service manager such as NSSM.

---

## 6. Production deployment

### 6.1 Option A: Linux VM with Gunicorn and Nginx (recommended)

A standard pattern for Ubuntu 22.04/24.04 (not yet run against this project). Replace `hms.example.edu` with your domain.

```bash
# System packages
sudo apt update && sudo apt install -y python3-venv python3-pip nginx git

# App user and code
sudo adduser --system --group --home /srv/hms hms
sudo -u hms git clone <your-repo-url> /srv/hms/app
cd /srv/hms/app
sudo -u hms python3 -m venv /srv/hms/venv
sudo -u hms /srv/hms/venv/bin/pip install -r requirements.txt gunicorn
```

Environment file `/srv/hms/.env` (owned by `hms`, mode `600`):

```dotenv
DJANGO_SECRET_KEY=<long random value>
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=hms.example.edu
DJANGO_CSRF_TRUSTED_ORIGINS=https://hms.example.edu
STRIPE_PUBLISHABLE_KEY=pk_live_...
STRIPE_SECRET_KEY=sk_live_...
STRIPE_WEBHOOK_SECRET=whsec_...
```

> The variable names `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` and the un-prefixed
> `STRIPE_*` names only work after you apply the `settings.py` changes in [section 3](#3-production-hardening-checklist).
> Today's code reads only `DJANGO_SECRET_KEY`, `STRIPE_TEST_PUBLISHABLE_KEY`, `STRIPE_TEST_SECRET_KEY` and
> `STRIPE_WEBHOOK_SECRET`.

Release steps:

```bash
cd /srv/hms/app
sudo -u hms /srv/hms/venv/bin/python manage.py migrate --noinput
sudo -u hms /srv/hms/venv/bin/python manage.py collectstatic --noinput
sudo -u hms /srv/hms/venv/bin/python manage.py check --deploy
```

Systemd unit `/etc/systemd/system/hms.service`:

```ini
[Unit]
Description=University Administration Management System (Gunicorn)
After=network.target

[Service]
User=hms
Group=hms
WorkingDirectory=/srv/hms/app
EnvironmentFile=/srv/hms/.env
ExecStart=/srv/hms/venv/bin/gunicorn hostel_management_system.wsgi:application \
          --bind 127.0.0.1:8000 --workers 3 --timeout 60
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now hms
```

Nginx site `/etc/nginx/sites-available/hms`:

```nginx
server {
    listen 80;
    server_name hms.example.edu;

    client_max_body_size 10M;               # photo and payment-proof uploads

    location /static/ { alias /srv/hms/app/staticfiles/; }
    location /media/  { alias /srv/hms/app/media/; }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/hms /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d hms.example.edu      # HTTPS
```

> ⚠ `/media/` contains private documents (payment proofs, ID images). Serving it publicly means anyone with a URL
> can download them. For a real deployment, serve media through an authenticated Django view or Nginx
> `X-Accel-Redirect` instead of a public `alias`.

### 6.2 Option B: Windows server (campus lab machine)

1. Install Python 3.11, clone the project, create the venv and install requirements plus `waitress`.
2. Create `.env` as in 6.1.
3. Run `python manage.py migrate` and `python manage.py collectstatic`.
4. Start the app: `waitress-serve --listen=127.0.0.1:8000 hostel_management_system.wsgi:application`
   (register it as a Windows service with NSSM).
5. Put IIS (with URL Rewrite + ARR) or Nginx for Windows in front to terminate HTTPS and serve `staticfiles\` and `media\`.

### 6.3 Database choice

SQLite is fine for a demo or a single hostel office. For several staff working at once, move to PostgreSQL:

```bash
pip install "psycopg[binary]"
```

```python
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }
}
```

Move existing data with `python manage.py dumpdata --natural-foreign --exclude contenttypes --exclude auth.permission > data.json`
on SQLite and `python manage.py loaddata data.json` on PostgreSQL after `migrate`. Fingerprint templates are binary
fields; verify a few after loading.

### 6.4 E-mail (bulk fee reminders)

```python
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.getenv("EMAIL_HOST")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = True
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL")
```

The bulk-reminder view also needs the fixes listed under C4 in ARCHITECTURE.md before it works.

---

## 7. Upgrading dependencies

| Package | In repo | Status | Recommendation |
|:--|:--|:--|:--|
| Django | 4.1.7 | End of life since December 2023; no security fixes. Django 4.2 LTS also ended in April 2026. | Move to the current LTS, **Django 5.2** (supported until April 2028). It needs Python 3.10+. |
| stripe | 2.56.0 | Very old. | Upgrade to a current release and review `stripe.error.*` usages and `checkout.Session` calls against Stripe's migration guides. |
| Pillow | 9.4.0 | Has published security advisories. | Upgrade to the current release. |
| reportlab | 3.6.1 | Old. | Upgrade; the table/PDF API used here is stable. |
| python-decimal | listed | Not needed (`decimal` is in the standard library). | Remove. |
| digitalpersona | listed | Not a dependency the code actually imports (it uses the bundled mock or the SDK through Flask). | Remove from requirements; document the SDK install instead. |
| *missing* | — | `python-dotenv`, `django-crispy-forms`, `crispy-bootstrap4`, `django-select2`, `requests`, `flask`, `flask-cors` | Add and pin. |

Suggested upgrade path:

1. Create a branch and a fresh venv on Python 3.12.
2. Install the latest versions, then run `python -W error::DeprecationWarning manage.py check` and fix warnings.
3. Run `python manage.py makemigrations --check` (newer Django can generate migrations for changed defaults).
4. Click through every module listed in [USER_GUIDE.md](USER_GUIDE.md), especially Stripe payment and file uploads.
5. Freeze: `pip freeze > requirements.txt`. Rename or delete `requirments.txt` so there is one source of truth.

---

## 8. Backups and data protection

| What | How | How often |
|:--|:--|:--|
| SQLite | `sqlite3 db.sqlite3 ".backup 'backup/db-$(date +%F).sqlite3'"` (safe while running) | Daily |
| PostgreSQL | `pg_dump -Fc hms > backup/hms-$(date +%F).dump` | Daily |
| Media | `rsync -a media/ backup/media/` | Daily |
| `.env` | Store in a password manager or secret store, not in the backup folder | On change |

Encrypt backups (they contain biometric templates and payment proofs), keep at least one copy off the server, and
test a restore each semester.

---

## 9. Troubleshooting

| Symptom | Cause | Fix |
|:--|:--|:--|
| `ModuleNotFoundError: No module named 'dotenv'` (or `crispy_forms`, `django_select2`, `requests`) | Missing from `requirments.txt` | `pip install python-dotenv django-crispy-forms crispy-bootstrap4 django-select2 requests` |
| `pip install -r requirments.txt` fails on `python-decimal` or `digitalpersona` | Packages not needed or not available | Remove those lines and re-run. |
| `DisallowedHost` with `DEBUG=False` | `ALLOWED_HOSTS` is empty | Set it (section 3.2). |
| Opening a protected page while logged out gives `404 /accounts/login/` | `LOGIN_URL` not set | Add `LOGIN_URL = "login"`. |
| CSS missing in production | `collectstatic` not run, or the proxy is not serving `/static/` | Run `collectstatic`, check the Nginx `alias`. |
| Uploaded photos return 404 in production | `static()` media serving only works with `DEBUG=True` | Serve `/media/` from the web server (section 6.1). |
| "Access Denied. Please login as a student instead." for an admin | No `Admin` row whose `Name` equals the username | Create it (README §8). |
| Hostel creation saves no rooms | `RoomType` table empty | Seed room types (README §8). |
| Hostel save fails with a validation error | `No_Of_Students < 300`, or room counts do not add up to `No_Of_Rooms` | Adjust the numbers. |
| Stripe redirect works but payment stays `PENDING` | Webhook not reaching the server, or wrong `STRIPE_WEBHOOK_SECRET` | Check the Stripe Dashboard → Webhooks → delivery log; use `stripe listen` locally. |
| Student profile crashes in December | Bug C13 | See section 3.4. |
| Fingerprint capture never finishes | Flask service not running, or SDK missing | Open `http://127.0.0.1:5000/test`; use `/mock/capture` for demos. |
| `database is locked` | Concurrent writes on SQLite | Move to PostgreSQL (section 6.3). |
