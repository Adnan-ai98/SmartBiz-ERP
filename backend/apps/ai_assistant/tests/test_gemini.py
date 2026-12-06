"""Gemini adapter (google-genai SDK) and provider fallback.

No test calls Google: the SDK client is replaced by ``FakeClient``, which
records each request and replays scripted ``GenerateContentResponse`` objects
or raises the SDK's own error types.
"""

from __future__ import annotations

import logging

import httpx
import pytest
from google.genai import errors, types

from apps.ai_assistant import llm
from apps.ai_assistant.gemini import DEFAULT_MODEL, GeminiAdapter
from apps.ai_assistant.models import Message, ToolCall, UsageDaily
from apps.ai_assistant.tools import REGISTRY
from tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db
AI = "/api/v1/ai"
SECRET = "AIza-test-secret-key-never-logged"


class _Models:
    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []

    def generate_content(self, *, model, contents, config):
        self.requests.append({"model": model, "contents": contents, "config": config})
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class FakeClient:
    def __init__(self, *script):
        self.models = _Models(script)


def _resp(*parts, tin=20, tout=5, thoughts=0, finish=None):
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=list(parts)), finish_reason=finish
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=tin, candidates_token_count=tout, thoughts_token_count=thoughts
        ),
    )


def _call_part(name, args=None, sig=b"sig-1"):
    return types.Part(
        function_call=types.FunctionCall(name=name, args=args or {}), thought_signature=sig
    )


def _text(t):
    return types.Part(text=t)


def _client_error(code):
    return errors.ClientError(code, {"error": {"code": code, "message": "x", "status": "X"}})


def _server_error(code=503):
    return errors.ServerError(code, {"error": {"code": code, "message": "x", "status": "X"}})


def _chat(adapter, tools=()):
    return adapter.chat(
        messages=[llm.ChatMessage("system", "rules"), llm.ChatMessage("user", "low stock?")],
        tools=[REGISTRY[t].schema() for t in tools],
        temperature=0.2,
        max_output_tokens=100,
    )


# ------------------------------------------------------------------ adapter unit tests
def test_translates_tools_and_parses_function_call():
    fake = FakeClient(_resp(_call_part("get_low_stock_items", {"limit": 5}), thoughts=7))
    out = _chat(GeminiAdapter("gemini-x", SECRET, client=fake), tools=["get_low_stock_items"])
    call = out.tool_calls[0]
    assert (call.name, call.arguments) == ("get_low_stock_items", {"limit": 5})
    assert (out.input_tokens, out.output_tokens) == (20, 12)  # thinking tokens count as output
    req = fake.models.requests[0]
    assert req["model"] == "gemini-x"
    assert req["config"].system_instruction == "rules"
    assert req["config"].automatic_function_calling.disable is True
    decl = req["config"].tools[0].function_declarations[0]
    assert decl.name == "get_low_stock_items" and decl.parameters_json_schema["type"] == "object"
    assert [c.role for c in req["contents"]] == ["user"]


def test_thought_signature_is_sent_back_with_the_tool_result():
    fake = FakeClient(
        _resp(_call_part("get_low_stock_items", sig=b"opaque-signature")),
        _resp(_text("Two items are low.")),
    )
    a = GeminiAdapter("m", SECRET, client=fake)
    first = _chat(a, tools=["get_low_stock_items"])
    msgs = [
        llm.ChatMessage("user", "low stock?"),
        llm.ChatMessage("assistant", "", tool_calls=first.tool_calls),
        llm.ChatMessage(
            "tool", '{"source": "Inventory", "data": {"items": []}}', name="get_low_stock_items"
        ),
    ]
    out = a.chat(messages=msgs, tools=[], temperature=0.2, max_output_tokens=50)
    assert out.text == "Two items are low." and out.tool_calls == []
    contents = fake.models.requests[1]["contents"]
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1].parts[0].thought_signature == b"opaque-signature"
    fr = contents[2].parts[0].function_response
    assert fr.name == "get_low_stock_items" and fr.response["source"] == "Inventory"
    assert fake.models.requests[1]["config"].tools is None


def test_history_without_raw_part_and_non_json_tool_output():
    fake = FakeClient(_resp(_text("ok")))
    msgs = [
        llm.ChatMessage(
            "assistant",
            "checking",
            tool_calls=[llm.ToolCallRequest("c1", "get_low_stock_items", {})],
        ),
        llm.ChatMessage("tool", "not json", name="get_low_stock_items"),
        llm.ChatMessage("tool", "[1, 2]", name="get_low_stock_items"),
    ]
    GeminiAdapter("m", SECRET, client=fake).chat(
        messages=msgs, tools=[], temperature=0, max_output_tokens=10
    )
    c = fake.models.requests[0]["contents"]
    assert (
        c[0].parts[0].text == "checking"
        and c[0].parts[1].function_call.name == "get_low_stock_items"
    )
    assert c[1].parts[0].function_response.response == {"content": "not json"}
    assert c[2].parts[0].function_response.response == {"content": [1, 2]}


