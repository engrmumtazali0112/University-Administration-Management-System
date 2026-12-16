# Architecture

This document describes how the University Administration Management System is put together: components, folder structure,
request flow, data model, business rules, integrations, and the defects found during review.

> **Method.** Everything here comes from reading the source (`models.py`, `views.py`, `urls.py`, `forms.py`,
> `admin.py`, `settings.py`, `fingerprint_service.py`, base/login templates and the migration list). Nothing was
> executed. Statements about runtime failures are therefore *"will raise"* only where the code makes that
> unambiguous, and *"appears to"* otherwise.

## Contents

1. [System overview](#1-system-overview)
2. [Architecture diagram](#2-architecture-diagram)
3. [Folder structure](#3-folder-structure)
4. [Request lifecycle and authentication](#4-request-lifecycle-and-authentication)
5. [Access-control matrix](#5-access-control-matrix)
6. [Data model](#6-data-model)
7. [Business rules](#7-business-rules)
8. [Data flows and integrations](#8-data-flows-and-integrations)
9. [Known issues & technical debt](#9-known-issues--technical-debt)
10. [URL and endpoint summary](#10-url-and-endpoint-summary)

---

## 1. System overview

| Aspect | Description |
|:--|:--|
| Style | Server-rendered **monolith** (Django MVT). No REST/GraphQL API and no SPA; the browser receives HTML. |
| Deployable units | 1) the Django project; 2) *optionally* the Flask fingerprint service (`hostel/fingerprint_service.py`). |
| Apps | One Django app, `hostel`, containing all models, views and templates. |
| Persistence | SQLite file `db.sqlite3`; uploaded files in `media/`. |
| External services | Stripe (Checkout + webhook), a DigitalPersona fingerprint reader (through the Flask service), SMTP (for bulk fee reminders; not configured). |
| Auth | Django's session authentication with `django.contrib.auth.User`. Roles are derived from related rows (`Student`, `Admin`) and the `is_staff` flag. |
| UI | Django templates extending `templates/base.html` (fixed top bar, collapsible sidebar, Tailwind via CDN, Font Awesome). The login page is standalone Bootstrap 5. |

---

## 2. Architecture diagram

```mermaid
flowchart LR
    subgraph Browsers["Browsers"]
        A["Admin / Warden"]
        S["Student / Resident"]
    end

    subgraph Django["Django project: hostel_management_system"]
        U["urls.py<br/>/hostel/... , /admin-panal/"]
        V["hostel.views<br/>function-based views"]
        T["Templates<br/>base.html + module folders"]
        M["hostel.models<br/>25 models"]
        W["Stripe webhook view"]
    end

    DB[("SQLite<br/>db.sqlite3")]
    MEDIA[["media/<br/>photos, proofs, receipts"]]
    STRIPE["Stripe<br/>Checkout Sessions"]
    FP["Flask fingerprint service<br/>127.0.0.1:5000"]
    DEV["DigitalPersona reader"]
    MAIL["SMTP server"]

    A --> U
    S --> U
    U --> V
    V --> T
    V --> M
    M --> DB
    V --> MEDIA
    V --> STRIPE
    STRIPE --> W
    W --> M
    V --> FP
    FP --> DEV
    V -.-> MAIL
```

**Layering inside the app**

| Layer | Where | Notes |
|:--|:--|:--|
| Routing | `hostel_management_system/urls.py`, `hostel/urls.py` | The app is mounted at `/hostel/`; `/` redirects to the login view. |
| Controllers | `hostel/views.py` (≈5,700 lines) | Function-based views, grouped by comment banners. Contains validation, orchestration and report generation. |
| Domain / persistence | `hostel/models.py` | Models carry significant logic (fee status, voucher numbers, milestone checks, Stripe completion). |
| Forms | `hostel/forms.py`, plus `CustomUserCreationForm` inside `views.py` | Most pages read `request.POST` directly instead of using forms. |
| Presentation | `hostel/templates/**`, `hostel/templatetags/**` | One folder per module. |
| Static / media | `hostel/static`, `static/`, `staticfiles/`, `media/` | `STATIC_ROOT=staticfiles`, `MEDIA_ROOT=media`. |

---

## 3. Folder structure

```text
SmartHostelManagmentSystem_FYP/
├── manage.py
├── requirments.txt               # incomplete dependency list (see §9, D1)
├── package.json / package-lock.json   # Tailwind dev deps; not used in a build
├── db.sqlite3                    # SQLite database (data included)
├── projectdir.txt, project_dir.txt    # old directory listings
│
├── hostel_management_system/     # PROJECT PACKAGE
│   ├── settings.py               # INSTALLED_APPS, SQLite, Stripe keys via os.getenv, static/media
│   ├── urls.py                   # admin-panal/, hostel/, select2/, '' → login, media (DEBUG)
│   ├── wsgi.py / asgi.py
│
├── hostel/                       # THE APPLICATION
│   ├── models.py                 # 25 models
│   ├── views.py                  # all request handlers
│   ├── urls.py                   # about 85 route entries, grouped by comment banners
│   ├── forms.py                  # ShowcaseNoticeForm, MessMembershipForm, MessAttendanceForm
│   ├── admin.py                  # Django-admin registrations (RoomType and others are NOT registered)
│   ├── custom_filters.py         # duplicate of templatetags/custom_filters.py
│   ├── fingerprint_service.py    # Flask microservice for the reader (separate process)
│   ├── digitalpersona.py         # mock device (capture() returns fixed bytes)
│   ├── migrations/               # 0001 … 0097
│   ├── templatetags/             # custom_filters.py, filters.py
│   ├── static/                   # css/, js/, images/ (default avatar, slider), FeeChallan.pdf
│   └── templates/
│       ├── base.html             # layout, sidebar (role-specific links), dropdown JS
│       ├── dashboard.html        # admin dashboard
│       ├── student_dashboard.html, student_dues.html
│       ├── user_auth/            # login, register, std_profile
│       ├── hostel_management/    # add/edit/list hostels, view rooms, manage_room_prices
│       ├── room_management/      # add/edit/list rooms, delete confirmation
│       ├── student_management/   # add/edit/list/view/delete student
│       ├── payment_management/   # account_book, add_payment, fee_management, success, …
│       ├── mess_management/      # menu, membership, attendance (per meal), fingerprint enrolment
│       ├── mess_bill_payment/    # mess_bill, account book, payment requests, fingerprint views
│       ├── notice_complaint_management/  # notices + complaints
│       ├── student_showcaseNotice/       # disciplinary notices (admin + student)
│       └── visitor_management/           # visitor requests (admin + student)
│
├── static/                       # project-level static (notice board css/js)  → STATICFILES_DIRS
├── staticfiles/                  # collectstatic output  → STATIC_ROOT
├── media/                        # uploads: student_profiles, payment_proofs, payment_screenshots, …
├── Demo/                         # screenshots
├── Thesis/                       # thesis docs, progress decks, UML + ERD images (Thesis/Flow Digram/)
├── docs/                         # this documentation
└── demo-ui/                      # standalone animated showcase (index.html)
```

---

## 4. Request lifecycle and authentication

1. **Routing.** `/` → redirect to `login`. Everything functional lives under `/hostel/…`; the Django admin is at
   `/admin-panal/`; `django-select2` endpoints are at `/select2/`; uploaded files are served at `/media/` through
   `static()` (which only works while `DEBUG=True`).
2. **Middleware.** Stock Django stack: security, sessions, common, CSRF, authentication, messages, clickjacking.
   Sessions last 1 day (`SESSION_COOKIE_AGE = 86400`); `SESSION_COOKIE_SECURE = False`.
3. **Login (`user_login`).** The login form posts `username`, `password` and `login_type`:
   - `login_type = admin` → authenticates, then requires `Admin.objects.get(Name=username)`; on success redirects
     to `dashboard`, otherwise shows *"Access Denied. Please login as a student instead."*
   - otherwise → requires `Student.objects.get(user=user)`; redirects to `student_dashboard`, else *"Access Denied.
     Please login as an admin instead."*
4. **Registration (`user_register`).** Creates a `User` and either a `Student` (registration type *user*) or an `Admin`
   row (registration type *admin*). See §9 S5 and C14 for the consequences.
5. **Authorization.** Done per view with `@login_required`, `@staff_member_required`,
   `@user_passes_test(lambda u: u.is_staff)` or inline checks such as `hasattr(request.user, 'student')` /
   `request.user.is_staff`. There is no middleware or mixin enforcing roles globally.
6. **Context.** The sidebar in `base.html` branches on `user.student` / `user.is_staff`. It expects counters such as
   `unread_complaints`, `unread_payment_requests` and `unread_showcase_notices`; `unread_notices_count` in `views.py` is
   written like a context processor but **is not registered** in `settings.py`, so those badges appear only if a view
   supplies them.
7. **Responses.** HTML (most views), redirects with `django.contrib.messages` flash messages, one CSV and one PDF download,
   and a few JSON endpoints (see [API_REFERENCE.md](API_REFERENCE.md)).

---

## 5. Access-control matrix

How each route group is **actually** protected today (from the decorators and inline checks in `views.py`).

| Guard | Routes |
|:--|:--|
| **None** (anonymous requests reach the view) | `login`, `register`, `logout`; ⚠ `list_hostels`, `add_hostel`, `edit_hostel`, `delete_hostel`, `view_hostel_rooms`, `assign_hostel`, `list_rooms`, `delete_room`, `delete_student`, `update_visitor_request` |
| **`@login_required` only** (any signed-in user, including students) | `dashboard` (admin dashboard), `add_student`, `list_students`, `view_student`, `edit_student`, `export_students_csv/pdf`, `bulk_fee_reminder`, `add_room`, `edit_room`, `fee_management`, `list_complaints`, `view_complaint`, `student_notices`, `student_view_notice`, `view_mess_menu`, `mess_bill`, `student_mess_payment_details`, Stripe success/cancel/checkout |
| **Student-only (inline `hasattr(user, 'student')`)** | `student_dashboard`, `submit_complaint`, `add_payment`, `payment_request_form`, `create_stripe_checkout_session`; `request_visitor`, `visitor_requests`, `std_request_history`, mess apply/status/attendance/fingerprint views and `std_profile` rely on `request.user.student` and fail for non-students |
| **Staff-only (inline `is_staff`)** | notice admin views (`add_notice`, `list_of_notices`, `view_notice`, `edit_notice`, `delete_notice`), `admin_manage_visitor_requests`, and viewing another student's `account_book` (`account-book/<student_id>/`) |
| **Staff-only (decorator)** | showcase notices (create/list/view/edit/delete) and `search_students` (`@user_passes_test(is_staff)`); mess administration — `admin_mess_management`, `mess_request`, `inactive_memberships`, `rejected_applications`, `manage_attendance`, the four per-meal attendance lists, `add_mess_menu`, `add_multiple_menu_items`, `fingerprint_attendance`, `admin_payment_requests`, `process_payment_request` (`@staff_member_required`); `payment_request_details` (`is_admin`) |
| **Webhook (no session)** | `stripe_webhook` — `@csrf_exempt`, authenticated by the Stripe signature |

> ⚠ Because the sidebar hides admin links from students, the gaps are easy to miss in normal use. They are real:
> see §9 S4.

---

## 6. Data model

25 models in `hostel/models.py`. Field names mix `PascalCase_With_Underscores` (older models) and `snake_case`
(newer ones). The authors' own diagrams are in `Thesis/Flow Digram/ERDDigram.jpg` and `FYP_ERD.png`; the diagrams
below reflect the **current** `models.py`.

### 6.1 Accommodation and fees

```mermaid
erDiagram
    HOSTEL ||--o{ ROOM : has
    ROOMTYPE ||--o{ ROOM : categorises
    HOSTEL ||--o{ STUDENT : houses
    ROOM ||--o{ STUDENT : allocated
    USER ||--o| STUDENT : login
    STUDENT ||--o{ PAYMENT : semester_fees
    STUDENT ||--o{ STRIPEPAYMENT : online_attempts
    PAYMENT |o--o{ STRIPEPAYMENT : recorded_as
    STUDENT ||--o{ FEEREMINDER : reminded

    HOSTEL {
        int Hostel_ID PK
        string Hostel_Name UK
        int No_Of_Rooms
        int No_Of_Students
        int One_to_Ten_Seater_Rooms
        decimal One_to_Ten_Seater_Price
    }
    ROOMTYPE {
        int id PK
        string type_name UK
        int capacity
        int price
    }
    ROOM {
        int Room_ID PK
        string Room_No UK
        string Room_Type
        int Capacity
        int Floor_No
        int Students_Alloted
        decimal Price
        bool is_available
    }
    STUDENT {
        int Student_ID PK
        string Registration_Number UK
        string F_Name
        string L_Name
        string Department
        string fee_status
        decimal room_price
        decimal total_fee
        decimal total_paid_amount
        int paid_installment_count
    }
    PAYMENT {
        int Payment_ID PK
        string Fee_Type
        decimal Amount_Due
        decimal Amount_Paid
        string Receipt_Number
        string Fee_Status
        string Voucher_No
        string Payment_Mode
        int Installment_Number
    }
    STRIPEPAYMENT {
        int id PK
        decimal amount
        string stripe_payment_intent_id
        string status
        string semester
    }
```

### 6.2 Mess and biometrics

```mermaid
erDiagram
    STUDENT ||--o| FINGERPRINT : enrols
    STUDENT ||--o| MESSMEMBERSHIP : applies
    FINGERPRINT |o--o| MESSMEMBERSHIP : verifies
    STUDENT ||--o{ MESSATTENDANCE : marks
    STUDENT ||--o{ MESSBILL : billed
    MESSBILL ||--o{ MESSPAYMENT : paid_by
    STUDENT ||--o{ MESSPAYMENTREQUEST : requests
    MESSPAYMENTREQUEST }o--o{ MESSBILL : covers
    STUDENT ||--o{ MESSFEE : fees
    STUDENT ||--o{ MESSREQUEST : requests_info

    MESSMENU {
        date date
        string day
        string meal_time
        text dish_name
        decimal price
    }
    MESSMEMBERSHIP {
        date start_date
        date end_date
        bool approved
        bool is_active
        string status
    }
    FINGERPRINT {
        binary fingerprint_template
        datetime last_updated
    }
    MESSATTENDANCE {
        date date
        string meal_time
        bool is_present
        decimal price_charged
    }
    MESSBILL {
        date bill_date
        string bill_month
        int bill_year
        decimal total_amount
        bool paid_status
    }
    MESSPAYMENT {
        decimal amount
        string payment_method
        string stripe_payment_id
    }
    MESSPAYMENTREQUEST {
        decimal amount
        string payment_method
        string transaction_id
        string status
        int milestone_days
    }
```

`MessMenu` is not related to students: attendance picks its price by matching `(date, meal_time)`.

### 6.3 Communication, visitors and discipline

```mermaid
erDiagram
    ADMIN ||--o{ NOTICEBOARD : publishes
    ADMIN ||--o{ COMPLAINT : assigned
    STUDENT ||--o{ COMPLAINT : files
    STUDENT ||--o{ VISITOR : invites
    STUDENT ||--o{ VISITORREQUEST : submits
    VISITOR ||--o{ VISITORREQUEST : subject_of
    USER ||--o{ SHOWCASENOTICE : created_by
    SHOWCASENOTICE ||--o{ STUDENTSHOWCASENOTICE : delivered_as
    STUDENT ||--o{ STUDENTSHOWCASENOTICE : receives
    USER ||--o| PROFILE : has
    USER ||--o| ADMINROLE : unused

    NOTICEBOARD {
        int Notice_ID PK
        string Title
        text Content
        datetime Expiry_Date
        bool Is_Active
    }
    COMPLAINT {
        int Complaint_ID PK
        string Complaint_Type
        text Complaint_Description
        bool is_read
    }
    VISITORREQUEST {
        string status
        datetime time_in
        datetime time_out
        bool is_read
    }
    SHOWCASENOTICE {
        string notice_type
        decimal fine_amount
        date due_date
        bool resolved
    }
    STUDENTSHOWCASENOTICE {
        bool read
        datetime read_date
        bool paid
    }
```

### 6.4 Notes on specific models

| Model | Notes |
|:--|:--|
| `Hostel` | `save()` raises `ValidationError` when `No_Of_Students < 300` or when `No_Of_Rooms` ≠ the sum of the ten per-type counts. Helper methods `total_rooms()` and `total_price()`. |
| `Room` | `Room_No` is **globally unique** (not per hostel). `remaining_capacity` = `Capacity − Students_Alloted`. `Price` falls back to the room type's price when the room is created by the UI. |
| `Student` | Holds the fee snapshot (`room_price`, `total_fee`, `total_paid_amount`, `paid_installment_count`, `fee_status`) and the methods `get_per_semester_fee()`, `calculate_remaining_fee()`, `update_fee_status()`. |
| `Payment` | One row per semester installment. `save()` fills `Voucher_No = STRIPE-<reg>-<installment>` and `Payment_Date` for PAID rows, then recomputes the student's totals (`update_student_payment_info`). |
| `StripePayment` | Tracks an online attempt (`PENDING → COMPLETED / FAILED / REFUNDED`); `complete_payment()` marks the next UNPAID installment paid (or creates one). |
| `MessMembership` | State is spread over `approved`, `is_active`, `status`; `fingerprint` is declared **twice** in the class body (the second declaration wins). |
| `Fingerprint` | Raw template bytes (`BinaryField`) — one per student. |
| `MessAttendance` | `save()` copies the menu price for `(date, meal_time)` into `price_charged`, then calls `check_attendance_milestone()`. |
| `MessBill` | `amount_paid()`, `remaining_due()`, `amount_due()` are **methods**. No view creates bills (see §9 C19). |
| `AdminRole`, `MessFee`, `MessRequest`, `Profile` | Defined but barely used: `AdminRole` and `MessFee` are never read by views; `MessRequest` is only counted for the dashboard; `Profile` is created lazily in `add_notice`. |
| `FeeReminder` | Intended log for bulk reminders; the view constructs it with different field names (§9 C4). |

The schema has evolved through **97 migrations** (a good deal of add/remove churn around `Admin`, `PaymentRequest` and
`StripePayment`). Always run `python manage.py makemigrations --check --dry-run` after pulling changes; several view
references suggest the models and migration history have drifted (see §9 C2).

---

## 7. Business rules

### 7.1 Hostels and rooms

- A hostel needs **≥ 300** students of capacity and its `No_Of_Rooms` must equal the sum of the per-type room counts.
- Room types are 1- to 10-seater; the capacity of a room equals the seater count. Default per-semester prices used
  when nothing else is configured: **1-seater 12000, 2 → 10000, 3 → 9000, 4 → 8000, 5 → 7500, 6 → 7000,
  7 → 6500, 8 → 6000, 9 → 5500, 10 → 5000**; fallback 5000.
- `add_hostel` creates the rooms immediately: room number `"<floor><sequence:02d>"` (e.g. `101`, `102`, …), **20 rooms
  per floor**, location `"<Hostel name>, Floor n"`, `Price` from the form. Types that do not exist in `RoomType` are skipped.
- `view_hostel_rooms?generate_rooms=true` can generate rooms for a hostel that has none (sequential numbers, floors
  assigned by type: 1–2-seater → 1, 3–4 → 2, 5–6 → 3, 7–8 → 4, 9–10 → 5).
- `Students_Alloted` is incremented when a student is added and decremented when deleted; `view_hostel_rooms` re-syncs it
  from the actual student count.

### 7.2 Hostel fees

- **Per-semester fee** = `Student.room_price` if > 0, else the room's `Price`, else the room type's price, else the
  default table above, else 5000.
- **Total fee** = per-semester fee × **8** semesters (4 years × Fall/Spring).
- When a student is created, eight `Payment` rows are generated: `Fee_Type` = `Fall-<Y>`, `Spring-<Y+1>`,
  `Fall-<Y+1>`, … ; `Receipt_Number` = `<RegNo>-<n>`; status `UNPAID`.
- **Fee status:** `NOT_PAID` if nothing paid; `PARTIALLY_PAID` if `0 < paid < total`; `FULLY_PAID` if `paid ≥ total`.
- Online payment amount must be `> 0` and `≤ remaining fee`; the suggested amount is
  `min(per-semester fee, remaining fee)`.
- `complete_payment()` assigns the amount to the **next UNPAID installment** (or creates a new installment row) and marks it
  PAID with mode `ONLINE`.

### 7.3 Mess

- Memberships: `Pending → Approved (approved ∧ active) ⇄ Inactive`; `Pending → Rejected → Pending (re-apply)`.
  Applying requires a start date today or later, an end date after the start date, and a **fingerprint scan**.
- Meals: `BF` Breakfast, `LN` Lunch, `ET` Evening Tea/Squash, `DN` Dinner. A student can mark each meal **once per
  day**, and only with an approved *and* active membership.
- A meal's charge is the price of the matching `MessMenu` row for that day (0 if none exists).
- **Payment-request eligibility:** at least **5 distinct days with attendance in the last 30 days**.
- Allowed payment methods in the request form: Cash, Bank Transfer, UPI, Other; optional screenshot (PDF/JPG/PNG).
- On **approval** the amount is applied to the student's unpaid `MessBill`s oldest-first (one `MessPayment` per bill);
  any surplus is stored as a credit attached to the oldest bill.

### 7.4 Other

- **Notices:** dashboard shows active, non-expired notices (latest 5); students see every `Is_Active` notice.
- **Complaints:** assigned to `Admin.objects.first()`; opening the admin list marks all as read.
- **Visitors:** a `Visitor` and a `VisitorRequest` are created together; statuses `PENDING / APPROVED / REJECTED`.
- **Showcase notices:** types noise / fine / damage / conduct / other; recipients are many-to-many; viewing as a student sets
  `read` and `read_date`.
- **Student photos** are re-encoded to JPEG, max 200×200, when an admin adds a student (`add_student`); `edit_student` stores the upload as-is.

---

## 8. Data flows and integrations

### 8.1 Hostel-fee payment (Stripe Checkout)

```mermaid
sequenceDiagram
    actor S as Student
    participant D as Django (add_payment)
    participant ST as Stripe Checkout
    participant DB as Database

    S->>D: POST /hostel/add-payment/ (amount)
    D->>D: validate amount is above 0 and not above remaining fee
    D->>ST: checkout.Session.create(metadata: student, next installment)
    D->>DB: INSERT StripePayment (PENDING)
    D-->>S: 302 redirect to Stripe
    S->>ST: pay by card
    ST-->>S: redirect to /hostel/stripe-success/?session_id=...
    S->>D: GET stripe_success
    D->>ST: checkout.Session.retrieve(session_id)
    D->>DB: find StripePayment, complete_payment()
    DB-->>D: Payment PAID, student totals and status updated
    D-->>S: success page with receipt number
    ST->>D: POST /hostel/stripe-webhook/ (checkout.session.completed)
    D->>DB: complete payment if still PENDING (idempotent guard)
```

Matching a Stripe session to a `StripePayment` is done by `payment_intent` id first, then by `student_id` metadata
with the newest `PENDING` row. The webhook uses the same fallbacks and verifies `Stripe-Signature` with
`STRIPE_WEBHOOK_SECRET`.

### 8.2 Mess application, approval and attendance

```mermaid
stateDiagram-v2
    [*] --> Pending : student applies with fingerprint
    Pending --> Approved : admin approves
    Pending --> Rejected : admin rejects
    Rejected --> Pending : student re-applies
    Approved --> Inactive : admin deactivates
    Inactive --> Approved : admin activates
    Inactive --> Pending : student re-applies
```

```mermaid
sequenceDiagram
    actor S as Student
    actor A as Admin
    participant D as Django
    participant F as Flask fingerprint service
    participant R as Reader

    S->>D: GET apply-mess
    S->>F: capture fingerprint (browser or API)
    F->>R: read finger
    R-->>F: template
    F-->>S: base64 template
    S->>D: POST apply-mess (dates, department, fingerprint_data)
    D->>D: store Fingerprint, MessMembership = Pending
    A->>D: POST mess-request (approve)
    S->>D: POST mess/attendance (tick meals)
    D->>D: MessAttendance.price_charged from MessMenu
    S->>D: POST payment-request (after 5 attendance days)
    A->>D: POST process payment request (approve or reject)
```

### 8.3 Fingerprint subsystem

- **Flask service** (`hostel/fingerprint_service.py`, listens on `127.0.0.1:5000`, CORS enabled): `GET /status`,
  `GET /capture`, `POST /verify`, `POST /stop`, `GET /mock/capture`, `GET /test`. Without the DigitalPersona SDK it reports
  `sdk_available: false`; the `/mock/capture` route returns a fake template so the UI can be demonstrated.
- **Django side:** `views.py` defines `check_flask_service_status`, `capture_fingerprint_api` and `verify_fingerprint_api`
  that proxy to the service, **but these are not routed** in `urls.py` (the intended patterns are left in a docstring).
- **Staff attendance** (`fingerprint_attendance`) `import digitalpersona`, calls `Device().capture()` and then
  `digitalpersona.verify(...)` against every stored template. The bundled `hostel/digitalpersona.py` is a mock that has
  no `verify()` and, under Python 3, is not importable as a top-level module from the view.

### 8.4 Other flows

| Flow | Summary |
|:--|:--|
| **Student registration & allocation** | Student self-registers (or admin adds the student) → admin assigns hostel and room (*Edit student*) → eight fee rows exist. |
| **Complaint** | Student submits type + description → stored with `Admin.objects.first()` → admin list shows an unread badge until opened. |
| **Visitor** | Student submits request → admin approves/rejects → student sees status in history. |
| **Disciplinary notice** | Admin creates notice + selects students → `StudentShowcaseNotice` rows → students see unread badge, opening marks as read. |
| **Bulk fee reminder** | Admin selects students with unpaid/partial fees → templated e-mail (`{name}`, `{total_fee}`, `{paid_amount}`, `{due_amount}`) via `send_mail`; requires SMTP settings. |

---

## 9. Known issues & technical debt

Findings from static review. **None of them were changed** (the brief was documentation only). Severity: 🔴 high,
🟠 medium, 🟡 low. Fix the 🔴 items before any real deployment.

### Security

| ID | Sev. | Finding |
|:--|:--|:--|
| S1 | 🔴 | `settings.py` contains fallback values for Stripe test keys and for `SECRET_KEY`. Rotate the Stripe keys, remove defaults, require env vars. |
| S2 | 🔴 | `.gitignore` ends with `.env"# PowerPoint temporary files"` (one broken line), so `.env` is **not** ignored; it also contains a bare `*.` pattern. Rewrite the file. |
| S3 | 🔴 | `db.sqlite3` and `media/` (student photos, transcripts, certificates, payment proofs) are in the working tree. Do not publish; purge from git history if already pushed. |
| S4 | 🔴 | Missing authorization (§5). Several destructive/administrative views have **no decorator** (`delete_hostel` deletes on any HTTP method, including GET; `delete_room`, `delete_student`, `add_hostel`, `edit_hostel`, `update_visitor_request`), and many more require login only. Add a staff check (a decorator or mixin) to every admin view and require `POST` for deletes. |
| S5 | 🔴 | Public self-registration allows choosing *admin*. That path stores the **raw password** in `Admin.Password`. Disable it and delete the column's usage. |
| S6 | 🟠 | `DEBUG=True`, `ALLOWED_HOSTS=[]`, insecure session cookie flag, no CSRF/HSTS/SSL settings. |
| S7 | 🟠 | Fingerprint templates are stored unencrypted; the service listens without authentication; `verify_fingerprint_api` is `@csrf_exempt`. |
| S8 | 🟠 | `STRIPE_WEBHOOK_SECRET` defaults to a placeholder; the webhook is also the only server-side confirmation if the browser never returns to the success URL. |
| S9 | 🟡 | `list_complaints` / `view_complaint` / `fee_management` expose other students' data to any signed-in student. |

### Correctness (static review; confirm by running)

| ID | Sev. | Finding |
|:--|:--|:--|
| C1 | 🟠 | **Duplicate definitions.** `stripe_success`, `stripe_cancel`, `stripe_webhook` are defined twice (mess variant, then hostel variant — the later one wins), `enroll_fingerprint` three times, `admin_payment_requests` and `is_admin` twice. The mess Stripe flow is effectively overridden. |
| C2 | 🔴 | **Views reference fields that are not on the models:** `StripePayment.payment_type` and `.stripe_session_id` (used by `create_stripe_checkout_session`); `MessBill.paid_amount`, `.payment`, `.payment_date`, and `bill.amount_due` used as a value though it is a method. Check with `makemigrations --check`. |
| C3 | 🟠 | `search_students` filters on `first_name`, `last_name`, `registration_number` and returns `student.id`; the model uses `F_Name`, `L_Name`, `Registration_Number`, `Student_ID` → `FieldError`. |
| C4 | 🟠 | `export_students_csv`, `export_students_pdf` and `bulk_fee_reminder` use `student.total_fee_amount` (column removed in migration `0005`) → `AttributeError`. `bulk_fee_reminder` also builds `FeeReminder(message=…, sent_by=…)` (model fields differ), renders a template that is not in the repository (`student_management/bulk_fee_reminder.html`) and needs e-mail settings. |
| C5 | 🟠 | Unresolvable references: URL names `add_mess_payment`, `mess_apply`, `home`; templates `assign_hostel.html`, `confirm_delete.html`, root-level `delete_room_confirmation.html`, `delete_notice_confirmation.html`, `add_notice.html`; `redirect('notice_complaint_management/list_of_notices')`. |
| C6 | 🟠 | Fingerprint proxy views (`check_flask_service_status`, `capture_fingerprint_api`, `verify_fingerprint_api`) are not routed. |
| C7 | 🟠 | `fingerprint_attendance`: top-level `import digitalpersona` is not satisfied by `hostel/digitalpersona.py`, the mock lacks `verify()`, and matching loops over every stored template. Biometric attendance is therefore a prototype. |
| C8 | 🟠 | `edit_student` increments `Students_Alloted` on the (new) room **on every save**, even if the room did not change. |
| C9 | 🟡 | `MessAttendance.check_attendance_milestone` and its Stripe helpers use `student.reg_no`, `.email`, `.id`, `.stripe_customer_id` and `MessPaymentRequest.request_note` (renamed `admin_note` in migration `0094`). The block is only reached when unpaid `MessBill`s exist, so it is latent. |
| C10 | 🟡 | `MessRequest.__str__` uses `student.full_name` (does not exist). |
| C11 | 🟠 | `request_visitor` stores `status="Pending"` while the model, filters and dashboard counters use `PENDING`; new requests are missed by the "pending visitor requests" badge. |
| C12 | 🟠 | `edit_hostel` assigns the non-existent `Single_Seater_Rooms` and sets numeric fields from strings; `Hostel.save()` validation will usually reject the result. |
| C13 | 🔴 | `std_profile` computes `today.replace(day=1, month=today.month + 1)` → **`ValueError` every December** (month 13). `student_dashboard` handles December correctly. |
| C14 | 🟠 | A self-registered student gets `fee_status="Unpaid"` (not one of the choices), no hostel/room, and **no fee rows**; `std_profile` then redirects to `assign_hostel` (template missing). An admin must complete the allocation first. A self-registered *admin* stores the full name in `Admin.Name`, but login looks up the **username**. |
| C15 | 🟡 | Currency inconsistency: Stripe sessions use `inr`, the UI prints `Rs`/`Pkr`/`₹`. |
| C16 | 🟡 | `mess_account_book` uses hard-coded rates (breakfast 200, lunch 300, dinner 300, tea 0) instead of `price_charged`; `mess_bill` uses `price_charged`. The two screens can disagree. |
| C17 | 🟡 | "Today's menu" on dashboards filters by **weekday** (`MessMenu.day`) and takes `.first()`, not by calendar date. |
| C18 | 🟡 | `MessMembership.fingerprint` is declared twice; the first declaration (with `related_name='membership'`) is silently replaced. |
| C19 | 🟠 | No view creates `MessBill` rows (only Django admin and the unused, broken `generate_daily_bill`). Payment-request approval iterates unpaid bills, so with no bills nothing is recorded as paid. |
| C20 | 🟡 | `fee_management` calls `calculate_remaining_fee()` and `Payment.update_student_fee_status()` for every student on each page view (read requests that write). |
| C21 | 🟡 | `Student.update_fee_status`, `calculate_remaining_fee` and `Payment.update_student_payment_info` all implement the same rule; consolidate. |

### Configuration, dependencies and documentation

| ID | Sev. | Finding |
|:--|:--|:--|
| D1 | 🟠 | `requirments.txt` omits `python-dotenv`, `django-crispy-forms`, `crispy-bootstrap4`, `django-select2`, `requests`, and `flask`/`flask-cors` (fingerprint service). It lists `python-decimal` (unnecessary — `decimal` is stdlib) and `digitalpersona==2.0.0` (unverified). The repo name has a typo (`requirments`). |
| D2 | 🟠 | Django 4.1.7 reached end of life (Dec 2023) and officially supports Python 3.8–3.11; Stripe SDK 2.56.0 is very old (the code relies on `stripe.error.*`). |
| D3 | 🟡 | The root `README.md` claims PostgreSQL, `requirements.txt`, `LICENSE`, `.env.example`, `docs/*.md`, `tests/`, `scripts/`, `.github/` and "50+ REST endpoints"; none of these exist (the project has no REST API, no Dockerfile). |
| D4 | 🟡 | Media is served with `static()` in `urls.py`, which does nothing when `DEBUG=False`; production needs web-server rules. |
| D5 | 🟡 | `staticfiles/` (generated) and duplicated modules (`hostel/custom_filters.py` vs `templatetags/custom_filters.py`, two `project_dir*.txt` files) are in the repo; `views.py` mixes imports mid-file and ends with unreachable code blocks after `return` statements. |

### Suggested order of work

1. Rotate and remove committed secrets; fix `.gitignore`; take `db.sqlite3` and `media/` out of version control (S1–S3).
2. Put role checks on every admin view; make deletes `POST`-only; disable public admin registration (S4, S5).
3. Fix the December crash in `std_profile` (C13) and the model/view field mismatches (C2, C3, C4).
4. Remove duplicate view definitions, wire up or delete the fingerprint proxies (C1, C6, C7).
5. Complete `requirements.txt`, pin versions, and upgrade Django/Stripe (D1, D2).
6. Add tests (`hostel/tests.py` is the Django default stub location) for fee calculation, allocation counters and payment completion.

---

## 10. URL and endpoint summary

All application routes are under `/hostel/` unless stated. Full details, parameters and response formats are in
[API_REFERENCE.md](API_REFERENCE.md).

| Group | Representative routes |
|:--|:--|
| Auth | `login/`, `logout/`, `register/` |
| Dashboards & profile | `dashboard/`, `student/dashboard/`, `student/profile/` |
| Hostels | `hostels/`, `hostels/add/`, `hostels/edit/<id>/`, `hostels/delete/<id>/`, `hostels/<id>/rooms/` |
| Rooms | `rooms/`, `rooms/add/`, `rooms/edit/<id>/`, `rooms/delete/<id>/` |
| Students | `students/`, `students/add/`, `students/edit/<id>/`, `students/delete/<id>/`, `student/<id>/`, `students/export/csv/`, `students/export/pdf/`, `bulk_fee_reminder/` |
| Fees & Stripe | `add-payment/`, `account-book/`, `account-book/<student_id>/`, `fee-management/`, `stripe-success/`, `stripe-cancel/`, `stripe-webhook/` |
| Mess | `apply-mess/`, `mess-status/`, `mess/attendance/`, `mess-menu/`, `add-mess-menu/`, `mess/bill/`, `payment-request/`, `admin/mess-management/`, `admin/payment-requests/` … |
| Fingerprint | `fingerprint/enroll/`, `fingerprint/attendance/`, `fingerprint/status/` |
| Notices & complaints | `admin/notices/`, `notices/`, `submit_complaint/`, `complaints/` |
| Visitors | `request_visitor/`, `visitor_requests/`, `student/request_history/`, `admin/manage_visitor_requests/` |
| Disciplinary notices | `admin/showcase-notices/…`, `student/showcase-notices/…` |
| Outside the app | `/admin-panal/` (Django admin), `/select2/…`, `/media/…` (DEBUG only) |
