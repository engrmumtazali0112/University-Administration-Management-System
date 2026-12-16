# API Reference

This page lists every route the University Administration Management System exposes: what it does, who can call it, which
HTTP methods it accepts, the form fields or query parameters it reads, and what it returns.

> **The project has no REST API.** It is a server-rendered Django application: almost every route returns an HTML
> page or a redirect, and data is submitted with classic `application/x-www-form-urlencoded` or
> `multipart/form-data` forms protected by Django's CSRF token. The only machine-readable endpoints are a student
> search (JSON), CSV/PDF exports, the Stripe webhook and the companion Flask fingerprint service. They are documented
> in sections [5](#5-json-file-and-webhook-endpoints) and [6](#6-flask-fingerprint-service-port-5000).
>
> Source of truth: `hostel_management_system/urls.py`, `hostel/urls.py`, `hostel/views.py`,
> `hostel/fingerprint_service.py`. Everything below was read from the code, not executed.

## Contents

1. [Conventions](#1-conventions)
2. [Authentication and sessions](#2-authentication-and-sessions)
3. [Common status codes](#3-common-status-codes)
4. [HTML routes by module](#4-html-routes-by-module)
   - [4.1 Authentication](#41-authentication)
   - [4.2 Dashboards and profile](#42-dashboards-and-profile)
   - [4.3 Hostels](#43-hostels)
   - [4.4 Rooms](#44-rooms)
   - [4.5 Students](#45-students)
   - [4.6 Hostel fees and Stripe](#46-hostel-fees-and-stripe)
   - [4.7 Mess: membership, menu, attendance](#47-mess-membership-menu-attendance)
   - [4.8 Mess: billing and payment requests](#48-mess-billing-and-payment-requests)
   - [4.9 Fingerprint](#49-fingerprint)
   - [4.10 Notice board](#410-notice-board)
   - [4.11 Complaints](#411-complaints)
   - [4.12 Visitors](#412-visitors)
   - [4.13 Disciplinary (showcase) notices](#413-disciplinary-showcase-notices)
   - [4.14 Routes outside the app](#414-routes-outside-the-app)
5. [JSON, file and webhook endpoints](#5-json-file-and-webhook-endpoints)
6. [Flask fingerprint service (port 5000)](#6-flask-fingerprint-service-port-5000)
7. [Enumerations](#7-enumerations)
8. [Known API defects](#8-known-api-defects)

---

## 1. Conventions

| Item | Meaning |
|:--|:--|
| **Base URL** | `http://127.0.0.1:8000` in development. All application routes start with `/hostel/`. |
| **Path parameters** | `<int:name>` in Django syntax, e.g. `/hostel/students/edit/<student_id>/`. |
| **Access** | `Public` = no check · `Login` = `@login_required` only (any signed-in user) · `Student` = the view reads `request.user.student` · `Staff` = `is_staff` check (decorator or inline) · `Webhook` = Stripe signature. |
| **⚠** | The route works differently from what its name suggests, or is broken. See [section 8](#8-known-api-defects) and [ARCHITECTURE.md §9](ARCHITECTURE.md#9-known-issues--technical-debt). |
| **Form posts** | Every `POST` from a browser must include `csrfmiddlewaretoken` (except the webhook). |
| **Feedback** | Success and error messages are delivered through `django.contrib.messages` and shown on the next page, not in a response body. |

---

## 2. Authentication and sessions

| Aspect | Behaviour |
|:--|:--|
| Mechanism | Django session cookie (`sessionid`), created by `POST /hostel/login/`. |
| Lifetime | `SESSION_COOKIE_AGE = 86400` (1 day). `SESSION_COOKIE_SECURE = False`. |
| Role check at login | `login_type=admin` requires an `Admin` row whose `Name` equals the username; otherwise a `Student` linked to the user is required. |
| Unauthenticated access to a `@login_required` view | `302` to `settings.LOGIN_URL`. ⚠ `LOGIN_URL` is **not set**, so Django uses `/accounts/login/`, which does not exist and gives `404`. Set `LOGIN_URL = 'login'` in `settings.py` to fix it. |
| Non-staff access to a `@staff_member_required` view | `302` to the Django admin login (`/admin-panal/login/?next=…`). |
| Non-staff access to a `@user_passes_test(is_staff)` view | `302` to `LOGIN_URL` (same 404 problem as above). |
| Logout | `GET /hostel/logout/` ends the session and redirects to the login page. |

---

## 3. Common status codes

| Code | When it happens |
|:--|:--|
| `200 OK` | An HTML page was rendered, or a JSON/CSV/PDF body was returned. |
| `302 Found` | Normal outcome after a successful form `POST` (Post/Redirect/Get), after login/logout, when access is refused (with a flash message), and when redirecting to Stripe Checkout. |
| `400 Bad Request` | Stripe webhook with an invalid payload or signature. |
| `403 Forbidden` | Missing or invalid CSRF token on a `POST`. |
| `404 Not Found` | `get_object_or_404` did not find the hostel/room/student/notice/request id; or the `LOGIN_URL` issue in section 2. |
| `405 Method Not Allowed` | Only for the unrouted fingerprint proxy views that use `@require_http_methods`. Other views ignore the method and simply render the page on `GET`. |
| `500 Internal Server Error` | Uncaught exceptions. With `DEBUG=True` you get Django's debug page. See [section 8](#8-known-api-defects) for routes known to raise. |

---

## 4. HTML routes by module

All paths below are relative to `/hostel/`.

### 4.1 Authentication

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `login/` | `login` | Public | — | Login page (Admin / Student tabs). |
| POST | `login/` | `login` | Public | `username`, `password`, `login_type` (`admin` or anything else for student) | `302` → `dashboard` (admin) or `student_dashboard` (student). Wrong credentials or wrong role: page re-rendered with an error message. |
| GET | `register/` | `register` | Public | — | Registration form. |
| POST | `register/` | `register` | Public | `name`, `email`, `username`, `password`, `confirm_password`, `registration_type` (`user` or `admin`); student fields `registration_number` (required for students, unique), `department`, `contact_info`, `father_name`, `address`; file `profile_picture` (multipart) | Creates a `User` plus a `Student` (or an `Admin` row ⚠). `302` → `login`. Validation errors are shown as messages. |
| GET | `logout/` | `logout` | Public | — | `302` → `login`. |

### 4.2 Dashboards and profile

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `dashboard/` | `dashboard` | Login ⚠ | — | Admin dashboard: counts of students, payments, rooms, complaints, notices, visitors, mess members; latest 5 active notices; today's menu. |
| GET | `student/dashboard/` | `student_dashboard` | Student | — | Fee progress, mess dues for the month, notices, today's menu, unread disciplinary notices. Non-students are redirected. |
| GET | `student/profile/` | `std_profile` | Student | — | Profile, room/hostel, fee and mess summary. ⚠ Raises `ValueError` in December (see section 8). |

### 4.3 Hostels

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `hostels/` | `list_hostels` | Public ⚠ | `page` | Paginated hostel list. |
| GET | `hostels/add/` | `add_hostel` | Public ⚠ | — | Hostel form. |
| POST | `hostels/add/` | `add_hostel` | Public ⚠ | `hostel_name`, `no_of_rooms`, `no_of_students` (≥ 300), and for each of `one_seater` … `ten_seater` a room count and a `<type>_price` | Creates the hostel and generates its rooms (20 per floor, numbers `<floor><nn>`). `302` → `list_hostels`. Validation: room counts must add up to `no_of_rooms`. |
| GET/POST | `hostels/edit/<hostel_id>/` | `edit_hostel` | Public ⚠ | `hostel_name`, `no_of_rooms`, `no_of_students`, `single_seater`, `two_seater`, `three_seater`, `six_seater` | Updates the hostel. ⚠ Uses field names that do not match the model (section 8). |
| ANY | `hostels/delete/<hostel_id>/` | `delete_hostel` | Public ⚠ | — | **Deletes immediately on any method, including GET.** `302` → `list_hostels`. |
| GET | `hostels/<hostel_id>/rooms/` | `view_hostel_rooms` | Public ⚠ | `search`, `room_type`, `generate_rooms=true` | Rooms of a hostel with occupancy. `generate_rooms=true` creates rooms for a hostel that has none. Re-syncs `Students_Alloted` from real counts. |
| GET | `assign_hostel/` | `assign_hostel` | Public | — | ⚠ Renders `assign_hostel.html`, which does not exist → `TemplateDoesNotExist`. |

### 4.4 Rooms

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `rooms/` | `list_rooms` | Public ⚠ | `search` | All rooms with hostel, type, capacity, occupancy. |
| GET | `rooms/add/` | `add_room` | Login ⚠ | `hostel` (pre-select a hostel) | Room form. |
| POST | `rooms/add/` | `add_room` | Login ⚠ | `hostel_id`, `room_no` (globally unique), `room_type`, `floor_no`, `location` | Creates the room; capacity and price come from the room type. `302` → `list_rooms`. |
| GET/POST | `rooms/edit/<room_id>/` | `edit_room` | Login ⚠ | `room_no`, `room_type`, `floor_no`, `location`, `students_alloted` | Updates the room. |
| GET/POST | `rooms/delete/<room_id>/` | `delete_room` | Public ⚠ | — | GET renders a confirmation template ⚠ (path not found); POST deletes and redirects. |

### 4.5 Students

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `students/` | `list_students` | Login ⚠ | `search`, `department`, `hostel`, `fee_status`, `sort`, `direction`, `page` | Paginated, filterable, sortable student list. |
| GET | `students/add/` | `add_student` | Login ⚠ | — | Student form with hostels and available rooms. |
| POST | `students/add/` | `add_student` | Login ⚠ | `first_name`, `last_name`, `father_name`, `registration_number`, `email`, `password`, `department`, `contact_info`, `address`, `hostel_id`, `room_id`, `initial_payment`; file `profile_picture` | Creates the `User` and `Student`, compresses the photo to 200×200 JPEG, increments room occupancy and creates **8 semester `Payment` rows**. `302` → `list_students`. |
| GET | `student/<student_id>/` | `view_student` | Login ⚠ | — | Student detail page. |
| GET/POST | `students/edit/<student_id>/` | `edit_student` | Login ⚠ | Same fields as add (no password) plus `fee_status`; file `profile_picture` | Updates the student and the room allocation. ⚠ Increments occupancy on every save. |
| GET/POST | `students/delete/<student_id>/` | `delete_student` | Public ⚠ | — | GET renders `confirm_delete.html` ⚠ (missing); POST deletes the student and decrements occupancy. |
| GET | `students/export/csv/` | `export_students_csv` | Login ⚠ | `search`, `department`, `hostel`, `fee_status` | CSV download, see [section 5](#5-json-file-and-webhook-endpoints). |
| GET | `students/export/pdf/` | `export_students_pdf` | Login ⚠ | same | PDF download (ReportLab). |
| GET/POST | `bulk_fee_reminder/` | `bulk_fee_reminder` | Login ⚠ | `selected_students` (multiple), `reminder_subject`, `reminder_message` (placeholders `{name}`, `{total_fee}`, `{paid_amount}`, `{due_amount}`) | Sends e-mails with `send_mail`. ⚠ Template missing, uses a removed field; needs SMTP settings. |

### 4.6 Hostel fees and Stripe

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `account-book/` | `account_book` | Login | — | The signed-in student's 8 installments, paid/remaining totals, Stripe history. |
| GET | `account-book/<student_id>/` | `account_book_with_id` | Staff (inline) | — | Same page for any student. |
| GET | `fee-management/` | `fee_management` | Login ⚠ | `search`, `sort` | Collection summary for every student. ⚠ Recomputes and saves fee status on each request. |
| GET | `add-payment/` | `add_payment` | Student | — | Payment form showing remaining fee, per-semester fee, suggested amount and next semester. Redirects to `account_book` if everything is paid. |
| POST | `add-payment/` | `add_payment` | Student | `amount` (decimal, `0 < amount ≤ remaining fee`) | Creates a Stripe Checkout Session (`currency=inr`, metadata `student_id`, `registration_number`, `next_unpaid_id`, `next_semester`) and a `StripePayment` row in `PENDING`. `302` → Stripe-hosted checkout page. |
| GET | `stripe-success/` | `stripe_success` | Login | `session_id` (filled in by Stripe) | Retrieves the session, finds the `StripePayment` and calls `complete_payment()`, which marks the next unpaid installment `PAID` (mode `ONLINE`). Renders `payment_management/success.html` with the receipt number. |
| GET | `stripe-cancel/` | `stripe_cancel` | Login | — | Flash message, `302` → `add_payment`. |
| POST | `stripe-webhook/` | `stripe_webhook` | Webhook | Stripe event JSON + `Stripe-Signature` header | See [section 5](#5-json-file-and-webhook-endpoints). |
| POST | `hostel/mess/stripe/checkout-session/` | `create_stripe_checkout_session` | Student | `amount`, `payment_type` (default `MESS`) | Intended to start a mess payment on Stripe. ⚠ Uses model fields that do not exist and redirects to an unknown URL name; effectively broken. Note the doubled path: the full URL is `/hostel/hostel/mess/stripe/checkout-session/`. |

### 4.7 Mess: membership, menu, attendance

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `apply-mess/` | `apply_for_mess` | Student | — | Application form with fingerprint capture widget (talks to the Flask service from the browser). |
| POST | `apply-mess/` | `apply_for_mess` | Student | `start_date` (≥ today), `end_date` (> start), `department`, `fingerprint_data` (base64 template, required) | Stores the `Fingerprint` and a `MessMembership` with status `Pending` (re-applying resets a rejected/inactive one). `302` → `mess_status`. |
| GET | `mess-status/` | `mess_status` | Student | — | Status page (approved/active, inactive, rejected, pending). Redirects to `apply_for_mess` if no application. |
| GET | `mess-menu/` and `view-mess-menu/` | `mess_menu`, `view_mess_menu` | Login | `year`, `month`, `week` | Weekly menu with meal prices. Both URLs point to the same view. |
| GET/POST | `add-mess-menu/` | `add_mess_menu` | Staff | `date`, `meal_time` (`BF`/`LN`/`ET`/`DN`), `dish_name`, `price` | Adds one menu item. |
| POST | `add-multiple-menu-items/` | `add_multiple_menu_items` | Staff | `start_date`, `end_date`, `days` (multiple weekday names), `meal_time`, `dish_name`, `price` | Adds the same item on every selected weekday in the range. |
| GET/POST | `mess/attendance/` | `mess_attendance` | Student (approved + active member) | GET: `date_search`, `meal_search`. POST: one checkbox per meal, `is_present_BF`, `is_present_LN`, `is_present_ET`, `is_present_DN` | Marks each meal once per day; `price_charged` is copied from the matching menu item. Shows history. |
| GET/POST | `mark-attendance/` | `mark_attendance` | Student | same checkboxes | Older variant of the same flow. ⚠ Redirects to the unknown URL name `mess_apply` for non-members. |
| GET/POST | `admin/mess-management/` | `admin_mess_management` | Staff | `request_id`, `action` (`activate` / `deactivate`) | Lists active, inactive, rejected and pending memberships. |
| GET/POST | `mess-request/` | `mess_request` | Staff | `request_id`, `action` (`approve` / `reject` / `activate` / `deactivate`) | Pending applications and decisions. |
| GET/POST | `mess/admin/inactive/` | `inactive_memberships` | Staff | `request_id`, `action` | Inactive memberships with re-activate action. |
| GET | `mess/admin/rejected/` | `rejected_applications` | Staff | — | Rejected applications. |
| GET | `mess-attendance/` | `manage_attendance` | Staff | `date`, `meal`, `student` | Attendance for all students with filters. |
| GET | `breakfast-attendance/`, `lunch-attendance/`, `tea-break-attendance/`, `dinner-attendance/` | `breakfast_attendance`, … | Staff | `date`, `student` | Attendance for one meal. |

### 4.8 Mess: billing and payment requests

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `mess/bill/` | `mess_bill` | Login (student) | — | Current month's meals and cost (from `price_charged`), approved payments, dues, eligibility for a payment request. |
| GET | `mess-account-book/` | `mess_account_book` | Login (student) | — | Monthly mess ledger. ⚠ Uses hard-coded meal rates, so totals can differ from `mess_bill`. |
| GET | `payment-request/` | `payment_request_form` | Student | — | Form, or `302` → `mess_bill` if the student has fewer than **5 distinct attendance days in the last 30**. |
| POST | `payment-request/` | `payment_request_form` | Student | `amount` (> 0), `payment_method` (`CASH`, `BANK_TRANSFER`, `UPI`, `OTHER`), `transaction_id` (optional); file `payment_screenshot` (optional) | Creates a `MessPaymentRequest` in `PENDING`, links all unpaid bills, stores `milestone_days`. `302` → `mess_bill`. |
| GET | `admin/payment-requests/` | `admin_payment_requests` | Staff | `status`, `search` | Requests list with filters and counters. |
| GET | `admin/payment-requests/details/<request_id>/` | `payment_request_details` | Staff (`is_admin`) | — | Request detail, including the screenshot. |
| GET | `admin/payment-requests/<request_id>/` | `process_payment_request` | Staff | — | Decision page. |
| POST | `admin/payment-requests/<request_id>/` | `process_payment_request` | Staff | `action` (`approve` / `reject`), `admin_note` | Approve: status `APPROVED`, amount applied to unpaid `MessBill`s oldest first (one `MessPayment` per bill, surplus stored as credit). Reject: status `REJECTED`. `302` → `admin_payment_requests`. |
| GET | `student/mess-payment-details/<student_id>/` | `student_mess_payment_details` | Login ⚠ | — | A student's mess payments and requests. |

### 4.9 Fingerprint

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET/POST | `enroll-fingerprint/` and `fingerprint/enroll/` | `enroll_fingerprint` | Student with an approved membership | `fingerprint_data` (base64) | Creates or replaces the student's `Fingerprint` and links it to the membership. `302` → `mess_status`. |
| GET/POST | `fingerprint/attendance/` | `fingerprint_attendance` | Staff | `meal_time` | Captures a finger on the server, matches it against every stored template and records attendance. ⚠ Prototype; see section 8. |
| GET | `fingerprint/status/` | `fingerprint_status` | Student | — | Whether a fingerprint is enrolled (and when) and whether the membership is active. |

### 4.10 Notice board

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `admin/notices/` | `list_of_notices` | Staff (inline) | — | All notices. |
| GET/POST | `admin/notice/add/` | `add_notice` | Staff (inline) | `title`, `content`, `expiry_date` (optional) | Creates an active notice. |
| GET | `admin/notice/<notice_id>/` | `view_notice` | Staff (inline) | — | Notice detail. |
| GET/POST | `admin/notice/<notice_id>/edit/` | `edit_notice` | Staff (inline) | `title`, `content`, `expiry_date` | Updates the notice. |
| GET/POST | `admin/notice/<notice_id>/delete/` | `delete_notice` | Staff (inline) | — | GET: confirmation ⚠ (template path not found). POST: deletes. |
| GET | `notices/` | `student_notices` | Login | — | Active notices for students. |
| GET | `notice/<notice_id>/` | `student_view_notice` | Login | — | Notice detail for students. |

### 4.11 Complaints

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET/POST | `submit_complaint/` | `submit_complaint` | Student | `complaint_type`, `complaint_description` | Creates a complaint assigned to the first `Admin` row. |
| GET | `complaints/` | `list_complaints` | Login ⚠ | — | All complaints; marks them all as read. |
| GET | `complaint/<complaint_id>/` | `view_complaint` | Login ⚠ | — | Complaint detail. |

### 4.12 Visitors

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET/POST | `request_visitor/` | `request_visitor` | Student | `visitor_name`, `contact_info`, `cnic`, `purpose_of_visit`, `time_in`, `time_out` (datetime-local) | Creates a `Visitor` and a `VisitorRequest`. ⚠ Saves status as `Pending` instead of `PENDING`. |
| GET | `visitor_requests/` | `visitor_requests` | Student | — | The student's requests. |
| GET | `student/request_history/` | `std_request_history` | Student | — | Full request history. |
| GET/POST | `admin/manage_visitor_requests/` | `admin_manage_visitor_requests` | Staff (inline) | `request_id`, `status` (`APPROVED` / `REJECTED` / `PENDING`) | All requests; updates a status; marks all as read. ⚠ Non-staff are redirected to the unknown URL name `home`. |
| GET/POST | `update-visitor-request/<id>/` | `update_visitor_request` | Public ⚠ | `status` | Updates one request's status. |

### 4.13 Disciplinary (showcase) notices

| Method | Path | Name | Access | Request | Response |
|:--|:--|:--|:--|:--|:--|
| GET | `admin/showcase-notices/` | `admin_showcase_notices` | Staff | — | All disciplinary notices. |
| GET/POST | `admin/showcase-notices/create/` | `create_showcase_notice` | Staff | `ShowcaseNoticeForm`: `title`, `description`, `notice_type`, `fine_amount`, `due_date`, `students` (multiple ids) | Creates the notice and one `StudentShowcaseNotice` per selected student. |
| GET | `admin/showcase-notices/<notice_id>/` | `view_showcase_notice` | Staff | — | Detail with recipients and read receipts. |
| GET/POST | `admin/showcase-notices/<notice_id>/edit/` | `edit_showcase_notice` | Staff | same form | Updates the notice and its recipients. |
| GET/POST | `admin/showcase-notices/<notice_id>/delete/` | `delete_showcase_notice` | Staff | — | Confirmation, then delete. |
| GET | `student/showcase-notices/` | `student_showcase_notices` | Student | — | The student's notices with unread markers. |
| GET | `student/showcase-notices/<notice_id>/` | `view_student_showcase_notice` | Student | — | Detail; sets `read=True` and `read_date`. |
| GET | `search/students/` | `search_students` | Public ⚠ | `q` | JSON, see [section 5](#5-json-file-and-webhook-endpoints). |

### 4.14 Routes outside the app

| Path | What |
|:--|:--|
| `/` | `302` → `/hostel/login/`. |
| `/admin-panal/` | Django admin site (spelling as in `urls.py`). |
| `/select2/…` | `django-select2` auto-complete endpoints. |
| `/media/<path>` | Uploaded files; served by Django only while `DEBUG=True`. |

---

## 5. JSON, file and webhook endpoints

### 5.1 `GET /hostel/search/students/?q=<text>`

Intended for the Select2 student picker on the disciplinary-notice form.

**Request**

| Parameter | Type | Rules |
|:--|:--|:--|
| `q` | string | Searched only when it has 2 or more characters. |

**Response `200 application/json`**

```json
{
  "students": [
    { "id": 12, "full_name": "Ali Khan", "registration_number": "21MDBCS124" }
  ]
}
```

⚠ The view filters on `first_name`, `last_name` and `registration_number`, but the model fields are `F_Name`,
`L_Name` and `Registration_Number`. Any query of 2+ characters therefore raises `FieldError` (`500`). A query
shorter than 2 characters returns `{"students": []}`.

### 5.2 `GET /hostel/students/export/csv/`

Returns `200 text/csv` with `Content-Disposition: attachment`. It accepts the same filters as the student list
(`search`, `department`, `hostel`, `fee_status`). ⚠ It reads `student.total_fee_amount`, a column removed in
migration `0005`, so it raises `AttributeError` once a student row is written.

### 5.3 `GET /hostel/students/export/pdf/`

Returns `200 application/pdf` (ReportLab table, landscape A4) with the same filters. ⚠ Same `total_fee_amount`
problem as the CSV export.

### 5.4 `POST /hostel/stripe-webhook/`

| Item | Value |
|:--|:--|
| Caller | Stripe |
| Auth | `Stripe-Signature` header verified with `STRIPE_WEBHOOK_SECRET` (`stripe.Webhook.construct_event`). CSRF exempt. |
| Body | Stripe event JSON. |
| Handled event | `checkout.session.completed`. All other events are acknowledged and ignored. |

**Processing.** It reads `data.object.payment_intent`, then finds the `StripePayment` by
`stripe_payment_intent_id`. If that fails, it takes the student's newest `PENDING` payment from
`metadata.student_id`. If the payment is still `PENDING`, it calls `complete_payment()`. Because a `COMPLETED`
payment is never processed twice, the webhook and the success page can both run safely.

**Responses**

| Code | When |
|:--|:--|
| `200` | Event accepted (also returned when processing fails internally; the error is printed to the console). |
| `400` | Invalid JSON payload or signature verification failed. |

Test it locally with the Stripe CLI:

```bash
stripe listen --forward-to 127.0.0.1:8000/hostel/stripe-webhook/
stripe trigger checkout.session.completed
```

### 5.5 Fingerprint proxy views (defined, **not routed**)

`views.py` defines three JSON views that proxy the Flask service, but `urls.py` does not expose them. If you route
them, they behave like this:

| View | Method | Body | Response JSON |
|:--|:--|:--|:--|
| `check_flask_service_status` | GET | — | `{ "success": true, "status": "ready", "message": "...", "sdk_available": false }` or `{ "success": false, "message": "Flask service is not running..." }` |
| `capture_fingerprint_api` | POST | — | The Flask `/capture` result (below), or `{ "success": false, "message": "Fingerprint capture timed out..." }` |
| `verify_fingerprint_api` | POST (CSRF exempt) | `{ "captured_template": "<base64>" }` | The Flask `/verify` result, comparing against the signed-in student's stored template. |

---

## 6. Flask fingerprint service (port 5000)

`hostel/fingerprint_service.py` is a separate process (`python hostel/fingerprint_service.py`) that listens on
`http://127.0.0.1:5000` with CORS enabled and **no authentication**. If the DigitalPersona SDK (`dpfpdd`,
`dpfj` and the `dpfpverify` bindings) is missing, it still starts and reports `sdk_available: false`.

| Method | Path | Request | Response `200 application/json` |
|:--|:--|:--|:--|
| GET | `/status` | — | `{ "status": "ready" \| "error", "message": "...", "sdk_available": true \| false }` |
| GET | `/capture` | — | Blocks up to 35 s waiting for a finger. Success: `{ "success": true, "template": "<base64>", "message": "..." }`. Failure: `{ "success": false, "message": "Capture timeout", "template": null }` |
| POST | `/verify` | `{ "stored_template": "<base64>", "captured_template": "<base64>" }` | `{ "success": true, "verified": true \| false, "score": <int>, "message": "Verification completed" }`. Missing data: `success: false`, `verified: false`, `score: 0`. |
| POST | `/stop` | — | `{ "success": true, "message": "Capture stopped" }` |
| GET | `/mock/capture` | — | After about 2 s: `{ "success": true, "template": "<base64 of mock_fingerprint_template_NNNN>", "message": "Mock fingerprint captured successfully" }`. Use this for demos without a reader. |
| GET | `/test` | — | `{ "status": "Flask service is running", "sdk_available": ..., "endpoints": [ ... ] }` |

All errors are reported in the JSON body with `success: false`. The service never returns a non-200 status on
purpose.

---

## 7. Enumerations

| Field | Values |
|:--|:--|
| `Student.fee_status` | `NOT_PAID`, `PARTIALLY_PAID`, `FULLY_PAID` |
| `Payment.Fee_Status` | `PAID`, `UNPAID`, `PENDING` |
| `Payment.Fee_Type` | `Fall-<YYYY>`, `Spring-<YYYY>` (8 installments) |
| `Payment.Payment_Mode` | `CASH`, `ONLINE` (used for Stripe), `BANK` |
| `StripePayment.status` | `PENDING`, `COMPLETED`, `FAILED`, `REFUNDED` |
| `MessMenu.meal_time` / `MessAttendance.meal_time` | `BF` Breakfast, `LN` Lunch, `ET` Evening Tea, `DN` Dinner |
| `MessMembership.status` | `Pending`, `Approved`, `Rejected` (combined with the `approved` and `is_active` flags) |
| `MessPaymentRequest.status` | `PENDING`, `APPROVED`, `REJECTED` |
| `MessPaymentRequest.payment_method` (form) | `CASH`, `BANK_TRANSFER`, `UPI`, `OTHER` |
| `VisitorRequest.status` | `PENDING`, `APPROVED`, `REJECTED` |
| `ShowcaseNotice.notice_type` | `noise` Noise Complaint, `fine` Fine, `damage` Property Damage, `conduct` Misconduct, `other` Other |
| `AdminRole.role` (unused by views) | `superuser`, `staff`, `manager` |

See `hostel/models.py` for the exact choice tuples.

---

## 8. Known API defects

These are the route-level problems found while reading the code. The full list, with severities, is in
[ARCHITECTURE.md §9](ARCHITECTURE.md#9-known-issues--technical-debt).

| Route | Problem | Effect |
|:--|:--|:--|
| Many admin routes | No staff check (section 4 marks them with **Public ⚠** or **Login ⚠**). | Anyone (or any student) who knows the URL can reach them. |
| `hostels/delete/<id>/` | Deletes on `GET`. | A link preview or crawler can delete a hostel. |
| `LOGIN_URL` (global) | Not set. | Anonymous users hitting a protected page get `404` at `/accounts/login/` instead of the login page. |
| `student/profile/` | `today.replace(month=today.month + 1)`. | `ValueError` (`500`) every December. |
| `search/students/` | Wrong field names. | `500` for any real query. |
| `students/export/csv/`, `students/export/pdf/`, `bulk_fee_reminder/` | Use the removed `total_fee_amount`. | `500`. |
| `assign_hostel/`, `students/delete/<id>/` (GET), `rooms/delete/<id>/` (GET), `admin/notice/<id>/delete/` (GET) | Missing or wrong template paths. | `TemplateDoesNotExist` (`500`). |
| `hostel/mess/stripe/checkout-session/` | Uses fields `payment_type` / `stripe_session_id` not on `StripePayment`; redirects to the unknown name `add_mess_payment`. | Mess Stripe payment does not work. |
| `stripe-success/`, `stripe-cancel/`, `stripe-webhook/` | Each is defined twice in `views.py`; the hostel-fee version (later definition) wins. | The mess-payment variants are dead code. |
| `admin/payment-requests/<id>/` (approve) | Sets `bill.paid_status = True` but never calls `bill.save()`; no view creates `MessBill` rows. | Bills are not marked paid; with no bills, approval records nothing against bills. |
| `request_visitor/` | Stores `Pending` instead of `PENDING`. | New requests are missed by "pending" filters and badges. |
| `mark-attendance/`, `admin/manage_visitor_requests/` | Redirect to unknown URL names `mess_apply`, `home`. | `NoReverseMatch` (`500`) on the refusal path. |
| `fingerprint/attendance/` | Imports a `digitalpersona` package with `verify()`, which the bundled mock does not provide. | Shows *"Fingerprint system is not available"* or an error message. |