def test_thought_parts_are_not_shown_as_answer_text():
    thought = types.Part(text="internal reasoning", thought=True)
    out = _chat(GeminiAdapter("m", SECRET, client=FakeClient(_resp(thought, _text("Answer")))))
    assert out.text == "Answer"


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (_client_error(429), "rate_limited"),
        (_client_error(401), "auth"),
        (_client_error(403), "auth"),
        (_client_error(400), "bad_request"),
        (_client_error(404), "bad_request"),
        (_server_error(500), "server"),
        (_server_error(503), "server"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (TimeoutError(), "timeout"),
        (httpx.ConnectError("down"), "server"),
    ],
)
def test_provider_failures_are_classified(exc, kind):
    with pytest.raises(llm.ProviderError) as info:
        _chat(GeminiAdapter("m", SECRET, client=FakeClient(exc)))
    assert info.value.kind == kind


@pytest.mark.parametrize(
    "resp",
    [
        types.GenerateContentResponse(candidates=[]),
        _resp(),  # no text, no calls, normal finish
        _resp(types.Part(function_call=types.FunctionCall(name="", args={}))),
    ],
)
def test_unusable_answers_are_invalid_response(resp):
    with pytest.raises(llm.ProviderError) as info:
        _chat(GeminiAdapter("m", SECRET, client=FakeClient(resp)))
    assert info.value.kind == "invalid_response"


def test_blocked_prompt_and_safety_stop_become_a_polite_refusal():
    blocked = types.GenerateContentResponse(
        candidates=[],
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        ),
    )
    safety = _resp(finish=types.FinishReason.SAFETY)
    for r in (blocked, safety):
        out = _chat(GeminiAdapter("m", SECRET, client=FakeClient(r)))
        assert out.text == "I can't help with that request." and out.tool_calls == []


def test_errors_never_log_the_key(caplog):
    caplog.set_level(logging.DEBUG)
    for exc in (_client_error(401), _server_error(), httpx.ReadTimeout("t")):
        with pytest.raises(llm.ProviderError) as info:
            _chat(GeminiAdapter("m", SECRET, client=FakeClient(exc)))
        assert SECRET not in str(info.value) and info.value.__cause__ is None
    assert SECRET not in caplog.text


def test_real_client_is_built_with_timeout_and_retries():
    a = GeminiAdapter("", SECRET, timeout_seconds=12)
    assert a.model == DEFAULT_MODEL
    opts = a._client._api_client._http_options
    assert opts.timeout == 12_000 and opts.retry_options.attempts == 3
    assert 429 in opts.retry_options.http_status_codes


# ------------------------------------------------------------------ factory
def test_factory_uses_gemini_settings(settings):
    settings.AI_PROVIDER = "gemini"
    settings.GEMINI_API_KEY, settings.GEMINI_MODEL = SECRET, "gemini-test-flash"
    settings.AI_FALLBACK_TO_LOCAL = True
    a = llm.get_adapter()
    assert isinstance(a, llm.FallbackAdapter) and isinstance(a.primary, GeminiAdapter)
    assert (a.provider, a.model) == ("gemini", "gemini-test-flash")
    settings.AI_FALLBACK_TO_LOCAL = False
    assert isinstance(llm.get_adapter(), llm.StrictAdapter)


def test_factory_without_key(settings):
    settings.AI_PROVIDER, settings.GEMINI_API_KEY = "gemini", ""
    settings.AI_FALLBACK_TO_LOCAL = True
    a = llm.get_adapter()
    assert isinstance(a, llm.OfflineAdapter) and a.fell_back == "not_configured"
    settings.AI_FALLBACK_TO_LOCAL = False
    with pytest.raises(llm.AssistantUnavailable):
        llm.get_adapter()


# ------------------------------------------------------------------ end to end through the API
@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


def _use(adapter):
    llm.set_adapter_for_tests(adapter)


@pytest.fixture(autouse=True)
def _reset():
    yield
    llm.set_adapter_for_tests(None)


def _ask(client, text="Which items are low on stock?"):
    conv = client.post(f"{AI}/conversations/", {}, format="json").data["id"]
    return client.post(f"{AI}/conversations/{conv}/messages/", {"content": text}, format="json")


