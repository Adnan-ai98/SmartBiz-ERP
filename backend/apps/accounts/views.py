"""
Auth endpoints that only need the User (login, refresh, logout, passwords, me).

Endpoints that combine users with organizations (register, my organizations,
my permissions, invitations) live in ``apps.organizations`` so dependencies
keep pointing one way: organizations -> accounts -> core.
"""

from __future__ import annotations

import contextlib

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.exceptions import ApplicationError
from apps.core.middleware import get_request_id

from . import services
from .models import User
from .serializers import (
    AccessSerializer,
    AuthResponseSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetSerializer,
    UserSerializer,
)
from .throttles import LoginEmailThrottle, LoginIPThrottle, PasswordResetThrottle
from .tokens import clear_refresh_cookie, issue_tokens, set_refresh_cookie


class InvalidRefresh(ApplicationError):
    status_code = 401
    code = "invalid_refresh"
    default_message = "Your session has ended. Please sign in again."


def auth_response(user: User, *, status_code: int = 200) -> Response:
    access, refresh = issue_tokens(user)
    response = Response({"access": access, "user": UserSerializer(user).data}, status=status_code)
    set_refresh_cookie(response, refresh)
    return response


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [LoginIPThrottle, LoginEmailThrottle]

    @extend_schema(request=LoginSerializer, responses={200: AuthResponseSerializer})
    def post(self, request: Request) -> Response:
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = services.login(**s.validated_data)
        return auth_response(user)


class RefreshView(APIView):
    """Rotate the refresh cookie and return a new access token.

    Requires ``X-Requested-With: XMLHttpRequest``. A plain cross-site form post
    cannot set custom headers, so this blocks CSRF-style refresh attempts even
    though the cookie is sent automatically.
    """

    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(request=None, responses={200: AccessSerializer})
    def post(self, request: Request) -> Response:
        if request.headers.get("X-Requested-With") != "XMLHttpRequest":
            raise InvalidRefresh("Missing X-Requested-With header.", code="csrf_check_failed")
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if not raw:
            raise InvalidRefresh()
        s = TokenRefreshSerializer(data={"refresh": raw})
        try:
            s.is_valid(raise_exception=True)
        except Exception:  # expired, blacklisted, malformed, or user inactive
            response = Response(
                {
                    "error": {
                        "code": InvalidRefresh.code,
                        "message": InvalidRefresh.default_message,
                        "details": {},
                        "field_errors": {},
                        "request_id": get_request_id(),
                    }
                },
                status=401,
            )
            clear_refresh_cookie(response)  # stop the browser re-sending a dead token
            return response
        response = Response({"access": s.validated_data["access"]})
        set_refresh_cookie(response, s.validated_data["refresh"])
        return response


class LogoutView(APIView):
    permission_classes = [AllowAny]  # works even with an expired access token

    @extend_schema(request=None, responses={204: None})
    def post(self, request: Request) -> Response:
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if raw:
            with contextlib.suppress(TokenError):  # already invalid: nothing to revoke
                RefreshToken(raw).blacklist()  # type: ignore[arg-type]
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_refresh_cookie(response)
        return response


class PasswordResetView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [PasswordResetThrottle]

    @extend_schema(request=PasswordResetSerializer, responses={202: None})
    def post(self, request: Request) -> Response:
        s = PasswordResetSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.request_password_reset(email=s.validated_data["email"])
        # Always 202: the response never reveals whether the email exists.
        return Response(
            {"detail": "If an account exists for that email, a reset link is on its way."},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [PasswordResetThrottle]

    @extend_schema(request=PasswordResetConfirmSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        s = PasswordResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.confirm_password_reset(**s.validated_data)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=PasswordChangeSerializer, responses={200: AuthResponseSerializer})
    def post(self, request: Request) -> Response:
        s = PasswordChangeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.change_password(user=request.user, **s.validated_data)  # type: ignore[arg-type]
        # All old sessions were revoked; give this one a fresh token pair.
        return auth_response(request.user)  # type: ignore[arg-type]


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: UserSerializer})
    def get(self, request: Request) -> Response:
        return Response(UserSerializer(request.user).data)

    @extend_schema(request=UserSerializer, responses={200: UserSerializer})
    def patch(self, request: Request) -> Response:
        s = UserSerializer(request.user, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        user = services.update_profile(
            user=request.user,  # type: ignore[arg-type]
            full_name=s.validated_data.get("full_name", request.user.full_name),  # type: ignore[union-attr]
        )
        return Response(UserSerializer(user).data)
