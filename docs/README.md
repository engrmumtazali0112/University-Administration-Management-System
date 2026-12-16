# University Administration Management System (UniAdmin) — Documentation

> **Final Year Project · University of Engineering & Technology Mardan · Computer Science · 2024–2025**
>
> This documentation suite was produced from a **static review of the repository** (models, views, URL
> configuration, templates, settings and the fingerprint service) on 2026-12-15. Flows were read, not executed.
> Where the code and its own README disagree, or where something looks broken, the item is marked **⚠** and
> collected in [ARCHITECTURE.md → Known issues](ARCHITECTURE.md#9-known-issues--technical-debt).

---

## Contents

1. [Executive summary](#1-executive-summary)
2. [Features](#2-features)
3. [Roles](#3-roles)
4. [Technology stack](#4-technology-stack)
5. [Prerequisites](#5-prerequisites)
6. [Environment variables](#6-environment-variables)
7. [Installation](#7-installation)
8. [First run: seed data and the first admin](#8-first-run-seed-data-and-the-first-admin)
9. [Documentation map](#9-documentation-map)
10. [Repository layout](#10-repository-layout)
11. [Security and data-handling notes](#11-security-and-data-handling-notes)
12. [Project information](#12-project-information)

---

## 1. Executive summary

The **University Administration Management System** replaces paper registers and spreadsheets in a university hostel with a
single web application. It covers the whole life-cycle of a resident:

- the **administration** sets up hostels, room categories (1- to 10-seater) and prices, then admits students and
  allocates rooms;
- each student is billed **per semester over eight semesters** (room price × 8) and can pay online through
  **Stripe Checkout**;
- an optional **mess (cafeteria)** subsystem handles membership applications, a weekly menu, four-meal daily
  attendance (manual or **fingerprint**), billing and payment requests with proof of payment;
- day-to-day communication is handled by **notices**, **complaints**, **visitor requests** and
  **disciplinary ("showcase") notices** with optional fines.

It is a classic server-rendered Django monolith: one app (`hostel`), SQLite by default, Django templates for the UI
and one optional companion process (a Flask service that talks to a DigitalPersona fingerprint reader).

---

## 2. Features

| Module | What it does | Main users |
|:--|:--|:--|
| **Hostel & room management** | Create hostels with per-type room counts and prices; rooms are generated automatically (numbered by floor, 20 rooms per floor); search, filter, edit, delete. Occupancy is recalculated from allocated students. | Admin |
| **Student management** | Add/edit/delete students, link them to a Django user, room and hostel; profile photo (auto-compressed to 200×200); searchable, sortable, paginated list; CSV and PDF export; bulk fee-reminder e-mail. | Admin |
| **Hostel fee management** | Eight semester installments (`Fall-YYYY`, `Spring-YYYY+1` …) are created for every new student; fee status is `NOT_PAID`, `PARTIALLY_PAID` or `FULLY_PAID`; per-student account book; collection summary for the whole hostel. | Admin, Student |
| **Online payments (Stripe)** | Checkout Session for hostel fees; success/cancel pages; signed webhook (`checkout.session.completed`) as a safety net. | Student |
| **Mess management** | Membership application → admin approval → activate/deactivate; weekly/monthly menu with per-meal prices; attendance for breakfast, lunch, evening tea and dinner. | Admin, Student |
| **Mess billing & payment requests** | Cost is derived from attendance; after **5 distinct attendance days in the last 30** a student may submit a payment request (method, transaction id, screenshot); admin approves or rejects it. | Admin, Student |
| **Biometric attendance** | Fingerprint enrolment and staff-operated fingerprint attendance, backed by a Flask microservice (`hostel/fingerprint_service.py`) for a DigitalPersona reader. | Admin, Student |
| **Notice board** | Admin publishes notices with optional expiry and an active flag; students read active notices; the dashboard shows the latest five. | Admin, Student |
| **Complaints** | Students submit typed complaints; admin sees an unread badge and a list that marks items as read. | Admin, Student |
| **Visitor management** | Students request a visit (name, contact, CNIC/ID, purpose, time in/out); admin approves or rejects; students see their history. | Admin, Student |
| **Disciplinary (showcase) notices** | Admin issues noise / fine / damage / misconduct notices to one or many students with optional fine amount and due date; students read them (read-receipts are tracked). | Admin, Student |
| **Dashboards** | Admin: student, payment, room, complaint, notice, visitor and mess counters + today's menu. Student: fee progress, mess dues, notices, today's menu, unread disciplinary notices. | Admin, Student |

---

## 3. Roles

The data model contains an `AdminRole` table (`superuser`, `staff`, `manager`) but **the views do not use it**. In
practice the application distinguishes exactly two roles:

| Role | How the system recognises it | Lands on |
|:--|:--|:--|
| **Admin** (also used as the **Warden** / hostel administrator) | A Django `User` with `is_staff=True` **and** a row in the `Admin` table whose `Name` equals the username (the custom login page checks this when the *Admin* tab is selected). | `/hostel/dashboard/` |
| **Student / Resident** | A Django `User` with a linked `Student` record (the *Student* tab of the login page checks this). | `/hostel/student/dashboard/` |

> **There is no separate "Warden" role.** Everything a warden does (admitting residents, approving mess
> memberships, handling complaints and visitors, issuing notices) is done through the Admin role.
> [USER_GUIDE.md](USER_GUIDE.md) is organised accordingly.

---

## 4. Technology stack

| Layer | Technology |
|:--|:--|
| Language / framework | Python, **Django 4.1.7** (pinned in `requirments.txt`) |
| Database | **SQLite** (`db.sqlite3`); README badges mention PostgreSQL but `settings.py` does not use it |
| Payments | **Stripe** Python SDK `2.56.0` (Checkout Sessions + webhook) |
| PDF / images | ReportLab 3.6.1, Pillow 9.4.0 |
| Forms / widgets | django-crispy-forms + crispy-bootstrap4, django-select2 |
| Front end | Django templates, Bootstrap 5 (login page), **Tailwind via CDN** + Font Awesome (base layout), jQuery, Select2, moment.js |
| Biometrics | Flask + flask-cors service (`hostel/fingerprint_service.py`, port 5000) using the DigitalPersona SDK; a mock device module (`hostel/digitalpersona.py`) |
| Configuration | `python-dotenv` (`.env`) for the secret key and Stripe keys |

`package.json` lists Tailwind, PostCSS and Autoprefixer as dev dependencies, but there is **no build step**: the
templates load Tailwind from its CDN.

---

## 5. Prerequisites

- **Python 3.8 – 3.11** if you keep Django 4.1.7 (Django 4.1 does not officially support newer Pythons; see
  [DEPLOYMENT.md](DEPLOYMENT.md#7-upgrading-dependencies))
- `pip` and `venv`
- Git
- A **Stripe account** in test mode (only needed to try online payments) and, optionally, the
  [Stripe CLI](https://stripe.com/docs/stripe-cli) to forward webhooks locally
- *Optional:* a **DigitalPersona** U.are.U reader + SDK for real fingerprint capture
- *Optional:* an SMTP account for fee-reminder e-mails
- *Not required:* Node.js (the Tailwind dev dependencies are unused)

---

## 6. Environment variables

`settings.py` calls `load_dotenv()`, so a `.env` file in the **project root** (next to `manage.py`) is picked up.
Only the variables below are read:

| Variable | Purpose | Notes |
|:--|:--|:--|
| `DJANGO_SECRET_KEY` | Django `SECRET_KEY` | **Set this in every non-throw-away environment.** ⚠ If unset, `settings.py` falls back to an insecure key that is committed to the repository. |
| `STRIPE_TEST_PUBLISHABLE_KEY` | Stripe publishable key (`pk_test_…`) | ⚠ `settings.py` contains a literal fallback value. Treat it as exposed and rotate it. |
| `STRIPE_TEST_SECRET_KEY` | Stripe secret key (`sk_test_…`) | ⚠ Same as above. |
| `STRIPE_WEBHOOK_SECRET` | Signing secret (`whsec_…`) used by `stripe.Webhook.construct_event` | Defaults to a placeholder, so webhook verification fails until you set it. |

Values that are **hard-coded** today (change `settings.py` / `views.py` if you need to configure them):

| Setting | Current value |
|:--|:--|
| `DEBUG` | `True` |
| `ALLOWED_HOSTS` | `[]` |
| Database | SQLite file `db.sqlite3` |
| Fingerprint service URL (`FLASK_SERVICE_URL` in `views.py`) | `http://127.0.0.1:5000` |
| E-mail backend / `DEFAULT_FROM_EMAIL` | Not configured (Django defaults) |
| Stripe currency | `inr` (the UI shows `Rs` / `Pkr`) |

A safe `.env` template (placeholders only — never commit real values):

```dotenv
# .env  (project root; keep out of version control)
DJANGO_SECRET_KEY=replace-with-a-long-random-string
STRIPE_TEST_PUBLISHABLE_KEY=pk_test_replace_me
STRIPE_TEST_SECRET_KEY=sk_test_replace_me
STRIPE_WEBHOOK_SECRET=whsec_replace_me
```

Generate a secret key with:

```bash
python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
```

---

## 7. Installation

> ⚠ `requirments.txt` (note the spelling) is **incomplete**. `settings.py`, `forms.py` and `views.py` import
> `dotenv`, `crispy_forms`, `crispy_bootstrap4`, `django_select2` and `requests`, none of which are listed.
> Django will not start without them.

**Windows (PowerShell)**

```powershell
cd D:\Internship\SmartHostelManagmentSystem_FYP

python -m venv .venv
.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirments.txt
pip install python-dotenv django-crispy-forms crispy-bootstrap4 django-select2 requests
```

**macOS / Linux**

```bash
cd SmartHostelManagmentSystem_FYP
python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirments.txt
pip install python-dotenv django-crispy-forms crispy-bootstrap4 django-select2 requests
```

If `pip install -r requirments.txt` stops on `python-decimal` or `digitalpersona`, delete those two lines and
re-run: `decimal` is part of the Python standard library, and the project already ships its own device module.
The package versions of the extra libraries were not pinned by the original authors; once you have a working
environment, run `pip freeze > requirements.txt` to lock it.

For the optional fingerprint microservice also install:

```bash
pip install flask flask-cors
```

Create the `.env` file described in [section 6](#6-environment-variables), then:

```bash
python manage.py migrate        # applies all 97 migrations to db.sqlite3
python manage.py check          # sanity check
python manage.py runserver      # http://127.0.0.1:8000/
```

Useful URLs once the server is running:

| URL | What |
|:--|:--|
| `http://127.0.0.1:8000/` | Redirects to the login page |
| `http://127.0.0.1:8000/hostel/login/` | Login (Admin / Student tabs) |
| `http://127.0.0.1:8000/hostel/register/` | Self-registration |
| `http://127.0.0.1:8000/admin-panal/` | Django admin site (the spelling `panal` is intentional in `urls.py`) |

> The repository ships with a **populated** `db.sqlite3`. For a clean start, back it up and delete it before
> running `migrate`.

---

## 8. First run: seed data and the first admin

A fresh database needs two things that the UI cannot create for you. Open `python manage.py shell` and run:

**a) Room categories.** `RoomType` is not registered in the Django admin, and hostel creation only generates rooms
for room types that already exist.

```python
from hostel.models import RoomType

names  = ["One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"]
prices = [12000, 10000, 9000, 8000, 7500, 7000, 6500, 6000, 5500, 5000]   # defaults used by the code

for capacity, (n, p) in enumerate(zip(names, prices), start=1):
    RoomType.objects.get_or_create(type_name=f"{n} Seater",
                                   defaults={"capacity": capacity, "price": p})
```

**b) The first administrator.** The login page's *Admin* tab looks up `Admin.objects.get(Name=<username>)`, and the
staff-only pages require `is_staff`. Create a superuser, then add the matching `Admin` row:

```bash
python manage.py createsuperuser        # e.g. username: warden
```

```python
from django.contrib.auth.models import User
from hostel.models import Admin

u = User.objects.get(username="warden")
Admin.objects.create(
    Name=u.username,                  # must equal the login username
    Email=u.email or "warden@example.com",
    Password="not-used",              # legacy column; authentication uses Django's User password
    Contact_Information="-",
    Admin_Role="Superuser",
)
```

Now sign in at `/hostel/login/` with the **Admin** tab. At least one `Admin` row must exist, because submitting a
complaint assigns it to `Admin.objects.first()`.

> ⚠ The **Register → Admin** option on the public registration page creates a `User` that is *not* staff and
> stores the **full name** (not the username) in `Admin.Name`, so such accounts normally cannot pass the admin
> login or the staff-only pages. Use the procedure above instead.

---

## 9. Documentation map

| File | Read it for |
|:--|:--|
| [README.md](README.md) | This page: overview, requirements, environment, installation, first run |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Architecture diagrams, folder structure, data flow, ER diagram, business rules, access-control matrix, known issues |
| [USER_GUIDE.md](USER_GUIDE.md) | Step-by-step instructions for Admin/Warden and Student/Resident |
| [API_REFERENCE.md](API_REFERENCE.md) | Every route, form fields, JSON/webhook/Flask endpoints, status codes |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Local setup details, builds, production hardening and deployment, troubleshooting |
| [`../demo-ui/index.html`](../demo-ui/index.html) | Open in a browser for an animated, interactive product showcase (no server needed) |

The thesis material (ERD, class, sequence and use-case diagrams, slides and posters) lives in
[`../Thesis/`](../Thesis/) and screenshots in [`../Demo/Screenshot/`](../Demo/Screenshot/).

---

## 10. Repository layout

```text
SmartHostelManagmentSystem_FYP/
├── manage.py
├── requirments.txt                 # Python deps (incomplete — see §7)
├── package.json                    # unused Tailwind dev deps
├── db.sqlite3                      # SQLite database (contains data)
├── hostel_management_system/       # Django project: settings, urls, wsgi, asgi
├── hostel/                         # The single Django app
│   ├── models.py  views.py  urls.py  forms.py  admin.py
│   ├── fingerprint_service.py      # Flask microservice for the fingerprint reader
│   ├── digitalpersona.py           # mock fingerprint device
│   ├── migrations/                 # 0001 … 0097
│   ├── templates/                  # base, dashboards + one folder per module
│   ├── templatetags/               # custom filters
│   └── static/                     # css, js, images, FeeChallan.pdf
├── static/                         # project-level css/js (notice board)
├── staticfiles/                    # collectstatic output (generated)
├── media/                          # user uploads (photos, receipts, proofs)
├── Demo/                           # screenshots of the running system
├── Thesis/                         # thesis, progress slides, UML/ERD diagrams
├── docs/                           # ← this documentation
└── demo-ui/                        # ← standalone animated showcase
```

---

## 11. Security and data-handling notes

These are the points a reviewer would raise first; details and fixes are in
[ARCHITECTURE.md §9](ARCHITECTURE.md#9-known-issues--technical-debt) and
[DEPLOYMENT.md §3](DEPLOYMENT.md#3-production-hardening-checklist).

1. **Committed secrets.** `settings.py` carries fallback Stripe test keys and a Django secret key. Rotate the
   Stripe keys, move all values to environment variables and remove the defaults.
2. **`.gitignore` is malformed.** The last line merges `.env` with an unrelated string, so `.env` is **not**
   actually ignored. Fix it before creating a `.env`.
3. **Personal data in the repository.** `db.sqlite3` and `media/` (profile photos, transcripts, ID images,
   payment proofs) should not be published or pushed to a public remote.
4. **Authorization gaps.** Many admin views (hostel/room/student CRUD, fee management, complaint list) are protected
   only by `@login_required`, so a signed-in student who knows the URL can reach them. Add role checks before any real use.
5. **Plain-text password column.** `Admin.Password` stores whatever is passed to it; do not put real passwords there.
6. **Biometric data.** Fingerprint templates are stored as raw binary in `Fingerprint.fingerprint_template`. Treat the
   database as highly sensitive and consider encryption at rest.
7. **Debug configuration.** `DEBUG=True`, empty `ALLOWED_HOSTS`, non-secure session cookies.
8. **End-of-life framework.** Django 4.1 no longer receives security fixes; plan an upgrade.

---

## 12. Project information

| | |
|:--|:--|
| **University** | University of Engineering & Technology Mardan |
| **Department** | Computer Science |
| **Programme** | Final Year Project, academic year 2024–2025 |
| **Team** | Mumtaz Ali (lead developer), Muhammad Maaz (backend), Muhammad Abubakar (frontend) |
| **Supervisor** | Dr. Sarwar Shah Saib |
| **Contact / socials** | See the repository's root `README.md` |
| **License** | The root README states *MIT*, but **no `LICENSE` file exists in the repository** — add one to make the terms explicit. |
