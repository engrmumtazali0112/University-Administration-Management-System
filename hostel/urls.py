from django.urls import path
from . import views, role_views, notification_views
from .roles import (
    public, any_role, owner_only, management_only, staff_only, student_only,
    role_required, PLATFORM_OWNER, UNIVERSITY_ADMIN, WARDEN, STUDENT,
)

# =====================================================================
# Role-based access control
#
# Every route below is wrapped with the roles allowed to open it. The
# Platform Owner is admitted everywhere except the student self-service
# pages (student_only), which need a Student profile.
#
#   public           anyone (login, register, password reset, Stripe webhook)
#   any_role         any signed-in account with a role
#   student_only     Student
#   staff_only       Platform Owner, University Admin, Warden
#   management_only  Platform Owner, University Admin
#   owner_only       Platform Owner
#
# Wardens are further limited to their assigned hostels inside the views.
# =====================================================================

urlpatterns = [

    # ===========================#
    # User Authentication URLs   #
    # ===========================#
    path('login/', public(views.user_login), name='login'),
    path('logout/', public(views.user_logout), name='logout'),
    path('register/', public(views.user_register), name='register'),

    # Email verification for self-registered accounts
    path('verify-email/sent/', public(views.verification_sent), name='verification_sent'),
    path('verify-email/resend/', public(views.resend_verification), name='resend_verification'),
    path('verify-email/<uidb64>/<token>/', public(views.verify_email), name='verify_email'),

    # Forgot password / password reset
    path('password-reset/', public(views.password_reset_request), name='password_reset'),
    path('password-reset/done/', public(views.password_reset_done), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', public(views.password_reset_confirm), name='password_reset_confirm'),
    path('reset/done/', public(views.password_reset_complete), name='password_reset_complete'),

    # ===========================#
    # Role dashboards            #
    # ===========================#
    path('dashboard/', public(role_views.role_dashboard_redirect), name='dashboard'),

    # Header bell notifications (every role sees only its own)
    path('notifications/', any_role(notification_views.notification_list), name='notifications'),
    path('notifications/feed/', any_role(notification_views.notification_feed), name='notifications_feed'),
    path('notifications/read-all/', any_role(notification_views.notification_mark_all_read), name='notifications_read_all'),
    path('notifications/<int:pk>/read/', any_role(notification_views.notification_mark_read), name='notification_read'),
    path('platform-owner/dashboard/', owner_only(role_views.platform_owner_dashboard), name='platform_owner_dashboard'),
    path('platform-owner/users/', owner_only(role_views.platform_owner_users), name='platform_owner_users'),
    path('platform-owner/audit-log/', owner_only(role_views.platform_owner_audit_log), name='platform_owner_audit_log'),
    path('platform-owner/export/<str:kind>/', owner_only(role_views.platform_owner_export), name='platform_owner_export'),
    path('university-admin/dashboard/', management_only(views.dashboard), name='university_admin_dashboard'),
    path('university-admin/wardens/', management_only(role_views.manage_wardens), name='manage_wardens'),
    path('warden/dashboard/', role_required(WARDEN)(role_views.warden_dashboard), name='warden_dashboard'),
    path('student/dashboard/', student_only(views.student_dashboard), name='student_dashboard'),
    path('student/profile/', student_only(views.std_profile), name='std_profile'),
    path('profile/', any_role(role_views.my_profile_redirect), name='my_profile'),
    path('warden/profile/', role_required(WARDEN)(role_views.staff_profile), name='warden_profile'),
    path('university-admin/profile/', management_only(role_views.staff_profile), name='university_admin_profile'),
    path('platform-owner/profile/', owner_only(role_views.staff_profile), name='platform_owner_profile'),

    # ===========================#
    # Student Management URLs    #
    # ===========================#
    path('students/add/', management_only(views.add_student), name='add_student'),
    path('students/', staff_only(views.list_students), name='list_students'),
    path('students/edit/<int:student_id>/', staff_only(views.edit_student), name='edit_student'),
    path('students/delete/<int:student_id>/', owner_only(views.delete_student), name='delete_student'),
    path('student/<int:student_id>/', staff_only(views.view_student), name='view_student'),

    # ===========================#
    # Hostel Management URLs    #
    # ===========================#
    path('students/export/pdf/', management_only(views.export_students_pdf), name='export_students_pdf'),
    path('students/export/csv/', management_only(views.export_students_csv), name='export_students_csv'),
    path('hostels/add/', management_only(views.add_hostel), name='add_hostel'),
    path('bulk_fee_reminder/', management_only(views.bulk_fee_reminder), name='bulk_fee_reminder'),
    path('hostels/edit/<int:hostel_id>/', management_only(views.edit_hostel), name='edit_hostel'),
    path('hostels/delete/<int:hostel_id>/', management_only(views.delete_hostel), name='delete_hostel'),
    # Room Allocation: Owner, University Admin and Wardens (Wardens only inside their hostels).
    path('assign_hostel/', staff_only(views.assign_hostel), name='assign_hostel'),
    path('warden/assign-student/', staff_only(views.assign_hostel), name='warden_assign_student'),
    path('assign_hostel/unassign/<int:student_id>/', staff_only(views.unassign_student_room), name='unassign_student_room'),
    path('hostels/<int:hostel_id>/rooms/', staff_only(views.view_hostel_rooms), name='view_hostel_rooms'),
    path('hostels/', staff_only(views.list_hostels), name='list_hostels'),

    # ===========================#
    # Room Management URLs    #
    # ===========================#
    path('rooms/', staff_only(views.list_rooms), name='list_rooms'),
    path('rooms/add/', management_only(views.add_room), name='add_room'),
    path('rooms/edit/<int:room_id>/', management_only(views.edit_room), name='edit_room'),
    path('rooms/delete/<int:room_id>/', management_only(views.delete_room), name='delete_room'),

    # ===========================#
    # Notice Board Management URLs
    # ===========================#
    path('admin/notices/', staff_only(views.list_of_notices), name='list_of_notices'),
    path('admin/notice/add/', staff_only(views.add_notice), name='add_notice'),
    path('admin/notice/<int:notice_id>/', staff_only(views.view_notice), name='view_notice'),
    path('admin/notice/<int:notice_id>/edit/', staff_only(views.edit_notice), name='edit_notice'),
    path('admin/notice/<int:notice_id>/delete/', staff_only(views.delete_notice), name='delete_notice'),
    path('notices/', student_only(views.student_notices), name='student_notices'),
    path('notice/<int:notice_id>/', student_only(views.student_view_notice), name='student_view_notice'),

    # ===========================#
    # Complaints Management URLs #
    # ===========================#
    path('submit_complaint/', student_only(views.submit_complaint), name='submit_complaint'),
    path('complaints/', staff_only(views.list_complaints), name='list_complaints'),
    path('complaint/<int:complaint_id>/', staff_only(views.view_complaint), name='view_complaint'),

    # ===========================#
    # Visitor Management URLs
    # ===========================#
    path('request_visitor/', student_only(views.request_visitor), name='request_visitor'),
    path('visitor_requests/', student_only(views.visitor_requests), name='visitor_requests'),
    path('update-visitor-request/<int:id>/', staff_only(views.update_visitor_request), name='update_visitor_request'),
    path('student/request_history/', student_only(views.std_request_history), name='std_request_history'),
    path('admin/manage_visitor_requests/', staff_only(views.admin_manage_visitor_requests), name='admin_manage_visitor_requests'),

    # ===========================
    # Disciplinary (showcase) notices
    # ===========================
    path('admin/showcase-notices/', staff_only(views.admin_showcase_notices), name='admin_showcase_notices'),
    path('search/students/', staff_only(views.search_students), name='search_students'),
    path('admin/showcase-notices/<int:notice_id>/', staff_only(views.view_showcase_notice), name='view_showcase_notice'),
    path('admin/showcase-notices/<int:notice_id>/edit/', staff_only(views.edit_showcase_notice), name='edit_showcase_notice'),
    path('admin/showcase-notices/<int:notice_id>/delete/', management_only(views.delete_showcase_notice), name='delete_showcase_notice'),
    path('admin/showcase-notices/create/', staff_only(views.create_showcase_notice), name='create_showcase_notice'),
    path('admin/showcase-notices/fine/<int:student_notice_id>/paid/', staff_only(views.mark_showcase_fine_paid), name='mark_showcase_fine_paid'),
    path('student/showcase-notices/', student_only(views.student_showcase_notices), name='student_showcase_notices'),
    path('student/showcase-notices/<int:notice_id>/', student_only(views.view_student_showcase_notice), name='view_student_showcase_notice'),

    # ===========================#
    # Hostel Payment management
    # ===========================#
    path('add-payment/', student_only(views.add_payment), name='add_payment'),
    path('account-book/', role_required(STUDENT, UNIVERSITY_ADMIN)(views.account_book), name='account_book'),
    path('mess-account-book/', role_required(STUDENT, UNIVERSITY_ADMIN)(views.mess_account_book), name='mess_account_book'),
    path('account-book/<int:student_id>/', management_only(views.account_book), name='account_book_with_id'),
    path('fee-management/', management_only(views.fee_management), name='fee_management'),

    # ===========================#
    # Stripe payment Gateway routes
    # ===========================#
    path('stripe-success/', student_only(views.stripe_success), name='stripe_success'),
    path('stripe-cancel/', student_only(views.stripe_cancel), name='stripe_cancel'),
    path('stripe-webhook/', public(views.stripe_webhook), name='stripe_webhook'),  # verified by Stripe signature
    path('hostel/mess/stripe/checkout-session/', student_only(views.create_stripe_checkout_session), name='create_stripe_checkout_session'),

    # ===========================#
    # Mess Management URLs
    # ===========================#
    path('apply-mess/', student_only(views.apply_for_mess), name='apply_for_mess'),
    path('mess-menu/', any_role(views.view_mess_menu), name='mess_menu'),
    path('mess-request/', staff_only(views.mess_request), name='mess_request'),
    path('mess/attendance/', student_only(views.mess_attendance), name='mess_attendance'),
    path('mess-status/', student_only(views.mess_status), name='mess_status'),
    path('admin/mess-management/', staff_only(views.admin_mess_management), name='admin_mess_management'),
    path('add-mess-menu/', staff_only(views.add_mess_menu), name='add_mess_menu'),
    path('view-mess-menu/', any_role(views.view_mess_menu), name='view_mess_menu'),
    path('add-multiple-menu-items/', staff_only(views.add_multiple_menu_items), name='add_multiple_menu_items'),
    path('mess-attendance/', staff_only(views.manage_attendance), name='manage_attendance'),

    path('enroll-fingerprint/', student_only(views.enroll_fingerprint), name='enroll_fingerprint'),
    path('mark-attendance/', student_only(views.mark_attendance), name='mark_attendance'),

    path('mess/admin/inactive/', staff_only(views.inactive_memberships), name='inactive_memberships'),
    path('mess/admin/rejected/', staff_only(views.rejected_applications), name='rejected_applications'),

    path('breakfast-attendance/', staff_only(views.breakfast_attendance), name='breakfast_attendance'),
    path('lunch-attendance/', staff_only(views.lunch_attendance), name='lunch_attendance'),
    path('tea-break-attendance/', staff_only(views.tea_break_attendance), name='tea_break_attendance'),
    path('dinner-attendance/', staff_only(views.dinner_attendance), name='dinner_attendance'),

    path('mess/bill/', student_only(views.mess_bill), name='mess_bill'),
    path('admin/payment-requests/', management_only(views.admin_payment_requests), name='admin_payment_requests'),
    path('admin/payment-requests/<int:request_id>/', management_only(views.process_payment_request), name='process_payment_request'),
    path('payment-request/', student_only(views.payment_request_form), name='payment_request_form'),
    path('admin/payment-requests/details/<int:request_id>/', management_only(views.payment_request_details), name='payment_request_details'),
    path('student/mess-payment-details/<int:student_id>/', management_only(views.student_mess_payment_details), name='student_mess_payment_details'),

    # ===========================#
    # Fingerprint URLs
    # ===========================#
    path('fingerprint/enroll/', student_only(views.enroll_fingerprint), name='enroll_fingerprint'),
    path('fingerprint/attendance/', staff_only(views.fingerprint_attendance), name='fingerprint_attendance'),
    path('fingerprint/status/', student_only(views.fingerprint_status), name='fingerprint_status'),
    path('fingerprint/service-status/', student_only(views.check_flask_service_status), name='fingerprint_service_status'),
    path('fingerprint/capture/', student_only(views.capture_fingerprint_api), name='fingerprint_capture'),
    path('fingerprint/enrollment/', student_only(views.check_fingerprint_enrollment), name='fingerprint_enrollment'),
]
