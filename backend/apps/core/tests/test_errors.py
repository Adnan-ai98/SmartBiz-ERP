"""Error envelope, request id and health endpoints."""

import pytest
from django.urls import path
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import BusinessRuleViolation


class _Boom(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        raise BusinessRuleViolation(
            "Only 3 available", code="insufficient_stock", details={"available": "3.0000"}
        )


class _In(serializers.Serializer):
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    lines = serializers.ListField(child=serializers.DictField(), required=False)


class _Validate(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        _In(data=request.data).is_valid(raise_exception=True)
        return Response({})


class _Crash(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        raise RuntimeError("secret internals")


class _Protected(APIView):
    def get(self, request):
        return Response({})


urlpatterns = [
    path("protected/", _Protected.as_view()),
    path("boom/", _Boom.as_view()),
    path("validate/", _Validate.as_view()),
    path("crash/", _Crash.as_view()),
]


@pytest.fixture
def local_urls(settings):
    settings.ROOT_URLCONF = __name__


def test_application_error_envelope(local_urls, client):
    r = client.get("/boom/", HTTP_X_REQUEST_ID="req-12345678")
    assert r.status_code == 409
    body = r.json()["error"]
    assert body["code"] == "insufficient_stock"
    assert body["message"] == "Only 3 available"
    assert body["details"] == {"available": "3.0000"}
    assert body["request_id"] == "req-12345678"
    assert r["X-Request-ID"] == "req-12345678"


def test_validation_error_envelope(local_urls, client):
    r = client.post("/validate/", {"quantity": "abc"}, content_type="application/json")
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert "quantity" in err["field_errors"]
    assert err["request_id"]


def test_unexpected_error_hides_internals(local_urls, client):
    from rest_framework.test import APIClient

    c = APIClient(raise_request_exception=False)
    r = c.get("/crash/")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "internal_error"
    assert "secret" not in r.content.decode()


def test_unauthenticated_envelope(db, local_urls, client):
    r = client.get("/protected/")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "not_authenticated"


def test_unsafe_request_id_is_replaced(db, client):
    r = client.get("/health/live/", HTTP_X_REQUEST_ID="<script>")
    assert r["X-Request-ID"] != "<script>"
    assert len(r["X-Request-ID"]) == 32


def test_health_ready(db, client):
    r = client.get("/health/ready/")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "checks": {"database": "ok", "cache": "ok"}}


def test_meta_is_public(db, client):
    r = client.get("/api/v1/meta/")
    assert r.status_code == 200
    assert r.json()["name"] == "SmartBiz ERP"
