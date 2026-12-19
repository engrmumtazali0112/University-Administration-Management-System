# Roles and email notifications

UniAdmin has four roles. Each role only sees its own sidebar, dashboard and pages.
Access is checked on the server for every URL (see `hostel/urls.py`), so typing
another role's URL returns a **403 Access denied** page, and the attempt is
written to the audit log.

| Role | Dashboard | Can do | Cannot do |
|---|---|---|---|
| **Platform Owner** (`PLATFORM_OWNER`, always a Django superuser) | `/hostel/platform-owner/dashboard/` | Everything staff can do, across all hostels. Users & Roles page (change any role, activate/deactivate), Audit & Email log, CSV exports. Only role that can delete students and hostels. | Use student self-service pages (they need a Student profile) |
| **University Admin** (`UNIVERSITY_ADMIN`, Django `is_staff`) | `/hostel/university-admin/dashboard/` | Hostels, rooms, room prices, admissions (Add Student), fee management, mess payment requests, CSV/PDF exports, analytics. Manage Wardens (assign hostels, activate/deactivate Wardens). Sees complaints, visitors, discipline and notices for all hostels. | Platform Owner pages, changing roles, deleting students/hostels |
| **Warden** (`WARDEN`) | `/hostel/warden/dashboard/` | For **assigned hostels only**: students and room allocation, mess membership approvals, attendance, visitor approvals, complaints, disciplinary notices, notices | Fees and prices, Stripe, adding hostels/rooms, University Admin or Owner pages, other hostels' data |
| **Student** (`STUDENT`) | `/hostel/student/dashboard/` | Own room, 8 fee installments and Stripe payment, mess application/attendance/bill/payment request, complaints, visitor requests, disciplinary notices, notices | Any staff page |

`/hostel/dashboard/` still works and sends each user to their own dashboard.

## Creating accounts

* **Student, Warden, University Admin**: the Register page has a role selector.
  Platform Owner is shown as "Authorized only" and can't be selected.
* **Platform Owner**: create a superuser, or promote an existing account:

  ```powershell
  python manage.py createsuperuser
  python manage.py set_role <username> PLATFORM_OWNER
  ```

* Other useful commands:

  ```powershell
  python manage.py set_role --list                                  # every account and its role
  python manage.py set_role <username> --check
  python manage.py set_role <username> WARDEN --hostel "Hostel A"   # role + assigned hostel
  python manage.py set_role <username> UNIVERSITY_ADMIN
  python manage.py grant_admin <username>                           # still works: makes a University Admin
  ```

* Existing accounts get a role automatically from migration `0099_backfill_user_roles`:
  superuser → Platform Owner, has a Student record → Student, staff or a matching
  Admin record → University Admin. Accounts that match nothing get no role and
  can't sign in until the Platform Owner gives them one.

### Approving staff sign-ups (recommended in production)

Anyone can register as Warden or University Admin by default (this is what the
spec asked for). To hold those accounts until the Platform Owner approves them,
set `STAFF_SIGNUP_REQUIRES_APPROVAL=True`. They are created inactive, the owner
gets an email, and activates them on **Users & Roles** (or Wardens on **Manage Wardens**).

## Email verification

Every account created from the **Register** page (Student, Warden, University
Admin) has to confirm its email before it can sign in.

1. After **Create account** the user sees a *Check your Gmail inbox* page, and an
   email with a link `/hostel/verify-email/<uidb64>/<token>/` is sent to the
   address they registered with.
2. Opening the link marks the account verified (`Profile.email_verified`), sends
   the welcome email and returns to the sign-in page with a green message.
3. Until then, signing in is refused with *"Please verify your email before signing
   in. Check your inbox or resend the verification link."* and a **Resend
   verification email** button.

Details:

* Links are signed with Django's token generator (own salt, so a password-reset
  link can't be used here), expire after `EMAIL_VERIFICATION_TIMEOUT` seconds
  (24 hours), work once, and stop working when a newer link is sent.
* **Resend** (`/hostel/verify-email/resend/`) can be used from the inbox page, the
  sign-in page, the expired-link page, or by typing the email. One email per
  account per `EMAIL_VERIFICATION_RESEND_COOLDOWN` seconds (60), and the answer
  never reveals whether an email is registered.
* Who is never asked to verify: superusers / Platform Owners, accounts created by
  staff (Add Student, Manage Wardens), by `set_role` or by `seed_demo_data`, and
  every account that existed before migration `0101` (it marks them verified).
* With `STAFF_SIGNUP_REQUIRES_APPROVAL=True` a Warden / University Admin needs both:
  a verified email and the Platform Owner's approval.
* With `DEBUG=True` the inbox page also shows the link, so you can test without
  SMTP. Set `EMAIL_VERIFICATION_REQUIRED=False` to switch the feature off.

Code: `hostel/utils/verification.py` (tokens, send, cooldown), views
`verify_email`, `verification_sent`, `resend_verification` in `hostel/views.py`.

## Gmail App Password setup

Gmail no longer accepts your normal password over SMTP. Use an App Password:

1. Turn on **2-Step Verification** for the Gmail account at
   <https://myaccount.google.com/security>.
