"""Google Gemini adapter built on the official Google GenAI SDK (``google-genai``).

Configuration (environment only; the key never reaches the browser, logs or Git):

    GEMINI_API_KEY          the key from Google AI Studio
    GEMINI_MODEL            model id, default ``gemini-3.8-flash`` (stable Flash model)
    AI_TIMEOUT_SECONDS      per-request timeout (default 30)

Function calling: the model sees only the tool declarations the user is allowed
to use (``tools_for``); every call is re-checked by ``run_tool``. Gemini 3
models return a ``thought_signature`` with each function call, which must be
sent back unchanged in the next request, so the original ``Part`` travels on
``ToolCallRequest.raw`` for the rest of the turn.

Failures are raised as ``ProviderError`` with a ``kind`` (timeout, rate_limited,
auth, bad_request, server, invalid_response); ``FallbackAdapter`` in ``llm``
decides whether to answer from the offline adapter instead.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from google import genai
from google.genai import errors, types

from .llm import ChatMessage, LLMResponse, ProviderError, ToolCallRequest, ToolSchema

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.8-flash"
RETRY_STATUS = [408, 429, 500, 502, 503, 504]


class GeminiAdapter:
    provider = "gemini"

    def __init__(
        self,
        model: str,
        api_key: str,
        *,
        timeout_seconds: float = 30,
        client: Any = None,
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=int(timeout_seconds * 1000),  # milliseconds
                retry_options=types.HttpRetryOptions(
                    attempts=3, initial_delay=1.0, max_delay=8.0, http_status_codes=RETRY_STATUS
                ),
            ),
        )

    # ---------------------------------------------------------- translation
    @staticmethod
    def _contents(messages: list[ChatMessage]) -> tuple[str, list[types.Content]]:
        system: list[str] = []
        contents: list[types.Content] = []
        for m in messages:
            if m.role == "system":
                system.append(m.content)
            elif m.role == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=m.content)]))
            elif m.role == "assistant":
                parts: list[types.Part] = []
                if m.content:
                    parts.append(types.Part(text=m.content))
                for c in m.tool_calls:
                    # Keep the model's own part (with its thought signature) when we have it.
                    if isinstance(c.raw, types.Part):
                        parts.append(c.raw)
                    else:
                        parts.append(
                            types.Part(
                                function_call=types.FunctionCall(name=c.name, args=c.arguments)
                            )
                        )
                if parts:
                    contents.append(types.Content(role="model", parts=parts))
            elif m.role == "tool":
                try:
                    body = json.loads(m.content)
                except ValueError:
                    body = {"content": m.content}
                if not isinstance(body, dict):
                    body = {"content": body}
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part(
                                function_response=types.FunctionResponse(name=m.name, response=body)
                            )
                        ],
                    )
                )
        return "\n".join(system), contents

    @staticmethod
    def _tools(tools: list[ToolSchema]) -> list[Any] | None:
        if not tools:
            return None
        return [
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name=t.name, description=t.description, parameters_json_schema=t.parameters
                    )
                    for t in tools
                ]
            )
        ]

    # ---------------------------------------------------------- call
    def chat(self, *, messages, tools, temperature, max_output_tokens):  # type: ignore[no-untyped-def]
        system, contents = self._contents(messages)
        config = types.GenerateContentConfig(
            system_instruction=system or None,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            tools=self._tools(tools),
            # We run the tools ourselves (permission checks, logging), never the SDK.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            resp = self._client.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except errors.ClientError as exc:
            kind = {429: "rate_limited", 401: "auth", 403: "auth", 404: "bad_request"}.get(
                exc.code, "bad_request"
            )
            logger.warning("gemini.client_error", extra={"status": exc.code, "kind": kind})
            raise ProviderError(kind, status=exc.code) from None
        except errors.ServerError as exc:
            logger.warning("gemini.server_error", extra={"status": exc.code})
            raise ProviderError("server", status=exc.code) from None
        except errors.APIError as exc:
            raise ProviderError("server", status=getattr(exc, "code", None)) from None
        except (httpx.TimeoutException, TimeoutError):
            logger.warning("gemini.timeout")
            raise ProviderError("timeout") from None
        except httpx.HTTPError:
            logger.warning("gemini.network_error")
            raise ProviderError("server") from None
        return self._parse(resp)

    @staticmethod
    def _parse(resp: Any) -> LLMResponse:
        usage = getattr(resp, "usage_metadata", None)
        tin = int(getattr(usage, "prompt_token_count", 0) or 0)
        tout = int(getattr(usage, "candidates_token_count", 0) or 0) + int(
            getattr(usage, "thoughts_token_count", 0) or 0
        )
        candidates = getattr(resp, "candidates", None) or []
        if not candidates:
            feedback = getattr(resp, "prompt_feedback", None)
            if feedback is not None and getattr(feedback, "block_reason", None):
                return LLMResponse(
                    text="I can't help with that request.",
                    tool_calls=[],
                    input_tokens=tin,
                    output_tokens=tout,
                )
            raise ProviderError("invalid_response")
        content = getattr(candidates[0], "content", None)
        parts = list(getattr(content, "parts", None) or [])
        text = "".join(
            p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)
        )
        calls: list[ToolCallRequest] = []
        for i, p in enumerate(parts):
            fc = getattr(p, "function_call", None)
            if fc is None:
                continue
            if not getattr(fc, "name", None):
                raise ProviderError("invalid_response")
            args = fc.args if isinstance(fc.args, dict) else {}
            calls.append(
                ToolCallRequest(id=fc.id or f"call_{i}", name=fc.name, arguments=args, raw=p)
            )
        if not text and not calls:
            reason = str(getattr(candidates[0], "finish_reason", "") or "")
            if "SAFETY" in reason or "PROHIBITED" in reason or "BLOCKLIST" in reason:
                text = "I can't help with that request."
            else:
                raise ProviderError("invalid_response")
        return LLMResponse(text=text, tool_calls=calls, input_tokens=tin, output_tokens=tout)
