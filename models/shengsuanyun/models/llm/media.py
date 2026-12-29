"""ShengSuanYun generation tasks. Dify schedules each status check."""

import json
from decimal import Decimal
from pathlib import Path

from dify_plugin.entities.model.llm import (
    LLMPollingResult,
    LLMPollingStatus,
    LLMResult,
    LLMUsage,
)
from dify_plugin.entities.model.message import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageRole,
    TextPromptMessageContent,
)
from dify_plugin.errors.model import InvokeError

from models import gateway

INPUTS = json.loads(Path(__file__).with_name("media_inputs.json").read_text(encoding="utf-8"))
OUTPUTS = ("image_urls", "video_urls", "audio_urls", "file_urls", "text_urls")


def payload(model: str, messages: list[PromptMessage]) -> dict:
    message = next((m for m in reversed(messages) if m.role == PromptMessageRole.USER), None)
    if not message or not (text := message.get_text_content().strip()):
        raise ValueError("Provide a USER message with a prompt or ShengSuanYun task JSON.")
    if isinstance(message.content, list) and any(
        not isinstance(p, TextPromptMessageContent) for p in message.content
    ):
        raise ValueError("Include media URLs in the task JSON instead of attaching files.")
    if text.startswith(("{", "[")):
        try:
            body = json.loads(text)
        except json.JSONDecodeError:
            raise ValueError("Invalid ShengSuanYun task JSON.") from None
        if not isinstance(body, dict) or body.pop("model", model) != model or not body:
            raise ValueError("Provide a JSON object for the selected model.")
        if {"model", "callback_url", "webhook_url", "api_key", "authorization"} & {
            key.lower() for key in body
        }:
            raise ValueError("Remove callbacks and credentials from the task JSON.")
    elif INPUTS[model] == "prompt":
        body = {"prompt": text}
    elif INPUTS[model] == "input.prompt":
        body = {"input": {"prompt": text}}
    elif INPUTS[model] == "content":
        body = {"content": [{"type": "text", "text": text}]}
    else:
        raise ValueError("This model requires a JSON object matching its ShengSuanYun task parameters.")
    return {"model": model, **body}


def failed(message: str) -> LLMPollingResult:
    return LLMPollingResult(status=LLMPollingStatus.FAILED, error=message)


def request_task(
    model: str, credentials: dict, *, body: dict | None = None, request_id: str | None = None
) -> LLMPollingResult:
    try:
        request_id, task = gateway.request_task(credentials, body=body, request_id=request_id)
    except InvokeError as exc:
        return failed(str(exc))
    if task is None:
        return LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"request_id": request_id},
            next_check_after_seconds=10,
            expires_after_seconds=1800,
            max_attempts=180,
        )

    output = task["data"]
    parts = [output["text"]] if isinstance(output.get("text"), str) and output["text"].strip() else []
    for field in OUTPUTS:
        urls = output.get(field)
        if isinstance(urls, list):
            parts.extend(
                url for url in urls if isinstance(url, str) and url.startswith(("https://", "http://"))
            )
    if not parts:
        return failed(f"ShengSuanYun task {request_id} completed without text or output URLs.")

    usage = LLMUsage.empty_usage()
    usage.currency = "CNY"
    # Only the task response can identify the billing currency.
    if (
        type(task.get("cost")) in (int, Decimal)
        and isinstance(task.get("currency"), str)
        and task["currency"]
    ):
        usage.total_price = Decimal(task["cost"])
        usage.currency = task["currency"]
    return LLMPollingResult(
        status=LLMPollingStatus.SUCCEEDED,
        result=LLMResult(
            model=model, message=AssistantPromptMessage(content="\n".join(parts)), usage=usage
        ),
    )
