# User Guide

Step-by-step instructions for everyone who uses the University Administration Management System.

| Part | For |
|:--|:--|
| [Part 1 — Getting started](#part-1--getting-started) | Everyone: signing in, navigation |
| [Part 2 — Admin / Warden](#part-2--admin--warden) | Hostel administration staff |
| [Part 3 — Student / Resident](#part-3--student--resident) | Residents |
| [Part 4 — Troubleshooting & FAQ](#part-4--troubleshooting--faq) | Common problems |

> **About the "Warden" role.** The application has two roles: **Admin** and **Student**. There is no separate Warden
> account type — a warden (or any hostel staff member) uses an **Admin** account, and everything in Part 2 applies to
> them. Screenshots referenced below are in [`../Demo/Screenshot/`](../Demo/Screenshot/).

---

## Part 1 — Getting started

### 1.1 Signing in

1. Open the site (for a local install: `http://127.0.0.1:8000/`). You are redirected to **University Admin Portal Login**.
2. Choose your role at the top of the form: **Admin** or **Student**.
3. Enter your **username** and **password** and press **Login**.

| You chose | The system checks | You land on |
|:--|:--|:--|
| Admin | A matching admin record exists for your username | Admin dashboard |
| Student | A student record is linked to your account | Student dashboard |

If you pick the wrong tab you will see *"Access Denied. Please login as a student/admin instead."* — just switch tab.

Sessions last 24 hours. Use **Logout** in the sidebar when you finish, especially on shared computers.

### 1.2 Creating an account

- **Students** can self-register on the **Register** page (full name, e-mail, username, password, registration number,
  department, contact number, father's name, address, optional photo). After registering, **ask the hostel office to allocate
  your hostel and room** — until then the *My Profile* page and fee screens have nothing to show.
- **Admin accounts** are created by the system administrator (see [README §8](README.md#8-first-run-seed-data-and-the-first-admin)),
  not through the public form.
- Admins can also create students directly (§2.5), in which case the username is the student's **e-mail address**.

### 1.3 Navigation

The page has a fixed top bar and a **sidebar** (collapsible on phones). Sidebar groups open when clicked and the
current page is highlighted. Red badges show unread items (complaints, payment requests, disciplinary notices).
Flash messages (green = success, red = error) appear at the top of the page after each action.

---

## Part 2 — Admin / Warden

![Admin dashboard](../Demo/Screenshot/AdminDashboard.JPG)

### 2.1 The dashboard

The admin dashboard shows at a glance:

- total students and how many have paid;
- number of available rooms;
- total and **unread complaints**, with the latest five;
- active notices (latest five) and the count of active notices;
- **pending visitor requests** and **unread mess requests**;
- **today's mess menu** for breakfast, lunch, evening tea and dinner.

### 2.2 Set up hostels and rooms

![Hostels](../Demo/Screenshot/AdminHostel.JPG)

> Before creating the first hostel, make sure the ten room categories (*One Seater … Ten Seater*) exist — see
> [README §8](README.md#8-first-run-seed-data-and-the-first-admin). Without them no rooms are generated.

**Add a hostel** — *Sidebar → Hostels → Add Hostel*

1. Enter the **hostel name** (must be unique).
2. Enter **number of rooms** and **number of students** (capacity). Capacity must be **at least 300**.
3. Enter how many rooms of each type you have (1- to 10-seater). **The counts must add up to the number of rooms**, otherwise
   saving is refused with a validation message.
4. Set the **price per semester** for each type (defaults are pre-filled).
5. Submit. The system creates every room automatically — numbered `101, 102, …` with **20 rooms per floor** — and shows
   *"Hostel … with N rooms created successfully!"*

**View, edit, delete** — from *Hostels*, open a hostel to see its rooms (search by number/type/location, filter by type),
occupancy chart and allocated students. If a hostel has no rooms, use the *Generate rooms* link shown on the page.

> ⚠ Deleting a hostel also deletes its rooms and cannot be undone. Confirm twice.

**Manage individual rooms** — *Sidebar → Rooms* (`Rooms → Add Room`)

![Room list](../Demo/Screenshot/AdminRoomList.JPG)

| Action | Notes |
|:--|:--|
| Add | Room number (letters/digits only, max 10 characters, unique), room type, floor (0–50), location, hostel. |
| Edit | You can change type, floor, location and allocated-student count; the count cannot exceed the room's capacity. |
| Delete | Confirm with POST; students keep their records but lose the room link. |
| Search | By room number, type or location. |

### 2.3 Admit and manage students

![Student list](../Demo/Screenshot/AdminStudent.JPG)

**Add a student** — *Sidebar → Students → Add*

1. Fill in first/last name, **e-mail** (used as the username), **password**, contact number, address, department,
   father's name and **registration number** (must be unique).
2. Choose the **hostel** and **room**. Full rooms are rejected.
3. Optionally upload a **profile picture** (re-sized to 200×200) and enter an **initial payment**.
4. Submit. The system:
   - links the student to the room and increases the room's allocated count;
   - stores the per-semester price of that room and the **total fee (8 semesters × price)**;
   - creates **eight fee records** `Fall-<year>`, `Spring-<year+1>`, … in status *Unpaid*;
   - if an initial payment was entered, marks installment 1 as paid in cash.

**Find students** — *Students* list: search by name, registration number or e-mail; filter by hostel, department and fee status;
sort by id, name, e-mail, department, hostel, fee status or room price; 10 per page; summary counts of fully / partially / not paid.

**View / Edit / Delete** — open a student for details; *Edit* changes personal data, hostel/room, fee status or photo;
*Delete* removes the student and frees the room slot (confirmation required).

**Exports and reminders** — buttons on the student list export the **filtered** list as **CSV** or **PDF** and open the **bulk fee
reminder** page (e-mail to students with unpaid/partial fees; placeholders `{name}`, `{total_fee}`, `{paid_amount}`, `{due_amount}`).
These require extra set-up (see [ARCHITECTURE §9 C4](ARCHITECTURE.md#9-known-issues--technical-debt)).

### 2.4 Hostel fees

![Fee management](../Demo/Screenshot/AdminStudentFeeManage.JPG)

- **Sidebar → Student Payment → Hostel Payment** (or *Fee Management*) lists every student with room price, total fee,
  paid amount, remaining fee, installments paid and a coloured status — *Fully paid*, *Partially paid* or *Not paid* — plus
  totals for expected vs. collected fees and the collection percentage. Search by name, e-mail, department or registration
  number; sort by name, fee status or remaining fee.
- Open a student's **account book** (`/hostel/account-book/<id>/`) to see all eight semesters with challan number, amount,
  status, voucher number, payment date and mode.
- Students pay online themselves (§3.4). Payments appear automatically after Stripe confirms them.

### 2.5 The mess (cafeteria)

![Mess membership](../Demo/Screenshot/AdminMessMemberShip.JPG)

**Membership requests** — *Sidebar → Mess Management → Mess Request*

1. Review each pending application (student, department, dates).
2. Press **Approve** (membership becomes approved *and* active) or **Reject**.
3. *Active Mess Memberships* lets you **deactivate** or re-**activate** a member; *Inactive* and *Rejected* tabs list the rest, together
   with hostel residents who have not applied.

**Menu** — *Mess Menu* / *Add Mess Menu*

- Add a single item: date, meal (Breakfast / Lunch / Evening Tea / Dinner), dishes, **price**.
- Add many at once: choose a start and end date, the weekdays and one meal/dish/price — an item is created for every matching day.
- Prices set here are what members are charged when they mark attendance, so add the menu **before** the day starts.

![Add menu](../Demo/Screenshot/AdminAddMessMenu.JPG)

**Attendance** — *Mess Management → View All Attendance*

- Filter by date, student and meal; separate pages exist for breakfast, lunch, evening tea and dinner.
- **Fingerprint attendance** (`/hostel/fingerprint/attendance/`): choose the meal, let the student place a finger on the
  reader; the system finds the student and records the meal. It needs the fingerprint service and reader
  ([DEPLOYMENT §5](DEPLOYMENT.md#5-fingerprint-service-optional)).

**Mess payment requests** — *Sidebar → Student Payment → Mess Payment Request*

![Payment requests](../Demo/Screenshot/AdminStudentPaymentRequest.JPG)

1. Requests are grouped by status (Pending, Approved, Rejected); search by student name or registration number.
2. Open a request to see the amount, method, transaction ID, uploaded screenshot, and the student's attendance and meal list.
3. **Approve** (optionally with a note) to apply the money to the student's unpaid mess bills oldest-first, or **Reject** with a reason.

### 2.6 Notices

![Notices](../Demo/Screenshot/AdminNotices.JPG)

*Sidebar → Notices*: **Add** a notice (title, content, optional expiry date); **View**, **Edit** (including the *active* switch) or
**Delete**. Active, non-expired notices show on the admin dashboard; every active notice is visible to students.

### 2.7 Complaints

![Complaints](../Demo/Screenshot/AdminRecieveComplaint.JPG)

*Sidebar → Complaints* lists all complaints, newest first, with student, type and date. Opening the list marks everything as read and clears the
badge. Open a complaint for the full description.

### 2.8 Visitors

![Visitor management](../Demo/Screenshot/AdminVisitorManagement.JPG)

*Sidebar → Visitor Management* lists every request (visitor, student, purpose, time in/out, status). Choose **Approved** or **Rejected**
for each and save. Opening the page marks requests as read.

### 2.9 Disciplinary ("showcase") notices

*Sidebar → Disciplinary Notices → Create Notice*

1. Choose a **type** (noise complaint, fine, property damage, misconduct, other); the title is generated if you leave it blank.
2. Write the description, optionally a **fine amount** and **due date**.
3. Select **one or more students** (searchable list).
4. Submit. Each student receives the notice and sees an unread badge; you can see who has read it.

*All Notices* lets you open, edit (add/remove recipients) and delete notices.

### 2.10 Django admin site

Technical staff can use `/admin-panal/` to browse or correct any record (students, payments, bills, menus, notices …). Mess **bills**
are managed here. Take care: edits bypass the application's validation.

---

## Part 3 — Student / Resident

![Student dashboard](../Demo/Screenshot/stdadmin.JPG)

### 3.1 Dashboard

After login you see:

- your **hostel fee progress** — total, paid, remaining and a percentage bar;
- your **mess dues** for the current month — cost, paid, remaining;
- the latest **notices**, today's **mess menu**, and the number of **unread disciplinary notices**;
- your hostel and room.

### 3.2 My profile

![Profile](../Demo/Screenshot/StdProfile.JPG)

*Sidebar → My Profile* shows personal information, hostel/room/floor, fee status (green fully paid, orange partial, red unpaid),
total/paid/remaining fee and the mess summary. It needs a hostel assignment — otherwise contact the hostel office.

### 3.3 Hostel fee — account book

![Account book](../Demo/Screenshot/HostelAccountBook.JPG)

*Sidebar → Payment Management → H Account Book* lists the eight semesters (e.g. Fall-2026, Spring-2027 …), the amount per
semester, status (*PAID* / *UNPAID*), voucher number, date and mode, plus total fee, installments paid (for example `3/8`) and the
remaining balance.

### 3.4 Pay hostel fees online

![Pay fee](../Demo/Screenshot/Hostelfee.JPG)

1. *Payment Management → H Add Payment*.
2. The page shows the remaining fee, the per-semester fee and a **recommended amount** (the next installment).
3. Enter an amount (more than 0 and **not more than the remaining fee**) and press pay. You are redirected to **Stripe Checkout**.
4. Pay by card. You return to a success page with your **receipt number**; the account book updates.
5. If you cancel on Stripe's page you return to the payment form and nothing is charged.

Keep the receipt number; if a payment seems missing, send it to the office.

### 3.5 Join the mess

![Apply for mess](../Demo/Screenshot/ApplyForMessMembership.JPG)

1. *Mess → Apply* (`apply-mess`). Enter the **start date** (today or later), **end date** (after the start) and department.
2. **Scan your fingerprint** — required. (Fingerprint registration is available from the same page and from *Enroll fingerprint*.)
3. Submit and wait for approval. *Mess status* shows **pending**, **approved & active**, **approved but inactive**, or **rejected**.
4. If rejected or deactivated you can apply again; your fingerprint is reused/updated.

### 3.6 Mess menu and attendance

![Mess menu](../Demo/Screenshot/StdMessMenu.JPG)

- **View menu** — by week (default: this week) or by month/year; a grid of weekdays × meals.
- **Mark attendance** — *Mess → Attendance*: tick the meals you ate **today** (Breakfast, Lunch, Evening Tea, Dinner) and save.
  Each meal can be marked **once per day**, only while your membership is approved and active. The price shown on the menu for that
  day is charged. You can browse your last 30 days, filtered by date or meal.

![Mess attendance](../Demo/Screenshot/StdMessAttandance.JPG)

### 3.7 Mess bill and payment request

![Mess bill](../Demo/Screenshot/StdMessBill.JPG)

1. *Payment Management → Mess Account Book* or *Mess bill* shows attendance by day, meal costs, total cost, approved payments and what is due.
2. After you have attended on **5 different days within the last 30 days**, *Mess Add Payment* opens. Before that you see how many days remain.
3. Enter the **amount**, **payment method** (cash, bank transfer, UPI, other), the **transaction ID**, and attach a **screenshot** (PDF/JPG/PNG).
4. Submit; the request is **Pending** until the admin approves or rejects it (with a note). Track status in the same screen.

![Request payment](../Demo/Screenshot/StdRequestPayment.JPG)

### 3.8 Complaints

![Complaints](../Demo/Screenshot/SubmitComplaints.JPG)

*Complaints → Submit*: choose the type, describe the problem and submit. The warden sees it immediately; there is no reply thread in the
current version, so follow up in person if needed.

### 3.9 Notices and disciplinary notices

- **Notices** — *Notices* lists every active announcement; click one to read it.
- **Disciplinary notices** — unread items show a badge; opening one marks it as read. Notices with a fine show the amount and due date.

### 3.10 Visitor requests

![Visitor request](../Demo/Screenshot/StdVisterRequest.JPG)

1. *Visitor Requests → Visitor Request*.
2. Enter the visitor's **name**, **contact**, **ID card (CNIC) number**, **purpose**, and the expected **time in / time out**.
3. Submit. Follow the decision under *Visitor Request History* (Pending, Approved, Rejected). Your visitor should carry the ID they declared.

---

## Part 4 — Troubleshooting & FAQ

| Problem | What to do |
|:--|:--|
| "Access Denied. Please login as a student/admin instead." | You selected the wrong tab on the login page. Admins use **Admin**, residents use **Student**. |
| "Invalid username or password." | Check caps-lock. Students created by an admin log in with their **e-mail** as the username. Ask the office to reset the password. |
| Admin can sign in but some pages say you lack permission | The account needs the *staff* flag in addition to the admin record — ask the system administrator. |
| "Profile not assigned to any hostel" / blank room details | The student has not been allocated yet. An admin must edit the student and choose a hostel and room. |
| **My Profile** shows an error in December | Known defect in the profile page's month calculation ([ARCHITECTURE §9 C13](ARCHITECTURE.md#9-known-issues--technical-debt)); use the dashboard until it is fixed. |
| Cannot pay: "Amount cannot be greater than the remaining fee" | Enter an amount up to the remaining balance shown on the form. |
| Stripe page says the payment failed | Nothing is charged by the app; retry or use another card. In test mode use a Stripe test card. |
| "All fees have been paid." | Your fee is complete — see the account book. |
| Cannot mark attendance | Your mess membership must be **approved and active**, and each meal can only be marked once per day. |
| Mess payment request page redirects to the bill | You need attendance on 5 different days in the last 30 days first. |
| Fingerprint scan fails | Make sure the fingerprint service is running and the reader is plugged in, or contact the administrator ([DEPLOYMENT §5](DEPLOYMENT.md#5-fingerprint-service-optional)). |
| A complaint cannot be submitted | At least one admin record must exist; ask the system administrator. |
| Uploaded image rejected | Use JPG/PNG; payment proofs accept PDF/JPG/PNG. |

**Tips for admins**

- Create the mess menu a few days ahead; meals without a menu row are charged **0**.
- Set realistic room prices before admitting students — the price is copied to the student when they are added.
- Review pending mess requests, payment requests and visitor requests daily; the dashboard badges show what is waiting.
- Export the student list (CSV/PDF) regularly as an offline record, and back up `db.sqlite3` and `media/`.
