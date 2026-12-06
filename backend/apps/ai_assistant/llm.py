"""
Provider abstraction (decision D5, AI_AND_N8N_INTEGRATION §A7).

The orchestrator speaks neutral types (``ChatMessage``, ``ToolSchema``,
``LLMResponse``); each adapter translates them to one provider's
function-calling format. Choose with env vars:

    AI_PROVIDER    = gemini (default) | local | openai
    GEMINI_API_KEY = Google AI Studio key (Gemini, see ``gemini.py``)
    GEMINI_MODEL   = Gemini model id (default gemini-3.8-flash)
    AI_FALLBACK_TO_LOCAL = answer offline when the provider fails (default on)

``local`` is a small offline adapter for development, demos without a key and
fallback when the provider is down: it picks a tool from keywords and reads
the result back. It never invents figures, but it understands far less than a
real model. The OpenAI adapter stays for portability (AI-09) but isn't the
configured provider; it uses AI_MODEL / AI_API_KEY.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from django.conf import settings

from apps.core.exceptions import ApplicationError


class AssistantUnavailable(ApplicationError):
    status_code = 503
    code = "assistant_unavailable"
    default_message = (
        "The AI assistant is not available right now. The rest of SmartBiz works normally."
    )


class ProviderError(Exception):
    """A provider call failed. ``kind``: timeout | rate_limited | auth | bad_request |
    server | invalid_response. Never carries the API key or the prompt."""

    def __init__(self, kind: str, *, status: int | None = None) -> None:
        super().__init__(kind)
        self.kind, self.status = kind, status


class ProviderRateLimited(ApplicationError):
    status_code = 429
    code = "ai_provider_rate_limited"
    default_message = "The AI provider is busy right now. Please try again in a minute."


FALLBACK_NOTICES = {
    "timeout": "The AI provider didn't answer in time",
    "rate_limited": "The AI provider is rate limiting requests",
    "auth": "The AI provider rejected the configured API key",
    "bad_request": "The AI provider rejected the request",
    "server": "The AI provider is unavailable",
    "invalid_response": "The AI provider sent an answer that couldn't be used",
    "not_configured": "No AI provider key is configured",
}


@dataclass
class ToolSchema:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema (object)


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]
    raw: Any = None  # provider's own representation (e.g. Gemini part + thought signature)


@dataclass
class ChatMessage:
    role: str  # system | user | assistant | tool
    content: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    tool_call_id: str = ""
    name: str = ""


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCallRequest]
    input_tokens: int = 0
    output_tokens: int = 0


class LLMAdapter(Protocol):
    provider: str
    model: str

    def chat(
        self,
        *,
        messages: list[ChatMessage],
        tools: list[ToolSchema],
        temperature: float,
        max_output_tokens: int,
    ) -> LLMResponse: ...


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    """POST with a 30 s timeout and up to two retries on 429/5xx."""
    last: Exception | None = None
    for attempt in range(3):
        try:
            resp = httpx.post(url, json=payload, headers=headers, timeout=30.0)
        except httpx.HTTPError as exc:
            last = exc
        else:
            if resp.status_code < 400:
                return resp.json()  # type: ignore[no-any-return]
            if resp.status_code not in (429, 500, 502, 503, 504):
                raise AssistantUnavailable(details={"provider_status": resp.status_code})
            last = RuntimeError(str(resp.status_code))
        time.sleep(0.5 * (2**attempt))
    raise AssistantUnavailable() from last


# ------------------------------------------------------------------ OpenAI
class OpenAIAdapter:
    provider = "openai"

    def __init__(self, model: str, api_key: str, base_url: str = "https://api.openai.com/v1"):
        self.model, self.api_key, self.base_url = model, api_key, base_url.rstrip("/")

    def _messages(self, messages: list[ChatMessage]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "tool":
                out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
            elif m.role == "assistant" and m.tool_calls:
                out.append(
                    {
                        "role": "assistant",
                        "content": m.content or None,
                        "tool_calls": [
                            {
                                "id": c.id,
                                "type": "function",
                                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                            }
                            for c in m.tool_calls
                        ],
                    }
                )
            else:
                out.append({"role": m.role, "content": m.content})
        return out

    def chat(self, *, messages, tools, temperature, max_output_tokens):  # type: ignore[no-untyped-def]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(messages),
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        data = _post_json(
            f"{self.base_url}/chat/completions",
            payload,
            {"Authorization": f"Bearer {self.api_key}"},
        )
        msg = data["choices"][0]["message"]
        calls = [
            ToolCallRequest(
                id=c["id"],
                name=c["function"]["name"],
                arguments=json.loads(c["function"].get("arguments") or "{}"),
            )
            for c in msg.get("tool_calls") or []
        ]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=msg.get("content") or "",
            tool_calls=calls,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
        )


# ------------------------------------------------------------------ Gemini
# ------------------------------------------------------------------ fake (tests)
class FakeAdapter:
    """Replays scripted responses; records what it was sent. No network."""

    provider = "fake"
    model = "fake"

    def __init__(self, script: list[LLMResponse] | None = None):
        self.script = list(script or [])
        self.calls: list[dict[str, Any]] = []

    def chat(self, *, messages, tools, temperature, max_output_tokens):  # type: ignore[no-untyped-def]
        self.calls.append({"messages": list(messages), "tools": [t.name for t in tools]})
        if not self.script:
            return LLMResponse(text="(no scripted reply)", tool_calls=[])
        return self.script.pop(0)


# ------------------------------------------------------------------ local (offline demo)
_KEYWORDS: list[tuple[tuple[str, ...], str, dict[str, Any]]] = [
    (
        ("forecast", "predict", "next month", "next week", "projection"),
        "get_sales_forecast",
        {"horizon": 4, "grain": "week"},
    ),
    (("reorder", "should i order", "what to buy", "replenish"), "get_reorder_recommendations", {}),
    (("low stock", "low-stock", "running out", "out of stock"), "get_low_stock_items", {}),
    (("stock", "inventory", "on hand"), "get_inventory_status", {}),
    (
        ("receivable", "overdue", "owe us", "unpaid invoice", "collect"),
        "get_receivables_summary",
        {},
    ),
    (("payable", "owe supplier", "bills due", "we owe"), "get_payables_summary", {}),
    (("profit", "loss", "p&l", "expenses", "margin"), "get_profit_and_loss", {}),
    (("top product", "best selling", "best-selling", "top selling"), "get_top_products", {}),
    (("top customer", "best customer", "biggest customer"), "get_top_customers", {}),
    (("purchase order", "purchase request", "purchasing", "open po"), "get_purchase_status", {}),
    (("sales", "revenue", "sold", "turnover"), "get_sales_summary", {}),
]


def _period_args(text: str) -> dict[str, Any]:
    """The first period the question names ("this month compared with last
    month" asks about this month; the summary already compares)."""
    t = text.lower()
    found = [
        (t.find(phrase), period)
        for phrase, period in (
            ("last month", "last_month"),
            ("this month", "this_month"),
            ("last week", "last_week"),
            ("this year", "this_year"),
            ("today", "today"),
            ("yesterday", "yesterday"),
        )
        if phrase in t
    ]
    return {"period": min(found)[1]} if found else {}


class LocalAdapter:
    """Keyword router for offline use. Round 1: choose a tool. Round 2: summarise
    the tool result with the facts it contains (figures copied, never computed)."""

    provider = "local"
    model = "keyword-router"

    def chat(self, *, messages, tools, temperature, max_output_tokens):  # type: ignore[no-untyped-def]
        available = {t.name for t in tools}
        last = messages[-1]
        if last.role == "tool":
            return LLMResponse(text=_summarise(messages), tool_calls=[])
        question = last.content.lower()
        for words, tool, extra in _KEYWORDS:
            if any(w in question for w in words):
                if tool not in available:
                    return LLMResponse(
                        text="You don't have access to the data needed for that question.",
                        tool_calls=[],
                    )
                args = (
                    {**extra, **_period_args(question)}
                    if tool
                    not in (
                        "get_reorder_recommendations",
                        "get_low_stock_items",
                        "get_inventory_status",
                        "get_receivables_summary",
                        "get_payables_summary",
                        "get_purchase_status",
                        "get_sales_forecast",
                    )
                    else dict(extra)
                )
                return LLMResponse(text="", tool_calls=[ToolCallRequest("local_1", tool, args)])
        names = ", ".join(sorted(available)) or "none"
        return LLMResponse(
            text=(
                "I can answer questions about sales, top products and customers, stock, "
                "reorder suggestions, receivables, payables, profit and loss, forecasts and "
                f"purchasing. Tools available to you: {names}."
            ),
            tool_calls=[],
        )


def _fmt(v: Any) -> str:
    return str(v)


def _summarise(messages: list[ChatMessage]) -> str:
    tool_msg = messages[-1]
    try:
        payload = json.loads(tool_msg.content)
    except ValueError:
        return "I couldn't read the data."
    if "error" in payload:
        return f"I couldn't get that: {payload['error']}"
    data = payload.get("data", {})
    lines = [f"Here is what I found ({payload.get('source', tool_msg.name)}):"]
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, list) and not value:
                lines.append(f"- {key.replace('_', ' ')}: none")
            elif isinstance(value, list):
                lines.append(f"- {key.replace('_', ' ')}:")
                for row in value[:5]:
                    if isinstance(row, dict):
                        label = row.get("name") or row.get("number") or row.get("period") or ""
                        rest = ", ".join(
                            f"{k.replace('_', ' ')} {_fmt(v)}"
                            for k, v in row.items()
                            if k not in ("name", "number", "product_id", "customer_id", "id")
                            and not isinstance(v, dict | list)
                        )
                        lines.append(f"  - {label}: {rest}")
            elif not isinstance(value, dict):
                lines.append(f"- {key.replace('_', ' ')}: {_fmt(value)}")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


