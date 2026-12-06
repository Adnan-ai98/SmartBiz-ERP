"""Security headers on API and HTML responses (NFR-02)."""

import pytest

pytestmark = pytest.mark.django_db


def test_api_responses_are_locked_down(client):
    r = client.get("/health/live/")
    assert r["X-Content-Type-Options"] == "nosniff"
    assert r["X-Frame-Options"] == "DENY"
    assert r["Referrer-Policy"] == "same-origin"
    assert "frame-ancestors 'none'" in r["Content-Security-Policy"]
    assert "camera=()" in r["Permissions-Policy"]


def test_api_data_is_not_cached(client):
    r = client.get("/api/v1/auth/me/")
    assert r.status_code == 401
    assert r["Cache-Control"] == "no-store"
    assert r["Content-Security-Policy"].startswith("default-src 'none'")


def test_html_pages_get_a_same_origin_csp(client):
    r = client.get("/admin/login/")
    assert r["Content-Security-Policy"].startswith("default-src 'self'")
