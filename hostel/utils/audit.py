"""Write rows to the AuditLog table. Never raises: auditing must not break a request."""
import logging

logger = logging.getLogger(__name__)


def _client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if forwarded:
        return forwarded.split(',')[0].strip() or None
    return request.META.get('REMOTE_ADDR') or None


def log_action(request, action, target_user=None, details='', actor=None):
    from hostel.models import AuditLog

    try:
        if actor is None and request is not None and request.user.is_authenticated:
            actor = request.user
        AuditLog.objects.create(
            actor=actor,
            action=action,
            target_user=target_user,
            details=details[:2000],
            ip_address=_client_ip(request),
        )
    except Exception:  # pragma: no cover - logging must never break the page
        logger.exception("Could not write audit log entry %s", action)
