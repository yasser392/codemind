"""The real adapters against mocked HTTP: no network, no key, no provider contacted."""

import json

import httpx
import httpx2
import pytest

from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.base import ProviderConfig, ProviderError
from app.llm.openai_adapter import OpenAICompatibleAdapter

KEY = "sk-test-" + "x" * 24


def sse(events: list[tuple[str | None, dict | str]]) -> bytes:
    lines = []
    for name, data in events:
        if name:
            lines.append(f"event: {name}")
        lines.append(f"data: {data if isinstance(data, str) else json.dumps(data)}")
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


def anthropic_stream(text_parts: list[str], stop_reason: str = "end_turn") -> bytes:
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 0},
    }
    events: list[tuple[str | None, dict | str]] = [
        ("message_start", {"type": "message_start", "message": message}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
    ]
    for part in text_parts:
        events.append(
            (
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": part},
                },
            )
        )
    events += [
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": 5},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return sse(events)


def anthropic(handler) -> AnthropicAdapter:
    """The Anthropic SDK uses httpx2, so its mock is built from httpx2 objects."""

    def handle(request: httpx2.Request) -> httpx2.Response:
        plain = httpx.Request(
            request.method, str(request.url), headers=request.headers.raw, content=request.content
        )
        response = handler(plain)
        return httpx2.Response(
            response.status_code, headers=response.headers.raw, content=response.content
        )

    config = ProviderConfig("anthropic", KEY, "claude-opus-5-5")
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
    return AnthropicAdapter(config, http_client=client)


def groq(handler) -> OpenAICompatibleAdapter:
    config = ProviderConfig("groq", KEY, "llama-3.3-70b")
    return OpenAICompatibleAdapter(
        config, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


async def collect(adapter) -> str:
    return "".join(
        [
            t
            async for t in adapter.chat(
                [{"role": "user", "content": "hi"}], system="s", max_tokens=50
            )
        ]
    )


async def test_anthropic_streams_text_without_sampling_parameters() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=anthropic_stream(["Hel", "lo [S1]"]),
        )

    assert await collect(anthropic(handler)) == "Hello [S1]"
    body = json.loads(seen[0].content)
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == "s"
    assert "temperature" not in body
    # SDK 2.x sends the key as a bearer token; 1.x used x-api-key.
    sent_auth = seen[0].headers.get("authorization", "") + seen[0].headers.get("x-api-key", "")
    assert KEY in sent_auth


async def test_anthropic_refusal_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=anthropic_stream([], "refusal"),
        )

    with pytest.raises(ProviderError) as error:
        await collect(anthropic(handler))
    assert error.value.code == "provider_refused"


@pytest.mark.parametrize(
    ("status", "headers", "code", "text"),
    [
        (401, {}, "provider_auth", "rejected the API key"),
        (429, {"retry-after": "20"}, "provider_rate_limited", "Try again in 20 s."),
        (404, {}, "model_not_found", "does not offer that model"),
        (500, {}, "provider_error", "status 500"),
    ],
)
async def test_errors_become_clear_messages_without_the_key(
    status: int, headers: dict, code: str, text: str
) -> None:
    body = {"error": {"type": "error", "message": f"Invalid key {KEY}"}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers=headers, json=body)

    for adapter in (anthropic(handler), groq(handler)):
        with pytest.raises(ProviderError) as error:
            await collect(adapter)
        assert error.value.code == code
        assert text in error.value.message
        assert KEY not in error.value.message


@pytest.mark.parametrize(
    "body",
    [
        # OpenAI, Groq and Anthropic wrap the error in an object; Gemini sends a list.
        {"error": {"message": f"Model  `whisper-large-v3`\n does not support chat. key={KEY}"}},
        [{"error": {"message": f"Model  `whisper-large-v3`\n does not support chat. key={KEY}"}}],
    ],
)
async def test_bad_requests_show_the_providers_reason_without_the_key(body) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=body)

    for adapter in (anthropic(handler), groq(handler)):
        with pytest.raises(ProviderError) as error:
            await collect(adapter)
        message = error.value.message
        assert "status 400" in message
        assert "Model `whisper-large-v3` does not support chat." in message
        assert KEY not in message


@pytest.mark.parametrize(
    "body",
    [
        # Groq, with and without its error code
        {
            "error": {
                "message": "Please reduce the length of the messages or completion.",
                "type": "invalid_request_error",
                "code": "context_length_exceeded",
            }
        },
        {"error": {"message": "Please reduce the length of the messages or completion."}},
        # OpenAI
        {
            "error": {
                "message": "This model's maximum context length is 8192 tokens. However, "
                "your messages resulted in 9100 tokens.",
                "code": "context_length_exceeded",
            }
        },
        # Anthropic
        {
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": "prompt is too long: 210000 tokens > 200000 maximum",
            },
        },
        # Gemini
        [
            {
                "error": {
                    "code": 400,
                    "message": "The input token count (40000) exceeds the maximum number "
                    "of tokens allowed (32768).",
                    "status": "INVALID_ARGUMENT",
                }
            }
        ],
    ],
)
async def test_context_window_errors_say_to_pick_a_larger_model(body) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=body)

    for adapter in (anthropic(handler), groq(handler)):
        with pytest.raises(ProviderError) as error:
            await collect(adapter)
        assert error.value.code == "context_too_long"
        assert "at least 16,000 tokens" in error.value.message
        assert "Settings" in error.value.message


async def test_other_bad_requests_are_not_called_context_errors() -> None:
    body = {"error": {"message": "Unknown parameter: 'temperature_x'.", "code": "invalid_param"}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json=body)

    for adapter in (anthropic(handler), groq(handler)):
        with pytest.raises(ProviderError) as error:
            await collect(adapter)
        assert error.value.code != "context_too_long"


async def test_long_provider_reasons_are_shortened() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "x" * 2000}})

    with pytest.raises(ProviderError) as error:
        await collect(groq(handler))
    assert len(error.value.message) < 400
    assert error.value.message.endswith("…")


async def test_openai_compatible_streams_and_lists_models() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {"id": "b-model", "object": "model", "created": 0, "owned_by": "x"},
                        {"id": "a-model", "object": "model", "created": 0, "owned_by": "x"},
                    ],
                },
            )

        def chunk(text: str) -> dict:
            delta = {"index": 0, "delta": {"content": text}, "finish_reason": None}
            return {
                "id": "c",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "m",
                "choices": [delta],
            }

        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse([(None, chunk("Hi ")), (None, chunk("[S2]")), (None, "[DONE]")]),
        )

    adapter = groq(handler)
    assert await collect(adapter) == "Hi [S2]"
    assert str(seen[0].url) == "https://api.groq.com/openai/v1/chat/completions"
    sent = json.loads(seen[0].content)
    assert sent["messages"][0] == {"role": "system", "content": "s"}
    assert sent["stream"] is True
    assert (await adapter.validate()).models == ["a-model", "b-model"]
