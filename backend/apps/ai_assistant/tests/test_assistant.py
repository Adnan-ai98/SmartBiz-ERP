"""AI assistant: tool registry and permissions, orchestrator with a fake model,
quotas, tenant scoping, deterministic forecasting and the provider adapters."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

import httpx
import pytest
import respx

from apps.ai_assistant import forecasting, llm
from apps.ai_assistant.llm import FakeAdapter, LLMResponse, ToolCallRequest
from apps.ai_assistant.models import Conversation, ToolCall, UsageDaily
from apps.ai_assistant.tools import REGISTRY, ToolContext, resolve_period, run_tool, tools_for
from apps.crm.models import Customer
from apps.organizations.models import Membership
from apps.organizations.rbac import effective_permissions
from tests.factories import OrganizationFactory, UserFactory
from tests.flows import opening_stock, service_invoice
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
AI = "/api/v1/ai"
TODAY = dt.date.today()


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def client(org, owner, auth_client):
    return auth_client(owner, org)


@pytest.fixture
def fake():
    adapter = FakeAdapter()
    llm.set_adapter_for_tests(adapter)
    yield adapter
    llm.set_adapter_for_tests(None)


def _perms(org, user):
    return effective_permissions(Membership.objects.get(organization=org, user=user))


def _call(name, **args):
    return LLMResponse(
        text="",
        tool_calls=[ToolCallRequest(f"c-{name}", name, args)],
        input_tokens=100,
        output_tokens=10,
    )


def _say(text):
    return LLMResponse(text=text, tool_calls=[], input_tokens=150, output_tokens=40)


def _conversation(client):
    r = client.post(f"{AI}/conversations/", {}, format="json")
    assert r.status_code == 201, r.data
    return r.data["id"]


# ------------------------------------------------------------------ registry
def test_v1_tool_catalogue_is_complete():
    assert set(REGISTRY) == {
        "get_sales_summary",
        "get_top_products",
        "get_top_customers",
        "get_inventory_status",
        "get_low_stock_items",
        "get_reorder_recommendations",
        "get_receivables_summary",
        "get_payables_summary",
        "get_profit_and_loss",
        "get_sales_forecast",
        "get_purchase_status",
    }
    for t in REGISTRY.values():
        assert t.schema().parameters["type"] == "object" and t.permissions


def test_tools_are_filtered_by_permissions(org, make_member, auth_client):
    rep = make_member(org, roles=["Sales Rep"])
    names = {t.name for t in tools_for(_perms(org, rep))}
    assert "get_sales_summary" in names and "get_inventory_status" in names
    assert "get_profit_and_loss" not in names and "get_receivables_summary" not in names
    r = auth_client(rep, org).get(f"{AI}/tools/")
    assert {t["name"] for t in r.data} == names
    viewer = auth_client(make_member(org, roles=["Viewer"]), org)
    assert viewer.get(f"{AI}/tools/").status_code == 403  # assistant not granted


def test_period_resolution():
    today = dt.date(2026, 3, 18)
    assert resolve_period({"period": "last_month"}, today) == (
        dt.date(2026, 2, 1),
        dt.date(2026, 2, 28),
    )
    assert resolve_period({}, today) == (dt.date(2026, 3, 1), today)
    assert resolve_period({"period": "last_week"}, today) == (
        dt.date(2026, 3, 9),
        dt.date(2026, 3, 15),
    )
    assert resolve_period({"from_date": dt.date(2026, 1, 5)}, today)[0] == dt.date(2026, 1, 5)


# ------------------------------------------------------------------ orchestrator
def test_answer_grounded_in_tool_result_with_sources(client, org, owner, fake):
    cust = Customer.objects.create(organization=org, code="C1", name="Crescent")
    service_invoice(org, owner, cust, "1500")
    fake.script = [
        _call("get_sales_summary", period="this_month"),
        _say("Revenue this month is 1500.00."),
    ]
    conv = _conversation(client)
    r = client.post(
        f"{AI}/conversations/{conv}/messages/", {"content": "How were sales?"}, format="json"
    )
    assert r.status_code == 201, r.data
    assert r.data["content"] == "Revenue this month is 1500.00."
    assert r.data["sources"][0].startswith("Sales summary, ")
    [tc] = r.data["tool_calls"]
    assert tc["tool"] == "get_sales_summary" and tc["status"] == "ok"
    # the model saw the tool result as data, with the real figure
    tool_msg = fake.calls[1]["messages"][-1]
    assert tool_msg.role == "tool" and json.loads(tool_msg.content)["data"]["revenue"] == "1500.00"
    # system prompt pins date, timezone and currency
    assert TODAY.isoformat() in fake.calls[0]["messages"][0].content
    assert org.base_currency in fake.calls[0]["messages"][0].content
    usage = UsageDaily.objects.get(organization=org)
    assert (usage.requests, usage.input_tokens, usage.output_tokens) == (1, 250, 50)
    detail = client.get(f"{AI}/conversations/{conv}/").data
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["title"] == "How were sales?"


def test_permission_is_rechecked_when_the_model_asks(org, make_member, auth_client, fake):
    rep = make_member(org, roles=["Sales Rep"])
    c = auth_client(rep, org)
    fake.script = [_call("get_profit_and_loss"), _say("I can't see that.")]
    conv = _conversation(c)
    r = c.post(f"{AI}/conversations/{conv}/messages/", {"content": "profit?"}, format="json")
    assert r.status_code == 201
    assert r.data["tool_calls"][0]["status"] == "denied"
    assert "get_profit_and_loss" not in fake.calls[0]["tools"]  # never offered either
    assert "permission" in json.loads(fake.calls[1]["messages"][-1].content)["error"]


def test_invalid_arguments_go_back_to_the_model(client, fake):
    fake.script = [_call("get_top_products", limit=500), _say("ok")]
    conv = _conversation(client)
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "top"}, format="json")
    assert r.data["tool_calls"][0]["status"] == "error"


def test_at_most_five_tool_rounds(client, fake):
    fake.script = [_call("get_low_stock_items") for _ in range(10)]
    conv = _conversation(client)
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "loop"}, format="json")
    assert r.status_code == 201
    assert len(r.data["tool_calls"]) == 5
    assert fake.calls[-1]["tools"] == []  # final round offers no tools
    assert "couldn't finish" in r.data["content"]


def test_daily_quota(client, org, owner, fake, settings):
    settings.AI_DAILY_TOKEN_QUOTA = 100
    UsageDaily.objects.create(
        organization=org, user=owner, day=TODAY, input_tokens=90, output_tokens=20
    )
    conv = _conversation(client)
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "hi"}, format="json")
    assert r.status_code == 429 and r.data["error"]["code"] == "ai_quota_exceeded"
    assert r.data["error"]["details"]["scope"] == "organization"


def test_per_user_daily_quota(client, org, owner, fake, settings):
    settings.AI_DAILY_TOKEN_QUOTA = 0  # no organization limit
    settings.AI_USER_DAILY_TOKEN_QUOTA = 100
    other = UserFactory()
    UsageDaily.objects.create(
        organization=org, user=other, day=TODAY, input_tokens=500, output_tokens=500
    )
    fake.script = [_say("fine")]
    conv = _conversation(client)
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "hi"}, format="json")
    assert r.status_code == 201  # someone else's usage doesn't count against me
    UsageDaily.objects.filter(user=owner).update(input_tokens=100)
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "hi"}, format="json")
    assert r.status_code == 429
    assert r.data["error"]["details"]["scope"] == "user"
    assert "You have used" in r.data["error"]["message"]


def test_tools_only_ever_read_the_requesting_org(client, org, owner, fake):
    other = OrganizationFactory()
    cust = Customer.objects.create(organization=other, code="X", name="Other")
    service_invoice(other, owner, cust, "99999")
    fake.script = [_call("get_sales_summary", period="this_month"), _say("done")]
    conv = _conversation(client)
    client.post(f"{AI}/conversations/{conv}/messages/", {"content": "sales"}, format="json")
    data = json.loads(fake.calls[1]["messages"][-1].content)["data"]
    assert data["revenue"] == "0" or D(data["revenue"]) == 0
    assert all(tc.organization_id == org.pk for tc in ToolCall.objects.all())


def test_conversations_are_private(client, org, make_member, auth_client, fake):
    conv = _conversation(client)
    other = auth_client(make_member(org, roles=["Sales Manager"]), org)
    assert other.get(f"{AI}/conversations/{conv}/").status_code == 404
    assert other.get(f"{AI}/conversations/").data["count"] == 0
    assert client.delete(f"{AI}/conversations/{conv}/").status_code == 204


def test_unconfigured_provider_is_503(client, settings):
    settings.AI_PROVIDER = ""
    conv = _conversation(client)
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "hi"}, format="json")
    assert r.status_code == 503 and r.data["error"]["code"] == "assistant_unavailable"


def test_usage_endpoint_needs_view_usage(client, org, make_member, auth_client):
    r = client.get(f"{AI}/usage/")
    assert r.status_code == 200 and "today_totals" in r.data
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    assert rep.get(f"{AI}/usage/").status_code == 403


def test_local_adapter_answers_offline(client, org, owner, settings):
    settings.AI_PROVIDER = "local"
    paper = make_product(org, sku="A4", name="A4 paper", reorder_level=10, reorder_quantity=50)
    opening_stock(org, paper, "3", "10")
    conv = _conversation(client)
    r = client.post(
        f"{AI}/conversations/{conv}/messages/",
        {"content": "Which items are low stock?"},
        format="json",
    )
    assert r.status_code == 201, r.data
    assert r.data["tool_calls"][0]["tool"] == "get_low_stock_items"
    assert "A4 paper" in r.data["content"] and r.data["sources"] == ["Low-stock items, today"]
    r = client.post(f"{AI}/conversations/{conv}/messages/", {"content": "hello"}, format="json")
    assert r.data["tool_calls"] == [] and "I can answer" in r.data["content"]


# ------------------------------------------------------------------ tools on real data
def test_every_tool_runs_for_an_owner(org, owner):
    ctx = ToolContext(org, owner, _perms(org, owner), TODAY)
    for name in REGISTRY:
        result = run_tool(ctx, name, {})
        assert isinstance(result.data, dict) and result.source, name


# ------------------------------------------------------------------ forecasting
def test_holt_follows_a_linear_trend():
    series = [100.0 + 10 * i for i in range(20)]
    out = forecasting.forecast(series, 3)
    assert out["status"] == "ok" and out["method"] == "holt"
    assert [round(p["value"]) for p in out["forecast"]] == [300, 310, 320]
    assert out["mae"] < 1


def test_short_history_uses_moving_average_or_refuses():
    assert forecasting.forecast([1, 2, 3], 2)["status"] == "insufficient_history"
    out = forecasting.forecast([10, 12, 11, 13, 12], 2)
    assert out["method"] == "moving_average" and out["forecast"][0]["value"] == 12.0
    assert out["forecast"][0]["low"] <= 12 <= out["forecast"][0]["high"]


def test_sales_forecast_from_invoices(org, owner):
    cust = Customer.objects.create(organization=org, code="C", name="C")
    prod = make_product(org, sku="SVC", name="Svc", product_type="service")
    for weeks_ago in range(1, 11):
        day = TODAY - dt.timedelta(days=7 * weeks_ago)
        service_invoice(
            org, owner, cust, str(1000 + 50 * (10 - weeks_ago)), invoice_date=day, product=prod
        )
    out = forecasting.sales_forecast(org, TODAY, horizon=2)
    assert out["status"] == "ok" and len(out["forecast"]) == 2
    assert out["forecast"][0]["value"] > 0 and isinstance(out["mae"], D)


def test_reorder_recommendation_formula(org, owner):
    paper = make_product(org, sku="A4", name="A4", reorder_level=5, reorder_quantity=20)
    opening_stock(org, paper, "4", "10")
    out = forecasting.reorder_recommendations(org, TODAY)
    [rec] = out["recommendations"]
    assert rec["below_reorder_level"] and rec["suggested_quantity"] == 20  # one reorder lot


# ------------------------------------------------------------------ provider adapters
@respx.mock
def test_openai_adapter_translates_tool_calls():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_sales_summary",
                                        "arguments": '{"period": "last_month"}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
            },
        )
    )
    a = llm.OpenAIAdapter("some-model", "key")
    out = a.chat(
        messages=[llm.ChatMessage("user", "sales?")],
        tools=[REGISTRY["get_sales_summary"].schema()],
        temperature=0.2,
        max_output_tokens=100,
    )
    assert out.tool_calls[0].name == "get_sales_summary"
    assert out.tool_calls[0].arguments == {"period": "last_month"}
    assert (out.input_tokens, out.output_tokens) == (12, 3)


@respx.mock
def test_provider_errors_become_assistant_unavailable(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(503))
    with pytest.raises(llm.AssistantUnavailable):
        llm.OpenAIAdapter("m", "k").chat(
            messages=[llm.ChatMessage("user", "x")], tools=[], temperature=0.2, max_output_tokens=10
        )


def test_adapter_factory(settings):
    settings.AI_PROVIDER = "openai"
    settings.AI_MODEL, settings.AI_API_KEY = "", ""
    with pytest.raises(llm.AssistantUnavailable):
        llm.get_adapter()
    settings.AI_MODEL, settings.AI_API_KEY = "m", "k"
    assert isinstance(llm.get_adapter(), llm.OpenAIAdapter)
    settings.AI_PROVIDER = "local"
    assert isinstance(llm.get_adapter(), llm.LocalAdapter)
    settings.AI_PROVIDER = "something-else"
    with pytest.raises(llm.AssistantUnavailable):
        llm.get_adapter()


def test_conversation_model_str(org, owner):
    assert str(Conversation(organization=org, user=owner, title="Hi")) == "Hi"


def test_local_router_uses_the_first_period_named() -> None:
    from apps.ai_assistant.llm import _period_args

    assert _period_args("How were sales this month compared with last month?") == {
        "period": "this_month"
    }
    assert _period_args("Sales last month vs this month") == {"period": "last_month"}
    assert _period_args("How are sales?") == {}