def test_successful_gemini_turn_with_tool_and_sources(org, owner, auth_client):
    fake = FakeClient(
        _resp(_call_part("get_low_stock_items")),
        _resp(_text("Nothing is below its reorder level."), tin=40, tout=9),
    )
    _use(llm.FallbackAdapter(GeminiAdapter("gemini-test", SECRET, client=fake)))
    r = _ask(auth_client(owner, org))
    assert r.status_code == 201, r.data
    assert r.data["content"] == "Nothing is below its reorder level."
    assert r.data["notice"] == "" and r.data["sources"]
    assert [t["tool"] for t in r.data["tool_calls"]] == ["get_low_stock_items"]
    assert r.data["input_tokens"] == 60 and r.data["output_tokens"] == 14
    use = UsageDaily.objects.get(organization=org, user=owner)
    assert (use.requests, use.input_tokens) == (1, 60)


def test_outage_falls_back_to_offline_answer_with_notice(org, owner, auth_client):
    fake = FakeClient(_server_error(503))
    _use(llm.FallbackAdapter(GeminiAdapter("gemini-test", SECRET, client=fake)))
    r = _ask(auth_client(owner, org))
    assert r.status_code == 201, r.data
    assert "offline helper" in r.data["notice"] and "unavailable" in r.data["notice"]
    assert r.data["tool_calls"] and r.data["content"]  # the local router used a tool
    assert len(fake.models.requests) == 1  # no more provider calls in this turn


def test_failure_after_a_tool_call_finishes_offline(org, owner, auth_client):
    fake = FakeClient(_resp(_call_part("get_low_stock_items")), httpx.ReadTimeout("slow"))
    _use(llm.FallbackAdapter(GeminiAdapter("gemini-test", SECRET, client=fake)))
    r = _ask(auth_client(owner, org))
    assert r.status_code == 201
    assert "didn't answer in time" in r.data["notice"] and r.data["content"]
    assert ToolCall.objects.filter(organization=org).count() == 1


def test_strict_mode_turns_failures_into_api_errors(org, owner, auth_client):
    client = auth_client(owner, org)
    _use(llm.StrictAdapter(GeminiAdapter("g", SECRET, client=FakeClient(_client_error(429)))))
    r = _ask(client)
    assert r.status_code == 429 and r.data["error"]["code"] == "ai_provider_rate_limited"
    _use(llm.StrictAdapter(GeminiAdapter("g", SECRET, client=FakeClient(_server_error()))))
    r = _ask(client)
    assert r.status_code == 503 and r.data["error"]["details"]["reason"] == "server"


def test_missing_key_answers_offline_with_notice(org, owner, auth_client, settings):
    settings.AI_PROVIDER, settings.GEMINI_API_KEY, settings.AI_FALLBACK_TO_LOCAL = (
        "gemini",
        "",
        True,
    )
    r = _ask(auth_client(owner, org))
    assert r.status_code == 201
    assert r.data["notice"].startswith("No AI provider key is configured")


def test_model_only_sees_tools_the_user_may_use(org, make_member, auth_client):
    rep = make_member(org, roles=["Sales Rep"])
    fake = FakeClient(_resp(_text("hello")))
    _use(llm.FallbackAdapter(GeminiAdapter("g", SECRET, client=fake)))
    assert _ask(auth_client(rep, org), "hi").status_code == 201
    declared = {d.name for d in fake.models.requests[0]["config"].tools[0].function_declarations}
    assert "get_payables_summary" not in declared and "get_profit_and_loss" not in declared
    assert declared  # a sales rep still has some sales tools


def test_forbidden_tool_requested_by_gemini_is_denied(org, make_member, auth_client):
    rep = make_member(org, roles=["Sales Rep"])
    fake = FakeClient(
        _resp(_call_part("get_payables_summary")), _resp(_text("I can't see payables."))
    )
    _use(llm.FallbackAdapter(GeminiAdapter("g", SECRET, client=fake)))
    r = _ask(auth_client(rep, org), "what do we owe suppliers?")
    assert r.status_code == 201 and r.data["tool_calls"][0]["status"] == "denied"
    # The denial went back to the model as a function response, not data.
    fr = fake.models.requests[1]["contents"][-1].parts[0].function_response
    assert fr.name == "get_payables_summary" and "error" in fr.response


def test_quota_blocks_before_calling_gemini(org, owner, auth_client, settings):
    settings.AI_DAILY_TOKEN_QUOTA = 50
    fake = FakeClient(_resp(_text("first answer"), tin=45, tout=10))
    _use(llm.FallbackAdapter(GeminiAdapter("g", SECRET, client=fake)))
    client = auth_client(owner, org)
    assert _ask(client, "hi").status_code == 201
    r = _ask(client, "again")
    assert r.status_code == 429 and r.data["error"]["code"] == "ai_quota_exceeded"
    assert len(fake.models.requests) == 1  # the provider was not called again
    assert Message.objects.filter(organization=org, role="user").count() == 1
