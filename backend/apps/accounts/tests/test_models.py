import pytest
from django.db import IntegrityError

from apps.accounts.models import User


@pytest.mark.django_db
def test_email_is_normalised_and_login_is_case_insensitive():
    u = User.objects.create_user("  Aadi@Example.COM ", "Str0ng-pass-123")
    assert u.email == "aadi@example.com"
    assert User.objects.get_by_natural_key("AADI@example.com") == u
    assert u.check_password("Str0ng-pass-123")


@pytest.mark.django_db
def test_email_unique_ignoring_case():
    User.objects.create_user("x@example.com", "p")
    with pytest.raises(IntegrityError):
        User.objects.create_user("X@EXAMPLE.com", "p")


@pytest.mark.django_db
def test_uuid7_primary_key():
    u = User.objects.create_user("y@example.com", "p")
    assert u.pk.version == 7


def test_argon2_is_the_production_hasher():
    from config.settings import base

    assert base.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")


@pytest.mark.django_db
def test_superuser():
    su = User.objects.create_superuser("admin@example.com", "p")
    assert su.is_staff and su.is_superuser
