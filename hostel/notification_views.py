"""
Header bell notifications, shared by all four portals.

Every query is filtered on recipient=request.user, so a user can only list, read or
mark their own notifications (another user's id gives 404).

    GET  /hostel/notifications/                full page: All / Unread / per-module tabs, paginated
    GET  /hostel/notifications/feed/           JSON for the bell: unread count + latest items
    POST /hostel/notifications/<id>/read/      mark one read (JSON for fetch, else redirect to its url)
    POST /hostel/notifications/read-all/       mark all read
"""
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.timesince import timesince
from django.views.decorators.http import require_GET, require_POST

from .models import PortalNotification

FEED_SIZE = 8
PAGE_SIZE = 15

MODULE_ICONS = {
    PortalNotification.MODULE_FEES: 'fa-coins',
    PortalNotification.MODULE_MESS: 'fa-utensils',
    PortalNotification.MODULE_COMPLAINTS: 'fa-exclamation-circle',
    PortalNotification.MODULE_VISITORS: 'fa-user-check',
    PortalNotification.MODULE_DISCIPLINARY: 'fa-gavel',
    PortalNotification.MODULE_NOTICES: 'fa-bullhorn',
    PortalNotification.MODULE_USERS: 'fa-users-cog',
    PortalNotification.MODULE_ADMISSIONS: 'fa-user-graduate',
    PortalNotification.MODULE_HOSTELS: 'fa-building',
    PortalNotification.MODULE_EXPORTS: 'fa-file-export',
    PortalNotification.MODULE_SYSTEM: 'fa-server',
}


def inbox(user):
    return PortalNotification.objects.filter(recipient=user)


def unread_count(user):
    if not getattr(user, 'is_authenticated', False):
        return 0
    return inbox(user).filter(is_read=False).count()


def relative_time(dt):
    seconds = (timezone.now() - dt).total_seconds()
    if seconds < 60:
        return 'just now'
    return f"{timesince(dt).split(',')[0]} ago"


def _safe_url(request, url):
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return url
    return ''


def _serialize(request, n):
    return {
        'id': n.pk,
        'title': n.title,
        'message': n.message,
        'module': n.portal_module,
        'module_label': n.get_portal_module_display(),
        'icon': MODULE_ICONS.get(n.portal_module, 'fa-bell'),
        'level': n.level,
        'url': _safe_url(request, n.url),
        'is_read': n.is_read,
        'created_at': n.created_at.isoformat(),
        'time_ago': relative_time(n.created_at),
    }


def _wants_json(request):
    return (request.headers.get('x-requested-with') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('accept', ''))


@require_GET
def notification_feed(request):
    items = inbox(request.user)[:FEED_SIZE]
    return JsonResponse({
        'unread': unread_count(request.user),
        'items': [_serialize(request, n) for n in items],
    })


@require_POST
def notification_mark_read(request, pk):
    notification = get_object_or_404(PortalNotification, pk=pk, recipient=request.user)
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=['is_read', 'read_at'])
    target = _safe_url(request, notification.url)
    if _wants_json(request):
        return JsonResponse({'ok': True, 'url': target, 'unread': unread_count(request.user)})
    return redirect(target or 'notifications')


@require_POST
def notification_mark_all_read(request):
    updated = inbox(request.user).filter(is_read=False).update(is_read=True, read_at=timezone.now())
    if _wants_json(request):
        return JsonResponse({'ok': True, 'updated': updated, 'unread': 0})
    back = _safe_url(request, request.POST.get('next', ''))
    return redirect(back or 'notifications')


@require_GET
def notification_list(request):
    qs = inbox(request.user)
    show = request.GET.get('show', 'all')
    module = request.GET.get('module', '')
    valid_modules = dict(PortalNotification.MODULE_CHOICES)

    if show == 'unread':
        qs = qs.filter(is_read=False)
    else:
        show = 'all'
    if module in valid_modules:
        qs = qs.filter(portal_module=module)
    else:
        module = ''

    # Module tabs: only modules this user actually has notifications in.
    present = set(inbox(request.user).values_list('portal_module', flat=True).distinct())
    module_tabs = [(key, label, MODULE_ICONS.get(key, 'fa-bell'))
                   for key, label in PortalNotification.MODULE_CHOICES if key in present]

    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get('page'))
    for n in page.object_list:
        n.icon = MODULE_ICONS.get(n.portal_module, 'fa-bell')
        n.time_ago = relative_time(n.created_at)
        n.safe_url = _safe_url(request, n.url)

    return render(request, 'notifications/notification_list.html', {
        'page_obj': page,
        'show': show,
        'module': module,
        'module_label': valid_modules.get(module, ''),
        'module_tabs': module_tabs,
        'total_count': inbox(request.user).count(),
        'unread_total': unread_count(request.user),
    })
