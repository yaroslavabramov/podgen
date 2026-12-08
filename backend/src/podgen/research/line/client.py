"""The researcher's model transport: one Responses call per journalled turn."""

import os

from podgen.domain.errors import ContractError


class OpenAIResponses:
    def __init__(self, profile):
        from openai import OpenAI

        credential = os.environ.get(profile.credential_env)
        if not credential:
            raise ContractError("line_research_credential_missing")
        # Retries happen only in this journalled loop, never inside the SDK.
        self.client = OpenAI(api_key=credential, max_retries=0, timeout=profile.request_timeout_seconds)

    def create(self, body):
        return self.client.responses.create(**body).model_dump(mode="json")