# ------------------------------------------------------------------ factory
_override: LLMAdapter | None = None


def set_adapter_for_tests(adapter: LLMAdapter | None) -> None:
    global _override
    _override = adapter


class FallbackAdapter:
    """Uses the provider; when a call fails (timeout, rate limit, outage, bad
    answer) it answers that step with the offline adapter and remembers why,
    so the reply can say it was answered offline. The core ERP never depends
    on the provider being up (NFR-09)."""

    def __init__(self, primary: LLMAdapter, fallback: LLMAdapter | None = None) -> None:
        self.primary = primary
        self.fallback = fallback or LocalAdapter()
        self.provider, self.model = primary.provider, primary.model
        self.fell_back: str | None = None

    def chat(self, *, messages, tools, temperature, max_output_tokens):  # type: ignore[no-untyped-def]
        if self.fell_back is None:
            try:
                return self.primary.chat(
                    messages=messages,
                    tools=tools,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                )
            except ProviderError as exc:
                self.fell_back = exc.kind
        return self.fallback.chat(
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )


class StrictAdapter:
    """Provider without fallback: failures become API errors (503, or 429 for rate limits)."""

    def __init__(self, primary: LLMAdapter) -> None:
        self.primary = primary
        self.provider, self.model = primary.provider, primary.model

    def chat(self, **kwargs):  # type: ignore[no-untyped-def]
        try:
            return self.primary.chat(**kwargs)
        except ProviderError as exc:
            if exc.kind == "rate_limited":
                raise ProviderRateLimited() from None
            raise AssistantUnavailable(details={"reason": exc.kind}) from None


