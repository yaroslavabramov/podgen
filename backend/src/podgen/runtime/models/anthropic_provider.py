"""Anthropic Messages adapter. Responses are streamed; SDK transport retries are deliberately disabled."""

import json
import logging

import anthropic
import httpx2
from anthropic import Anthropic

from .compaction import MESSAGES_BETA
from .contracts import ProviderFault, WireReply
from .messages_versions import CURRENT_API, validate_wire
from .messages_wire import messages_request, normalize_message


class AnthropicProvider:
    def __init__(self, api_key, *, timeout_seconds=1800, http_client=None, api_version=CURRENT_API):
        if not api_key:
            raise ProviderFault("missing_anthropic_api_key")
        if api_version != CURRENT_API:
            raise ProviderFault("unsupported_messages_api_version")
        self._api_version = api_version
        self._secret = api_key.encode()
        # The SDK logs request bodies at debug level and can trace calls.
        logging.getLogger("anthropic").setLevel(logging.WARNING)
        self.client = Anthropic(
            api_key=api_key,
            base_url="https://api.anthropic.com",
            max_retries=0,
            timeout=timeout_seconds,
            http_client=http_client,
            default_headers={"anthropic-version": api_version},
            open_telemetry=False,
        )

    def _clean(self, raw):
        return None if raw is None else raw.replace(self._secret, b"[REDACTED_API_KEY]")

    def _reply(self, body, status, request, request_id=None, *, message=None):
        parts = (body, request.content, message)
        clean = [self._clean(raw) for raw in parts]
        return WireReply(
            clean[0],
            status,
            request_id,
            any(old != new for old, new in zip(parts, clean, strict=True)),
            clean[1],
            wire_response=clean[2],
        )

    def submit(self, body, *, client_request_id):
        from podgen.persistence.read_authorization import require_external_boundary

        require_external_boundary()
        payload = messages_request(body)
        validate_wire(payload, self._api_version)
        # The stream helper sets this flag itself.
        arguments = {key: value for key, value in payload.items() if key != "stream"}
        if "context_management" in payload:
            arguments["betas"] = [MESSAGES_BETA]
        stream, message, complete = None, None, False
        try:
            with self.client.beta.messages.stream(
                **arguments, extra_headers={"x-client-request-id": str(client_request_id)}
            ) as stream:
                for event in stream:
                    if event.type == "message_start":
                        message = stream.current_message_snapshot
                    complete |= event.type == "message_stop"
        except anthropic.APIStatusError as error:
            request_id = error.response.headers.get("request-id")
            if stream is None:
                raise ProviderFault(
                    f"provider_http_{error.status_code}",
                    ambiguous=error.status_code >= 500 or error.status_code == 408,
                    reply=self._reply(
                        error.response.content, error.status_code, error.response.request, request_id
                    ),
                ) from None
            # An error event after generation started: the tokens so far may be billed.
            raise ProviderFault(
                "provider_stream_error",
                ambiguous=True,
                reply=self._reply(
                    _encoded(error.body),
                    error.status_code,
                    error.response.request,
                    request_id,
                    message=_received(message),
                ),
            ) from None
        except (anthropic.APIConnectionError, httpx2.TransportError) as error:
            if stream is None:
                reply = self._reply(None, 0, error.request)
            else:
                reply = self._archive(stream, message)
            raise ProviderFault("provider_transport_outcome_unknown", ambiguous=True, reply=reply) from None
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError):
            if stream is None:
                raise
            raise ProviderFault(
                "provider_malformed_envelope", ambiguous=True, reply=self._archive(stream, message)
            ) from None
        if not complete:
            # The connection closed cleanly before the final event.
            raise ProviderFault(
                "provider_transport_outcome_unknown", ambiguous=True, reply=self._archive(stream, message)
            )
        physical = self._archive(stream, message)
        try:
            envelope = normalize_message(json.loads(physical.body), body)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderFault("provider_malformed_envelope", ambiguous=True, reply=physical) from None
        return WireReply(
            _encoded(envelope),
            physical.status_code,
            physical.request_id,
            physical.redacted,
            physical.request_body,
            wire_response=physical.body,
        )

    def _archive(self, stream, message):
        """Archive the message as assembled so far, including usage reported before a failure."""
        return self._reply(
            _received(message) or b"", stream.response.status_code, stream.response.request, stream.request_id
        )

    def retrieve(self, response_id):
        raise ProviderFault("response_not_retrievable")


def _encoded(value):
    return json.dumps(value, ensure_ascii=False).encode()


def _received(message):
    return None if message is None else _encoded(message.to_dict(mode="json"))
