"""TenantModel helpers keep data inside its organization."""

import pytest
from django.db import IntegrityError
from rest_framework import serializers

from apps.core.exceptions import NotFound
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField
from tests.tenancy_testapp.models import Gadget, Widget


@pytest.mark.django_db
def test_for_org_only_returns_own_rows(org_a, org_b):
    Widget.objects.create(organization=org_a, name="A1")
    Widget.objects.create(organization=org_a, name="A2")
    Widget.objects.create(organization=org_b, name="B1")
    assert set(Widget.objects.for_org(org_a).values_list("name", flat=True)) == {"A1", "A2"}
    assert list(Widget.objects.for_org(org_b.pk).values_list("name", flat=True)) == ["B1"]


@pytest.mark.django_db
def test_for_org_requires_an_org():
    with pytest.raises(ValueError):
        Widget.objects.for_org(None)


@pytest.mark.django_db
def test_business_keys_unique_per_org_not_globally(org_a, org_b):
    Widget.objects.create(organization=org_a, name="Same")
    Widget.objects.create(organization=org_b, name="Same")  # fine: other tenant
    with pytest.raises(IntegrityError):
        Widget.objects.create(organization=org_a, name="Same")


@pytest.mark.django_db
def test_tenant_model_uses_uuid7(org_a):
    assert Widget.objects.create(organization=org_a, name="x").pk.version == 7


class GadgetSerializer(serializers.Serializer):
    widget = TenantPrimaryKeyRelatedField(queryset=Widget.objects.all())


@pytest.mark.django_db
def test_related_field_rejects_other_tenants_id(org_a, org_b):
    mine = Widget.objects.create(organization=org_a, name="mine")
    theirs = Widget.objects.create(organization=org_b, name="theirs")

    ok = GadgetSerializer(data={"widget": str(mine.pk)}, context={"organization": org_a})
    assert ok.is_valid(), ok.errors

    bad = GadgetSerializer(data={"widget": str(theirs.pk)}, context={"organization": org_a})
    assert not bad.is_valid()
    # Same message as a random UUID: does not reveal the row exists.
    assert "does not exist" in str(bad.errors["widget"][0])


@pytest.mark.django_db
def test_related_field_fails_closed_without_org(org_a):
    w = Widget.objects.create(organization=org_a, name="w")
    assert not GadgetSerializer(data={"widget": str(w.pk)}, context={}).is_valid()


@pytest.mark.django_db
def test_assert_same_org(org_a, org_b):
    w_a = Widget.objects.create(organization=org_a, name="a")
    w_b = Widget.objects.create(organization=org_b, name="b")
    g = Gadget(organization=org_a, widget=w_a)
    g.assert_same_org(w_a)
    with pytest.raises(NotFound):
        g.assert_same_org(w_b)
