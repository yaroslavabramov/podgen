"""The researcher's model transport: one Responses call per journalled attempt."""

import os

from podgen.domain.errors import ContractError

from .errors import Rejected, Unknown


class OpenAIResponses:
    def __init__(self, profile):
        from openai import OpenAI

        credential = os.environ.get(profile.credential_env)
        if not credential:
            raise ContractError("line_research_credential_missing")
        # Every attempt is journalled by the engine; the SDK never retries on its own.
        self.client = OpenAI(api_key=credential, max_retries=0, timeout=profile.request_timeout_seconds)

    def create(self, body):
        import openai

        try:
            return self.client.responses.create(**body).model_dump(mode="json")
        except openai.APIStatusError as error:
            status = error.status_code
            transient = status in (408, 409, 429) or status >= 500
            raise Rejected(status, str(error)[:500], transient=transient) from error
        except openai.APIConnectionError as error:
            raise Unknown(type(error).__name__) from error
