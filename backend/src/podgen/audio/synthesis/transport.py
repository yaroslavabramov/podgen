"""One explicit HTTP submission; partial/lost responses remain visible, never retried."""

from podgen.audio.http import exchange
from podgen.domain.canonical import canonical_bytes


def encode_request(request):
    return canonical_bytes(request.body)


AUTH = dict(
    elevenlabs=("xi-api-key", ""),
    gemini=("x-goog-api-key", ""),
    inworld=("authorization", "Basic "),
    fish=("authorization", "Bearer "),
    minimax=("authorization", "Bearer "),
)


class HttpSynthesisTransport:
    def __init__(self, *, client=None, timeout_seconds=180):
        self.client = client
        self.timeout = timeout_seconds

    def submit(self, request, credential):
        key, prefix = AUTH[request.provider]
        headers = dict(request.headers, **{key: prefix + credential, "accept-encoding": "identity"})
        return exchange(
            self.client,
            self.timeout,
            request.method,
            request.url,
            params=request.query,
            headers=headers,
            content=encode_request(request),
        )
