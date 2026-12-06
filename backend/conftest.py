import pytest
from rest_framework.test import APIClient

from tests.factories import OrganizationFactory, UserFactory


@pytest.fixture(autouse=True)
def _clear_cache():
    """Throttle counters and permission caches must not leak between tests."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


PASSWORD = "Str0ng-pass-123"


@pytest.fixture
def make_member(db):
    """make_member(org, roles=["Admin"], owner=False) -> user with membership."""
    from apps.organizations.models import Membership, Role

    def _make(org, roles=(), owner=False, user=None, status="active"):
        user = user or UserFactory()
        m = Membership.objects.create(user=user, organization=org, is_owner=owner, status=status)
        if roles:
            m.roles.set(Role.objects.filter(organization=org, name__in=roles))
        return user

    return _make


@pytest.fixture
def auth_client():
    """auth_client(user, org=None) -> APIClient with Bearer token and org header."""
    from rest_framework_simplejwt.tokens import RefreshToken

    def _make(user, org=None):
        c = APIClient()
        c.credentials(
            HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}",
            **({"HTTP_X_ORGANIZATION_ID": str(org.pk)} if org else {}),
        )
        return c

    return _make


@pytest.fixture
def user(db):
    return UserFactory()


@pytest.fixture
def org_a(db):
    return OrganizationFactory(name="Org A")


@pytest.fixture
def org_b(db):
    return OrganizationFactory(name="Org B")
