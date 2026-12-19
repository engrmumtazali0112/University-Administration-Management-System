<div align="center">

# 🎓 University Administration Management System (UniAdmin)

**One web platform for campus residences, fees, mess, discipline and day-to-day student services.**

[![Django](https://img.shields.io/badge/Django-4.2-092E20?style=for-the-badge&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/SQLite-local-07405E?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-production-316192?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Stripe](https://img.shields.io/badge/Stripe-Checkout-635BFF?style=for-the-badge&logo=stripe&logoColor=white)](https://stripe.com/)
[![License](https://img.shields.io/badge/License-MIT-2563eb?style=for-the-badge)](#-credits-team--license)
[![FYP](https://img.shields.io/badge/FYP-UET%20Mardan%202024%E2%80%9325-3b82f6?style=for-the-badge)](#-credits-team--license)

[Quick Start](#-quick-start) · [Demo Accounts](#-demo-accounts) · [Documentation](#-documentation--demo) · [UI Showcase](demo-ui/index.html)

</div>

---

<a id="table-of-contents"></a>
## 📑 Table of Contents

1. [Overview](#-overview)
2. [Feature Highlights](#-feature-highlights)
   - [Four-Role Access Control](#four-role-access-control)
   - [Authentication & Security](#authentication--security)
   - [UI / UX](#ui--ux)
   - [Core Modules](#core-modules)
   - [Interactive Demo UI Showcase](#interactive-demo-ui-showcase)
3. [Tech Stack](#-tech-stack)
4. [Quick Start](#-quick-start)
5. [Environment Variables](#-environment-variables)
6. [Demo Accounts](#-demo-accounts)
7. [Project Structure](#-project-structure)
8. [Documentation & Demo](#-documentation--demo)
9. [Testing & Verification](#-testing--verification)
10. [Credits, Team & License](#-credits-team--license)

---

<a id="-overview"></a>
## 🧭 Overview

**UniAdmin** replaces paper registers and spreadsheets with a single Django web application that serves the whole university community: the people who own the platform, the university administration, residence wardens and students.

It covers the full life-cycle of a campus resident:

- 🏠 **Campus residences & rooms**: hostels, 1- to 10-seater room categories with per-seat pricing, automatic room generation and allocation.
- 💳 **Semester fees**: eight semester installments per student, paid online through **Stripe Checkout** and confirmed by a **signed Stripe webhook**.
- 🍽️ **Mess & biometrics**: membership, weekly menu, four meals a day, and **fingerprint attendance** through a DigitalPersona scanner (with a mock mode for demos).
- 📣 **Communication**: complaints, notices with expiry dates, visitor requests and disciplinary notices with fines and read receipts.
- 📊 **Multi-role analytics**: a dashboard and sidebar tailored to each role, plus an audit and email log for the Platform Owner.

---

<a id="-feature-highlights"></a>
## ✨ Feature Highlights

<a id="four-role-access-control"></a>
### Four-Role Access Control

Every URL is protected on the server, not only hidden in the menu. Each role gets its own dashboard and its own sidebar.

| # | Role | What they can do |
|:-:|:-----|:-----------------|
| 1 | **Platform Owner** | Full visibility across every hostel, account and payment; audit and email log; user and role management; exports. |
| 2 | **University Administration (Admin)** | University-level setup; hostels and rooms; admissions; fee management; exports; managing wardens. |
| 3 | **Warden** | Occupancy of their assigned residences; visitor approvals; mess oversight; complaints; notices; disciplinary notices. |
| 4 | **Student / Resident** | Personal dashboard; editable profile with photo upload; online Stripe fee payments; mess attendance, bills and payment requests; complaints; visitor requests; notices. |

> Platform Owner accounts are never self-registered. Create one with `python manage.py createsuperuser` or promote an existing user with `python manage.py set_role <username> PLATFORM_OWNER`. The full permission matrix lives in [docs/ROLES_AND_EMAIL.md](docs/ROLES_AND_EMAIL.md).

<a id="authentication--security"></a>
### Authentication & Security

- **Login and Register** pages with a four-role selector, a showcase panel for each role, a password visibility toggle, strict email validation and centred, validated forms.
- **Forgot Password** flow: a signed reset token is generated and emailed to the user; links expire after one hour (`PASSWORD_RESET_TIMEOUT`).
- Optional approval for staff sign-ups (`STAFF_SIGNUP_REQUIRES_APPROVAL=True`): Warden and University Admin accounts stay inactive until the Platform Owner activates them.
- Secrets come only from environment variables; secure cookies and HTTPS proxy headers switch on automatically when `DEBUG=False`.

<a id="ui--ux"></a>
### UI / UX

- **Light-blue professional theme**: `#f4f8ff` page background, white cards, `#2563eb` / `#3b82f6` primary accents.
- **Collapsible, responsive sidebar** with a profile card in the footer and navigation tailored to each role.
- **Semantic colours**: blue for primary actions, green for approve / paid, red for delete / reject, amber for pending.
- **Consistent building blocks**: centred forms, responsive tables with horizontal scroll, empty states, toasts and inline validation.

<a id="core-modules"></a>
### Core Modules

| Module | Highlights |
|:-------|:-----------|
| 🏠 **Hostels & Rooms** | Automatic room generation (20 rooms per floor), 1- to 10-seater pricing, room allocation and occupancy tracking. |
| 💳 **Fees & Stripe** | 8 semester installments, Stripe Checkout with webhook confirmation, account book, vouchers, CSV / PDF exports. |
| 🍽️ **Mess & Biometrics** | 4 meals a day, DigitalPersona fingerprint service (Flask) with mock mode, 5-day payment-request rule, bills and requests. |
| 📢 **Complaints & Notices** | Unread badges and notice expiry dates. |
| 🚪 **Visitors** | Pending → Approved / Rejected workflow. |
| ⚖️ **Disciplinary Notices** | Fines and read receipts. |
| 📊 **Analytics & Dashboards** | Role-aware dashboards, plus the **Audit & Email Log** for the Platform Owner. |

<a id="interactive-demo-ui-showcase"></a>
### Interactive Demo UI Showcase

A static, no-server preview of the product, with role and module screens:

- [`demo-ui/index.html`](demo-ui/index.html): interactive showcase of each role and module.
- [`demo-ui/gallery.html`](demo-ui/gallery.html): screen gallery with a lightbox.
- [`demo-ui/UniAdmin_UI_Showcase.pdf`](demo-ui/UniAdmin_UI_Showcase.pdf): printable version for reports and presentations.

---

<a id="-tech-stack"></a>
## 🛠️ Tech Stack

| Layer | Technologies |
|:------|:-------------|
| **Backend** | ![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white) ![Django](https://img.shields.io/badge/Django_4.2-092E20?style=flat-square&logo=django&logoColor=white) ![Flask](https://img.shields.io/badge/Flask-fingerprint_service-000000?style=flat-square&logo=flask&logoColor=white) |
| **Database** | ![SQLite](https://img.shields.io/badge/SQLite-local-07405E?style=flat-square&logo=sqlite&logoColor=white) ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-dj--database--url-316192?style=flat-square&logo=postgresql&logoColor=white) |
| **Payments** | ![Stripe](https://img.shields.io/badge/Stripe-Checkout_%2B_signed_webhook-635BFF?style=flat-square&logo=stripe&logoColor=white) |
| **Frontend** | ![Django Templates](https://img.shields.io/badge/Django_Templates-092E20?style=flat-square&logo=django&logoColor=white) ![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white) ![Bootstrap](https://img.shields.io/badge/Bootstrap-7952B3?style=flat-square&logo=bootstrap&logoColor=white) ![CSS](https://img.shields.io/badge/Custom_light--blue_CSS-2563eb?style=flat-square&logo=css3&logoColor=white) |
| **Libraries** | ReportLab (PDF), Pillow, Select2 (`django-select2`), WhiteNoise, python-dotenv, DigitalPersona SDK |
| **Tools** | ![Git](https://img.shields.io/badge/Git-F05032?style=flat-square&logo=git&logoColor=white) ![VS Code](https://img.shields.io/badge/VS_Code-007ACC?style=flat-square&logo=visualstudiocode&logoColor=white) ![Playwright](https://img.shields.io/badge/Playwright-demo_screenshots-2EAD33?style=flat-square&logo=playwright&logoColor=white) |

---

<a id="-quick-start"></a>
## 🚀 Quick Start

**Prerequisites:** Python 3.12+, Git, and (optionally) a Stripe test account and an SMTP mailbox.

### 1. Clone the repository

```bash
git clone https://github.com/engrmumtazali0112/SmartHostelManagmentSystem_FYP.git
cd SmartHostelManagmentSystem_FYP
```

### 2. Create and activate a virtual environment

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

`requirements.txt` already includes `dj-database-url`, `stripe`, `reportlab`, `Pillow`, `whitenoise`, `django-select2` and `python-dotenv`.

### 4. Configure the environment

Create a `.env` file in the project root (it is loaded automatically). The minimum for local development is:

```dotenv
SECRET_KEY=change-me-to-a-long-random-string
DEBUG=True
```

> ⚠️ Keep `DEBUG=True` when running on `http://127.0.0.1`. With `DEBUG=False` the session cookie is marked secure, so login only works over HTTPS.

See [Environment Variables](#-environment-variables) for Stripe, email and database settings.

### 5. Set up the database

```bash
python manage.py migrate
python manage.py seed_demo_data        # demo accounts, hostels, rooms, students and activity
```

For a real (non-demo) installation, skip the seed and create the first Platform Owner instead:

```bash
python manage.py createsuperuser
```

### 6. Run the server

```bash
python manage.py runserver
```

Open **<http://127.0.0.1:8000/>** (it redirects to the login page) and sign in with one of the [demo accounts](#-demo-accounts).

<details>
<summary><strong>Optional: run the fingerprint service</strong></summary>

The mess module talks to a small Flask service that wraps the DigitalPersona SDK on port `5000`. Without it (or with `FINGERPRINT_MOCK=True`, the default) a demo fingerprint is used, so everything works for demos.

```bash
pip install flask flask-cors
python hostel/fingerprint_service.py
```

Set `FINGERPRINT_MOCK=False` once a real scanner and the SDK are installed.

</details>

<details>
<summary><strong>Optional: test Stripe webhooks locally</strong></summary>

```bash
stripe listen --forward-to 127.0.0.1:8000/hostel/stripe-webhook/
```

Copy the `whsec_…` secret it prints into `STRIPE_WEBHOOK_SECRET`. All routes are listed in [docs/API_REFERENCE.md](docs/API_REFERENCE.md).

</details>

---

<a id="-environment-variables"></a>
## 🔐 Environment Variables

Put these in `.env` (local) or set them in your shell. In PowerShell: `$env:DEBUG = "True"`.

| Variable | Required | Purpose |
|:---------|:--------:|:--------|
| `SECRET_KEY` | ✅ | Django secret key. A dev-only fallback exists; never use it in production. |
| `DEBUG` | ✅ | `True` for local development, `False` in production (default `False`). |
| `ALLOWED_HOSTS` | — | Currently fixed in `settings.py` to `localhost`, `127.0.0.1` and `.vercel.app`; edit there to add hosts. |
| `DATABASE_URL` | — | PostgreSQL URL, parsed by `dj-database-url`. Defaults to local `db.sqlite3`. |
| `STRIPE_PUBLIC_KEY` | For payments | Stripe publishable key (`pk_test_…`). |
| `STRIPE_SECRET_KEY` | For payments | Stripe secret key (`sk_test_…`). |
| `STRIPE_WEBHOOK_SECRET` | For payments | Signing secret used to verify webhook events (`whsec_…`). |
| `EMAIL_HOST` | For email | SMTP host (default `smtp.gmail.com`). |
| `EMAIL_PORT` | For email | SMTP port (default `587`). |
| `EMAIL_HOST_USER` | For email | SMTP user name. |
| `EMAIL_HOST_PASSWORD` | For email | SMTP password or app password. |
| `EMAIL_USE_TLS` | For email | `True` / `False` (default `True`). |
| `DEFAULT_FROM_EMAIL` | For email | Sender, e.g. `UniAdmin <no-reply@your-domain>`. |
| `PLATFORM_OWNER_EMAIL` | — | Comma-separated addresses that receive Platform Owner alerts. |
| `FINGERPRINT_MOCK` | — | `True` (default) uses a demo fingerprint; `False` uses the real scanner service. |
| `STAFF_SIGNUP_REQUIRES_APPROVAL` | — | `True` keeps new Warden / Admin accounts inactive until approved. |

> 💡 Without `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD`, emails are printed to the `runserver` console instead of being sent. Every email is still recorded in the Platform Owner's **Audit & Email Log**.

Example `.env`:

```dotenv
SECRET_KEY=change-me-to-a-long-random-string
DEBUG=True
# DATABASE_URL=postgres://user:password@host:5432/uniadmin

STRIPE_PUBLIC_KEY=pk_test_xxx
STRIPE_SECRET_KEY=sk_test_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx

EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=you@example.com
EMAIL_HOST_PASSWORD=your-app-password
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=UniAdmin <you@example.com>
PLATFORM_OWNER_EMAIL=owner@example.com
```

---

<a id="-demo-accounts"></a>
## 👥 Demo Accounts

`seed_demo_data` builds a realistic, ready-to-explore campus: two hostels (**Hostel A** and **Hostel B**) with rooms, 10 allocated students, fee installments and Stripe payments, mess menu and attendance, complaints, notices, visitor requests, disciplinary notices and audit / email log entries.

```bash
python manage.py seed_demo_data                     # seed an empty database
python manage.py seed_demo_data --reset             # back up db.sqlite3, wipe all data, then seed
python manage.py seed_demo_data --reset --noinput   # same, without the confirmation prompt
```

> Without `--reset` the command refuses to touch a database that already has users, so demo rows are never mixed into real data. With `--reset` on SQLite, a backup named `db.sqlite3.bak-before-seed-YYYYMMDD` is written first.

All demo accounts share **one password**, printed at the end of the seed run and defined as `DEMO_PASSWORD` in [`hostel/management/commands/seed_demo_data.py`](hostel/management/commands/seed_demo_data.py).

| Role | Username(s) | Notes |
|:-----|:------------|:------|
| Platform Owner | `owner` | Full platform access. |
| University Admin | `uadmin` | University-level administration. |
| Warden | `warden1`, `warden2` | Assigned to Hostel A and Hostel B. |
| Student | `student1` … `student10` | Allocated across both hostels with mixed fee status. |

> ⚠️ **Demo credentials are for local testing only.** Never seed demo data into a production database, and change or remove these accounts before any public deployment.

---

<a id="-project-structure"></a>
## 🗂️ Project Structure

```text
SmartHostelManagmentSystem_FYP/
├── manage.py                     # Django management entry point
├── requirements.txt              # Python dependencies
├── package.json                  # Tailwind CSS / PostCSS tooling
├── vercel.json                   # Vercel deployment config
├── .env                          # Local secrets (not committed)
│
├── hostel_management_system/     # Django project
│   ├── settings.py               #   env-driven settings (DB, Stripe, email, roles)
│   ├── urls.py                   #   root URL configuration
│   └── wsgi.py / asgi.py         #   server entry points
│
├── hostel/                       # Main application
│   ├── models.py                 #   hostels, rooms, students, fees, mess, notices, audit…
│   ├── views.py                  #   module views (rooms, fees, mess, complaints, visitors…)
│   ├── role_views.py             #   role dashboards, user & role management, audit log
│   ├── roles.py                  #   role constants, permission checks, decorators
│   ├── allocation.py             #   room generation and allocation logic
│   ├── forms.py / validation.py  #   forms and shared validation rules
│   ├── urls.py                   #   app URL routes
│   ├── context_processors.py     #   injects the current role into templates
│   ├── fingerprint_service.py    #   Flask + DigitalPersona fingerprint service
│   ├── utils/                    #   email.py (notifications), audit.py (audit trail)
│   ├── management/commands/      #   seed_demo_data, set_role, grant_admin
│   ├── migrations/               #   database schema history
│   ├── templates/                #   base layout, partials, user_auth, role & module pages
│   ├── templatetags/             #   custom template filters
│   ├── static/                   #   app CSS, JS and images
│   └── tests.py, test_flows.py, test_ui_polish.py
│
├── docs/                         # Project documentation
│   ├── README.md, ARCHITECTURE.md, USER_GUIDE.md
│   ├── API_REFERENCE.md, DEPLOYMENT.md, ROLES_AND_EMAIL.md
│   └── final_report/             #   FYP report (PDF / DOCX), diagrams, screenshots
│
├── demo-ui/                      # Static UI showcase (index, gallery, PDF, assets)
├── static/                       # Project-wide static files
└── media/                        # User uploads (profile photos, receipts, attachments)
```

---

<a id="-documentation--demo"></a>
## 📚 Documentation & Demo

| Document | Description |
|:---------|:------------|
| [docs/README.md](docs/README.md) | Documentation home: summary, features, setup and repository map. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture, data model, request flows and known issues. |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Step-by-step guide for each role. |
| [docs/API_REFERENCE.md](docs/API_REFERENCE.md) | URL routes, views and the Stripe webhook. |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Deploying with PostgreSQL, static files and production settings. |
| [docs/ROLES_AND_EMAIL.md](docs/ROLES_AND_EMAIL.md) | Permission matrix, email notifications and role commands. |

**Final Year Project report**

- 📄 [University_Administration_Management_System_FYP_Report.pdf](docs/final_report/University_Administration_Management_System_FYP_Report.pdf)
- 📝 [University_Administration_Management_System_FYP_Report.docx](docs/final_report/University_Administration_Management_System_FYP_Report.docx)

**UI showcase**

- 🖥️ [demo-ui/index.html](demo-ui/index.html)
- 🖼️ [demo-ui/gallery.html](demo-ui/gallery.html)
- 📑 [demo-ui/UniAdmin_UI_Showcase.pdf](demo-ui/UniAdmin_UI_Showcase.pdf)

> GitHub shows `.html` files as source. Download or clone the repository and open them in a browser to see the showcase.

---

<a id="-testing--verification"></a>
## 🧪 Testing & Verification

```bash
# System checks: settings, URLs, models and templates
python manage.py check

# Full test suite for the hostel app
python manage.py test hostel
```

The suite covers models and views (`tests.py`), end-to-end role flows (`test_flows.py`) and UI regressions (`test_ui_polish.py`). `seed_demo_data` also verifies every demo login at the end of its run.

---

<a id="-credits-team--license"></a>
## 🏆 Credits, Team & License

**University Administration Management System (UniAdmin)**: Final Year Project
Department of Computer Science, **University of Engineering & Technology (UET) Mardan**, Session **2024–2025**

| Name | Role |
|:-----|:-----|
| **Mumtaz Ali** | Lead Developer |
| **Muhammad Maaz** | Backend Developer |
| **Muhammad Abubakar** | Frontend Developer |

**Supervisor:** Dr. Sarwar Shah Saib

### License

Released under the **MIT License**. You may use, copy, modify and distribute this software, provided the copyright notice and permission notice are included in all copies or substantial portions of it.

### Acknowledgements

- **UET Mardan**, Department of Computer Science, for academic support.
- **Dr. Sarwar Shah Saib** for supervision and guidance.
- The **Django**, **Stripe**, **ReportLab** and wider open-source communities for the tools this project is built on.

---

<div align="center">

**Made with ❤️ at UET Mardan** · ⭐ Star the repository if UniAdmin helped you.

[Back to top ↑](#table-of-contents)

</div>