class OfflineAdapter(LocalAdapter):
    """The local adapter standing in because no provider key is configured."""

    fell_back = "not_configured"


def get_adapter() -> LLMAdapter:
    if _override is not None:
        return _override
    provider = (getattr(settings, "AI_PROVIDER", "") or "").lower()
    fallback = bool(getattr(settings, "AI_FALLBACK_TO_LOCAL", True))
    if provider == "local":
        return LocalAdapter()
    if provider == "gemini":
        key = getattr(settings, "GEMINI_API_KEY", "")
        if not key:
            if fallback:
                return OfflineAdapter()
            raise AssistantUnavailable("The AI provider isn't configured (GEMINI_API_KEY).")
        from .gemini import GeminiAdapter

        gemini = GeminiAdapter(
            getattr(settings, "GEMINI_MODEL", ""),
            key,
            timeout_seconds=float(getattr(settings, "AI_TIMEOUT_SECONDS", 30)),
        )
        return FallbackAdapter(gemini) if fallback else StrictAdapter(gemini)
    if provider == "openai":
        model, key = getattr(settings, "AI_MODEL", ""), getattr(settings, "AI_API_KEY", "")
        if not key or not model:
            raise AssistantUnavailable("The AI provider isn't configured (AI_MODEL / AI_API_KEY).")
        return OpenAIAdapter(model, key)
    raise AssistantUnavailable("The AI assistant isn't configured for this installation.")
