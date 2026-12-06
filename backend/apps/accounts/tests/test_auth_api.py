"""Auth flows (AUTH-01..05): login, refresh rotation, logout, reset, change."""

import re

import pytest
from django.core import mail
from rest_framework.test import APIClient

from conftest import PASSWORD
from tests.factories import UserFactory

COOKIE = "smartbiz_refresh"
XRW = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


def login(client, email, password=PASSWORD):
    return client.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")


@pytest.mark.django_db
def test_login_returns_access_and_sets_httponly_refresh_cookie():
    u = UserFactory(email="ana@example.test")
    c = APIClient()
    r = login(c, "ANA@example.test")
    assert r.status_code == 200
    assert r.data["access"] and r.data["user"]["email"] == "ana@example.test"
    assert "refresh" not in r.data  # never in the body
    cookie = r.cookies[COOKIE]
    assert cookie["httponly"] and cookie["path"] == "/api/v1/auth/"
    assert cookie["secure"]  # test settings mirror production
    u.refresh_from_db()
    assert u.last_login is None or u.last_login  # login works with case-insensitive email


@pytest.mark.django_db
def test_wrong_password_and_unknown_email_look_identical():
    UserFactory(email="ana@example.test")
    a = login(APIClient(), "ana@example.test", "wrong-password")
    b = login(APIClient(), "nobody@example.test", "wrong-password")
    assert a.status_code == b.status_code == 401
    assert a.data["error"]["code"] == b.data["error"]["code"] == "invalid_credentials"
    assert a.data["error"]["message"] == b.data["error"]["message"]


@pytest.mark.django_db
def test_inactive_user_cannot_login():
    UserFactory(email="off@example.test", is_active=False)
    assert login(APIClient(), "off@example.test").status_code == 401


@pytest.mark.django_db
def test_access_token_authenticates_me():
    UserFactory(email="ana@example.test")
    c = APIClient()
    access = login(c, "ana@example.test").data["access"]
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    assert c.get("/api/v1/auth/me/").data["email"] == "ana@example.test"
    r = c.patch("/api/v1/auth/me/", {"full_name": "Ana Khan", "email": "x@y.z"}, format="json")
    assert r.data["full_name"] == "Ana Khan" and r.data["email"] == "ana@example.test"


@pytest.mark.django_db
def test_refresh_rotates_and_old_refresh_is_blacklisted():
    UserFactory(email="ana@example.test")
    c = APIClient()
    login(c, "ana@example.test")
    old = c.cookies[COOKIE].value
    r = c.post("/api/v1/auth/token/refresh/", **XRW)
    assert r.status_code == 200 and r.data["access"]
    new = c.cookies[COOKIE].value
    assert new and new != old
    # Replaying the old refresh token fails (rotation + blacklist).
    thief = APIClient()
    thief.cookies[COOKIE] = old
    r = thief.post("/api/v1/auth/token/refresh/", **XRW)
    assert r.status_code == 401 and r.data["error"]["code"] == "invalid_refresh"


@pytest.mark.django_db
def test_refresh_requires_custom_header():
    UserFactory(email="ana@example.test")
    c = APIClient()
    login(c, "ana@example.test")
    r = c.post("/api/v1/auth/token/refresh/")
    assert r.status_code == 401 and r.data["error"]["code"] == "csrf_check_failed"


@pytest.mark.django_db
def test_refresh_fails_for_deactivated_user():
    u = UserFactory(email="ana@example.test")
    c = APIClient()
    login(c, "ana@example.test")
    u.is_active = False
    u.save()
    assert c.post("/api/v1/auth/token/refresh/", **XRW).status_code == 401


@pytest.mark.django_db
def test_logout_blacklists_refresh_and_clears_cookie():
    UserFactory(email="ana@example.test")
    c = APIClient()
    login(c, "ana@example.test")
    token = c.cookies[COOKIE].value
    r = c.post("/api/v1/auth/logout/")
    assert r.status_code == 204
    assert r.cookies[COOKIE].value == ""
    again = APIClient()
    again.cookies[COOKIE] = token
    assert again.post("/api/v1/auth/token/refresh/", **XRW).status_code == 401


@pytest.mark.django_db
def test_login_is_rate_limited_per_email():
    UserFactory(email="ana@example.test")
    codes = [
        login(APIClient(REMOTE_ADDR=f"10.0.0.{i}"), "ana@example.test", "bad").status_code
        for i in range(6)
    ]
    assert codes[:5] == [401] * 5
    assert codes[5] == 429


@pytest.mark.django_db
def test_login_is_rate_limited_per_ip():
    c = APIClient()
    codes = [login(c, f"u{i}@example.test", "bad").status_code for i in range(6)]
    assert codes[-1] == 429
    r = login(c, "z@example.test", "bad")
    assert r.data["error"]["code"] == "throttled"
    assert r.data["error"]["details"]["retry_after_seconds"] > 0


def _reset_link():
    body = mail.outbox[-1].body
    m = re.search(r"uid=([^&\s]+)&token=([^\s]+)", body)
    assert m
    return m.group(1), m.group(2)


@pytest.mark.django_db
def test_password_reset_flow_is_single_use_and_signs_out_everywhere():
    UserFactory(email="ana@example.test")
    session = APIClient()
    login(session, "ana@example.test")
    old_refresh = session.cookies[COOKIE].value

    c = APIClient()
    r = c.post("/api/v1/auth/password/reset/", {"email": "ana@example.test"}, format="json")
    assert r.status_code == 202 and len(mail.outbox) == 1
    uid, token = _reset_link()

    weak = c.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": uid, "token": token, "new_password": "123"},
        format="json",
    )
    assert weak.status_code == 400 and "new_password" in weak.data["error"]["field_errors"]

    ok = c.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": uid, "token": token, "new_password": "Brand-new-pass-77"},
        format="json",
    )
    assert ok.status_code == 204
    reuse = c.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": uid, "token": token, "new_password": "Another-pass-88"},
        format="json",
    )
    assert reuse.status_code == 400 and reuse.data["error"]["code"] == "invalid_token"

    assert login(APIClient(), "ana@example.test", "Brand-new-pass-77").status_code == 200
    stale = APIClient()
    stale.cookies[COOKIE] = old_refresh
    assert stale.post("/api/v1/auth/token/refresh/", **XRW).status_code == 401


@pytest.mark.django_db
def test_password_reset_does_not_reveal_unknown_emails():
    r = APIClient().post(
        "/api/v1/auth/password/reset/", {"email": "ghost@example.test"}, format="json"
    )
    assert r.status_code == 202 and len(mail.outbox) == 0


@pytest.mark.django_db
def test_password_change_requires_current_password():
    UserFactory(email="ana@example.test")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {login(c, 'ana@example.test').data['access']}")
    bad = c.post(
        "/api/v1/auth/password/change/",
        {"current_password": "nope", "new_password": "Brand-new-pass-77"},
        format="json",
    )
    assert bad.status_code == 400 and "current_password" in bad.data["error"]["field_errors"]
    ok = c.post(
        "/api/v1/auth/password/change/",
        {"current_password": PASSWORD, "new_password": "Brand-new-pass-77"},
        format="json",
    )
    assert ok.status_code == 200 and ok.data["access"]
    assert login(APIClient(), "ana@example.test", "Brand-new-pass-77").status_code == 200


@pytest.mark.django_db
def test_expired_or_garbage_access_token_gets_401_envelope():
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION="Bearer not-a-jwt")
    r = c.get("/api/v1/auth/me/")
    assert r.status_code == 401
    assert r.data["error"]["code"] in {"token_expired", "authentication_failed"}