2. Open <https://myaccount.google.com/apppasswords>, create an app password
   (name it e.g. "UniAdmin") and copy the 16-character code.
3. Copy `.env.example` to `.env` and fill in:

   ```env
   EMAIL_HOST=smtp.gmail.com
   EMAIL_PORT=587
   EMAIL_USE_TLS=True
   EMAIL_HOST_USER=yourname@gmail.com
   EMAIL_HOST_PASSWORD=abcdefghijklmnop   # the app password, without spaces
   DEFAULT_FROM_EMAIL=UniAdmin <yourname@gmail.com>
   PLATFORM_OWNER_EMAIL=yourname@gmail.com
   ```

4. Restart `python manage.py runserver`. Register a test account: the verification
   email arrives in that inbox (check Spam the first time), and it shows as *sent*
   under **Audit & Email Log → Email log**.

Never commit `.env`. On Vercel, set the same variables under Project → Settings →
Environment Variables.

## Email settings (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `EMAIL_HOST` | `smtp.gmail.com` | old name `SMTP_HOST` still works |
| `EMAIL_PORT` | `587` | old name `SMTP_PORT` |
| `EMAIL_HOST_USER` | empty | old name `SMTP_USERNAME` |
| `EMAIL_HOST_PASSWORD` | empty | old name `SMTP_PASSWORD`. For Gmail use an App Password |
| `EMAIL_USE_TLS` | `True` | |
| `DEFAULT_FROM_EMAIL` | `EMAIL_HOST_USER`, else `UniAdmin <no-reply@uniadmin.local>` | old name `EMAIL_FROM` |
| `PLATFORM_OWNER_EMAIL` | empty | comma-separated. Active superusers' emails are always added |
| `LARGE_PAYMENT_THRESHOLD` | `50000` | payments at or above this (Rs.) also alert the Platform Owner |
| `STAFF_SIGNUP_REQUIRES_APPROVAL` | `False` | see above |
| `EMAIL_VERIFICATION_REQUIRED` | `True` | new self-registered accounts must verify their email |
| `EMAIL_VERIFICATION_TIMEOUT` | `86400` | seconds a verification link stays valid (24 hours) |
| `EMAIL_VERIFICATION_RESEND_COOLDOWN` | `60` | seconds between two resend requests for one account |
| `STRIPE_WEBHOOK_SECRET` | empty | needed for `/hostel/stripe-webhook/`; failures email the Owner |

When `EMAIL_HOST_USER`/`EMAIL_HOST_PASSWORD` are empty, emails are **printed in
the runserver console** instead of being sent. Every email (sent or failed) is
also saved in the `NotificationLog` table, visible to the Platform Owner under
**Audit & Email Log → Email log**, so you can test without a mail server.
Email failures never break the page that triggered them.

## Email triggers

All emails go through `hostel/utils/email.py` (`send_notification`).

| Event | Recipients |
|---|---|
| New registration (any role) | Platform Owner + verification link to the new user |
| Email verified | Welcome email to the user |
| Role change / account activated or deactivated | Platform Owner + the user |
| Large payment (≥ `LARGE_PAYMENT_THRESHOLD`), Stripe webhook failure | Platform Owner |
| Student admitted (Add Student) / room allocation changed | University Admins + the student |
| Stripe hostel-fee payment completed | University Admins + student confirmation with receipt/voucher |
| Mess payment request submitted | University Admins |
| Complaint filed, visitor request, mess membership application | Wardens of the student's hostel (falls back to all Wardens, then University Admins) |
| Visitor request approved/rejected, mess membership approved/rejected, disciplinary notice issued | The student |
| Forgot password | The user (reset link) |

## Header notifications (bell)

Every portal page shows a bell at the top right. It has an unread badge (refreshed
every 45 seconds), a dropdown with the latest items and **Mark all as read**, and
links to the full page `/hostel/notifications/` (All / Unread / per-module tabs,
paginated). Clicking a notification marks it read and opens the related page.

Notifications are created by `notify_portal()` in
`hostel/utils/portal_notifications.py`, next to the email for the same event.
It stores one `PortalNotification` row per recipient, so read state is personal
and every query filters on `recipient=request.user`: no role ever sees another
role's notifications.

| Portal | Events |
|---|---|
| Student | fee payment received, fee due reminder, mess membership and mess payment approved/rejected, complaint reviewed, visitor request approved/rejected, disciplinary notice, new notice, admission and room allocation |
| Warden (own hostels only) | complaint filed, visitor request pending, mess membership request, mess payment request, room occupancy changes, disciplinary notice sent |
| University Admin | student admitted or removed, warden registered, fee payments (large ones highlighted), mess requests pending, hostel/room added, updated or deleted, student exports |
| Platform Owner | account registered (any role), role changed, account activated/deactivated, student removed, hostel/room changes, every Stripe payment, failed emails, Stripe webhook failures, all exports |

The person who triggered an event isn't notified about their own action.

## Tests

```powershell
python manage.py test hostel
```

35 tests cover login per role, the wrong-tab message, the access matrix
(403 for other roles' URLs), Warden hostel scoping, registration rules, and the
email triggers. They use a temporary test database, never `db.sqlite3`.
