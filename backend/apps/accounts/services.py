"""Account services: login, password reset and change."""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from apps.core.exceptions import ApplicationError, ValidationFailed

from .models import User
from .tokens import revoke_all_refresh_tokens

logger = logging.getLogger("smartbiz.auth")


class InvalidCredentials(ApplicationError):
    status_code = 401
    code = "invalid_credentials"
    default_message = "Email or password is incorrect."


class InvalidResetToken(ApplicationError):
    status_code = 400
    code = "invalid_token"
    default_message = "This reset link is invalid or has expired. Request a new one."


def login(*, email: str, password: str) -> User:
    user = authenticate(username=email.strip().lower(), password=password)
    if user is None or not user.is_active:
        # Same error for "no such user" and "wrong password" (no enumeration).
        logger.warning("login_failed", extra={"email": email.strip().lower()[:254]})
        raise InvalidCredentials()
    return user  # type: ignore[return-value]


def check_password_strength(
    password: str, user: User | None = None, field: str = "password"
) -> None:
    try:
        validate_password(password, user=user)
    except ValidationError as exc:
        raise ValidationFailed(field_errors={field: list(exc.messages)}) from exc


def request_password_reset(*, email: str) -> None:
    """Email a single-use reset link if the account exists. Silent otherwise.

    Django's token generator hashes the user's current password hash and last
    login into the token, so the link stops working once it has been used (the
    password changed) and after PASSWORD_RESET_TIMEOUT.
    """
    user = User.objects.filter(email__iexact=email.strip(), is_active=True).first()
    if user is None or not user.has_usable_password():
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    link = f"{settings.FRONTEND_URL}/reset-password?uid={uid}&token={token}"
    send_mail(
        subject="Reset your SmartBiz ERP password",
        message=(
            f"Hello {user.get_short_name()},\n\n"
            f"Use this link to choose a new password (valid for a limited time, once):\n{link}\n\n"
            "If you didn't ask for this, you can ignore this email."
        ),
        from_email=None,
        recipient_list=[user.email],
    )


@transaction.atomic
def confirm_password_reset(*, uid: str, token: str, new_password: str) -> User:
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError, ValidationError) as exc:
        raise InvalidResetToken() from exc
    if not default_token_generator.check_token(user, token):
        raise InvalidResetToken()
    check_password_strength(new_password, user, field="new_password")
    user.set_password(new_password)
    user.save(update_fields=["password"])
    revoke_all_refresh_tokens(user)  # sign out everywhere
    return user


@transaction.atomic
def change_password(*, user: User, current_password: str, new_password: str) -> None:
    if not user.check_password(current_password):
        raise ValidationFailed(
            field_errors={"current_password": ["Current password is incorrect."]}
        )
    check_password_strength(new_password, user, field="new_password")
    user.set_password(new_password)
    user.save(update_fields=["password"])
    revoke_all_refresh_tokens(user)


def update_profile(*, user: User, full_name: str) -> User:
    user.full_name = full_name.strip()
    user.save(update_fields=["full_name"])
    return user
