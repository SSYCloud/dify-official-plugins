import re
import time
from collections.abc import Generator

import requests
from dify_plugin import OAICompatLargeLanguageModel
from dify_plugin.entities.model import AIModelEntity
from dify_plugin.entities.model.llm import LLMResult, LLMUsage
from dify_plugin.entities.model.message import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
)
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)

BASE_URL = "https://router.cogfoundry.ai/api/v1"
HEADERS = {"X-Title": "Dify"}


def _http_error(status: int) -> InvokeError:
    if status == 401:
        return InvokeAuthorizationError("Invalid or expired CogFoundry API key.")
    if status == 402:
        return InvokeBadRequestError("Check the CogFoundry credit balance and key quota.")
    if status == 403:
        return InvokeAuthorizationError("Check the key's permission to use this model.")
    if status == 429:
        return InvokeRateLimitError("CogFoundry rate limit exceeded.")
    if status >= 500:
        return InvokeServerUnavailableError(f"CogFoundry is unavailable (HTTP {status}).")
    return InvokeBadRequestError(f"Check the CogFoundry model ID and parameters (HTTP {status}).")


class CogLargeLanguageModel(OAICompatLargeLanguageModel):
    def validate_credentials(self, model: str, credentials: dict) -> None:
        api_key = (credentials.get("api_key") or "").strip()
        if not api_key or not model.strip():
            raise CredentialsValidateFailedError("A CogFoundry API key and model ID are required.")
        for field in ("context_size", "max_tokens_to_sample"):
            if field in credentials and not re.fullmatch(r"[1-9][0-9]{0,8}", str(credentials[field])):
                raise CredentialsValidateFailedError(f"{field} must be a positive integer.")

        try:
            with requests.post(
                f"{BASE_URL}/chat/completions",
                headers={**HEADERS, "Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 5,
                    "stream": False,
                },
                timeout=(10, 30),
                allow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    raise CredentialsValidateFailedError(str(_http_error(response.status_code)))
                result = response.json()
        except requests.exceptions.JSONDecodeError:
            raise CredentialsValidateFailedError("Invalid CogFoundry response.") from None
        except requests.RequestException:
            raise CredentialsValidateFailedError("Could not connect to CogFoundry.") from None

        match result:
            case {"choices": [{"message": dict()}, *_]}:
                return
            case _:
                raise CredentialsValidateFailedError("Expected a CogFoundry chat completion.")

    def get_customizable_model_schema(self, model: str, credentials: dict) -> AIModelEntity:
        fields = ("context_size", "max_tokens_to_sample", "vision_support", "function_calling_type")
        options = {key: credentials[key] for key in fields if key in credentials}
        options["mode"] = "chat"
        options["stream_function_calling"] = (
            "supported" if options.get("function_calling_type") == "tool_call" else "not_supported"
        )
        return super().get_customizable_model_schema(model, options)

    def _get_response_usage(
        self,
        model: str,
        credentials: dict,
        prompt_messages: list[PromptMessage],
        message: AssistantPromptMessage,
        usage: dict | None,
        tools: list[PromptMessageTool] | None = None,
    ) -> LLMUsage:
        # Dify requires numeric fields even when the API omits usage. Do not
        # tokenize a reply or multiply catalog rates to fill in the gaps.
        fields = LLMUsage.empty_usage().model_dump()
        fields.update(
            {key: value for key, value in (usage or {}).items() if key in fields and value is not None}
        )
        fields["latency"] = time.perf_counter() - self.started_at
        return LLMUsage(**fields)

    def _invoke(
        self,
        model: str,
        credentials: dict,
        prompt_messages: list[PromptMessage],
        model_parameters: dict,
        tools: list[PromptMessageTool] | None = None,
        stop: list[str] | None = None,
        stream: bool = True,
        user: str | None = None,
    ) -> LLMResult | Generator:
        api_key = (credentials.get("api_key") or "").strip()
        if not api_key:
            raise InvokeAuthorizationError("A CogFoundry API key is required.")
        config = {
            "api_key": api_key,
            "mode": "chat",
            "endpoint_url": BASE_URL,
            "extra_headers": HEADERS,
            "function_calling_type": credentials.get("function_calling_type", "tool_call"),
        }
        if stream:
            model_parameters = {**model_parameters, "stream_options": {"include_usage": True}}
        try:
            return super()._invoke(
                model, config, prompt_messages, model_parameters, tools, stop, stream, user
            )
        except InvokeError as exc:
            # The SDK includes the upstream response body in HTTP errors.
            match = re.match(r"API request failed with status code (\d+):", str(exc))
            if match:
                raise _http_error(int(match[1])) from None
            raise
