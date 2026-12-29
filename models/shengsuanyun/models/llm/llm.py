import re
from collections.abc import Generator
from decimal import Decimal

import requests
from dify_plugin import OAICompatLargeLanguageModel
from dify_plugin.entities.model import AIModelEntity
from dify_plugin.entities.model.llm import LLMPollingResult, LLMResult, LLMUsage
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

from models.gateway import base_url
from models.llm import media

HEADERS = {"X-Title": "Dify"}


def _http_error(status: int) -> InvokeError:
    if status == 401:
        return InvokeAuthorizationError("Invalid or expired ShengSuanYun API key.")
    if status == 402:
        return InvokeBadRequestError("Check the ShengSuanYun credit balance and key quota.")
    if status == 403:
        return InvokeAuthorizationError("Check the key's permission to use this model.")
    if status == 429:
        return InvokeRateLimitError("ShengSuanYun rate limit exceeded.")
    if status >= 500:
        return InvokeServerUnavailableError(f"ShengSuanYun is unavailable (HTTP {status}).")
    return InvokeBadRequestError(f"Check the ShengSuanYun model ID and parameters (HTTP {status}).")


class ShengsuanyunLargeLanguageModel(OAICompatLargeLanguageModel):
    def validate_credentials(self, model: str, credentials: dict) -> None:
        api_key = (credentials.get("api_key") or "").strip()
        if not api_key or not model.strip():
            raise CredentialsValidateFailedError("A ShengSuanYun API key and model ID are required.")
        if model in media.INPUTS:
            raise CredentialsValidateFailedError("Use a chat model for the ShengSuanYun key check.")
        for field in ("context_size", "max_tokens_to_sample"):
            if field in credentials and not re.fullmatch(r"[1-9][0-9]{0,8}", str(credentials[field])):
                raise CredentialsValidateFailedError(f"{field} must be a positive integer.")

        try:
            with requests.post(
                f"{base_url(credentials)}/chat/completions",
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
            raise CredentialsValidateFailedError("Invalid ShengSuanYun response.") from None
        except requests.RequestException:
            raise CredentialsValidateFailedError("Could not connect to ShengSuanYun.") from None

        match result:
            case {"choices": [{"message": dict()}, *_]}:
                return
            case _:
                raise CredentialsValidateFailedError("Expected a ShengSuanYun chat completion.")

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
        usage = usage or {}
        result = self._calc_response_usage(
            model, credentials, usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
        )
        if usage.get("total_tokens") is not None:
            result.total_tokens = usage["total_tokens"]
        if usage.get("total_price") is not None and usage.get("currency"):
            result.total_price = Decimal(str(usage["total_price"]))
            result.currency = usage["currency"]
        return result

    def get_num_tokens(
        self, model: str, credentials: dict, prompt_messages: list[PromptMessage], tools=None
    ) -> int:
        if model in media.INPUTS:
            return 0  # A task payload has no chat token count.
        options = {k: credentials[k] for k in ("mode", "function_calling_type") if k in credentials}
        return super().get_num_tokens(model, options, prompt_messages, tools)

    def _start_polling(
        self,
        model: str,
        credentials: dict,
        prompt_messages: list[PromptMessage],
        model_parameters: dict,
        **kwargs,
    ) -> LLMPollingResult:
        try:
            body = media.payload(model, prompt_messages)
        except ValueError as exc:
            return media.failed(str(exc))
        return media.request_task(model, credentials, body=body)

    def _check_polling(
        self, model: str, credentials: dict, plugin_state: dict, user: str | None = None
    ) -> LLMPollingResult:
        return media.request_task(model, credentials, request_id=plugin_state.get("request_id"))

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
        if model in media.INPUTS:
            raise InvokeBadRequestError(
                "Use a Dify LLM node with polling support for ShengSuanYun media models."
            )
        api_key = (credentials.get("api_key") or "").strip()
        if not api_key:
            raise InvokeAuthorizationError("A ShengSuanYun API key is required.")
        config = {
            "api_key": api_key,
            "mode": "chat",
            "endpoint_url": base_url(credentials),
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
