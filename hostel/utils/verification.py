"""
Email verification for self-registered accounts.

Flow
  1. user_register() creates the account, calls start_verification(), which marks the
     Profile unverified and emails a link  /hostel/verify-email/<uidb64>/<token>/
  2. verify_email() checks the token (signed, 24-hour expiry, single use) and marks
     the Profile verified.
  3. user_login() refuses accounts where needs_verification() is True and offers to
     resend the link (resend_verification(), rate limited by a cooldown).

Tokens are Django's PasswordResetTokenGenerator with their own salt, so a password
reset link can never be used as a verification link (or the other way round). The
hash covers the verified flag and verification_sent_at, so a link stops working
once the account is verified or a newer link is sent.
"""
import logging

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.encoding import force_bytes, force_str
from django.utils.http import base36_to_int, urlsafe_base64_decode, urlsafe_base64_encode

from hostel.utils.email import send_notification

logger = logging.getLogger(__name__)


def _timeout():
    return int(getattr(settings, 'EMAIL_VERIFICATION_TIMEOUT', 60 * 60 * 24))


def _cooldown():
    return int(getattr(settings, 'EMAIL_VERIFICATION_RESEND_COOLDOWN', 60))


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = 'hostel.utils.verification.EmailVerificationTokenGenerator'

    def _make_hash_value(self, user, timestamp):
        profile = _profile(user)
        verified = profile.email_verified if profile else True
        sent = profile.verification_sent_at if profile else None
        # Always read back from the database, so the precision matches whatever it stores.
        sent_ts = '' if sent is None else sent.timestamp()
        return f"{user.pk}{user.email}{verified}{sent_ts}{timestamp}"

    def check_token(self, user, token):
        """Like the parent, but expires after EMAIL_VERIFICATION_TIMEOUT instead of PASSWORD_RESET_TIMEOUT."""
        if not (user and token):
            return False
        try:
            ts_b36, _ = token.split('-')
            ts = base36_to_int(ts_b36)
        except ValueError:
            return False
        for secret in [self.secret, *self.secret_fallbacks]:
            if constant_time_compare(self._make_token_with_timestamp(user, ts, secret), token):
                break
        else:
            return False
        return (self._num_seconds(self._now()) - ts) <= _timeout()


token_generator = EmailVerificationTokenGenerator()


def _profile(user):
    from hostel.models import Profile
    return Profile.objects.filter(user=user).first()


def verification_required():
    return bool(getattr(settings, 'EMAIL_VERIFICATION_REQUIRED', True))


def needs_verification(user):
    """True when this account must verify its email before signing in.

    Superusers (Platform Owners) are never blocked, and an account without a
    Profile predates roles and is left alone.
    """
    if not verification_required() or user is None or user.is_superuser:
        return False
    profile = _profile(user)
    return profile is not None and not profile.email_verified


def mark_unverified(user):
    """Called right after self-registration."""
    from hostel.models import Profile
    Profile.objects.filter(user=user).update(email_verified=False, email_verified_at=None)


def build_link(request, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = token_generator.make_token(user)
    return request.build_absolute_uri(reverse('verify_email', kwargs={'uidb64': uid, 'token': token}))


def send_verification_email(request, user):
    """Stamp verification_sent_at, then email a fresh link. Returns (sent_ok, link).

    The stamp is written first because it is part of the token hash: older links
    stop working once a new one is sent.
    """
    from hostel.models import Profile

    Profile.objects.filter(user=user).update(verification_sent_at=timezone.now())
    link = build_link(request, user)
    hours = max(1, _timeout() // 3600)
    body = (
        f"Hello {user.get_full_name() or user.username},\n\n"
        f"Thanks for registering on UniAdmin (username: {user.username}).\n\n"
        f"Please confirm this is your email address by opening the link below:\n{link}\n\n"
        f"The link expires in {hours} hours. You can't sign in until your email is verified.\n"
        f"If you didn't create this account, you can ignore this email."
    )
    try:
        ok = send_notification('email_verification', "Verify your email address", body, [user.email],
                               related_user=user, fail_silently=False)
    except Exception as exc:
        logger.exception("Verification email failed for user %s", user.pk)
        # Same fallback as password reset: the link is still usable from the server console.
        print(f"[email-verification] Sending failed ({exc}). Verification link for {user.username}: {link}")
        ok = False
    return ok, link


def cooldown_remaining(user):
    """Seconds until another verification email may be sent (0 = allowed now)."""
    profile = _profile(user)
    if profile is None or profile.verification_sent_at is None:
        return 0
    elapsed = (timezone.now() - profile.verification_sent_at).total_seconds()
    return max(0, int(_cooldown() - elapsed))


def user_from_uidb64(uidb64):
    try:
        return User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        return None


def confirm(user):
    """Mark the account verified. Returns True if it changed."""
    from hostel.models import Profile

    updated = Profile.objects.filter(user=user, email_verified=False).update(
        email_verified=True, email_verified_at=timezone.now())
    return bool(updated)


def mask_email(address):
    """ali.raza@gmail.com -> al******@gmail.com"""
    local, _, domain = (address or '').partition('@')
    if not domain:
        return address or ''
    keep = local[:2] if len(local) > 2 else local[:1]
    return f"{keep}{'*' * max(3, len(local) - len(keep))}@{domain}"
