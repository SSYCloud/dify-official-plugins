import json
import sys
import unittest
from contextlib import chdir
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

# Load the SDK's gevent hooks before requests imports SSL.
from dify_plugin import DifyPluginEnv

# isort: split

import requests
import yaml
from dify_plugin.core.plugin_registration import PluginRegistration
from dify_plugin.entities.model import ModelFeature, ModelPropertyKey, ModelType
from dify_plugin.entities.model.message import (
    ImagePromptMessageContent,
    PromptMessageTool,
    UserPromptMessage,
)
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)

PLUGIN = Path(__file__).resolve().parents[1]
MODEL = "deepseek/deepseek-v4-flash"
ENDPOINT = "https://router.cogfoundry.ai/api/v1/chat/completions"


def response(body, status=200):
    result = requests.Response()
    result.status_code = status
    if isinstance(body, str):
        result.headers["Content-Type"] = "text/event-stream"
    else:
        body = json.dumps(body)
        result.headers["Content-Type"] = "application/json"
    result._content = body.encode()
    result._content_consumed = True
    return result


class CogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with chdir(PLUGIN), patch.object(sys, "path", [str(PLUGIN), *sys.path]):
            registry = PluginRegistration(DifyPluginEnv())
            cls.provider = registry.get_model_provider_instance("cog")

    def setUp(self):
        self.llm = self.provider.get_model_instance(ModelType.LLM)
        self.key = {"api_key": "test-only"}
        self.messages = [UserPromptMessage(content="Hello")]
        self.post = self.enterContext(patch("requests.post"))

    def test_catalog(self):
        positions = yaml.safe_load((PLUGIN / "models/llm/_position.yaml").read_text())
        self.assertCountEqual(positions, [m.model for m in self.llm.predefined_models()])
        self.assertIn(MODEL, positions)
        self.assertEqual(len(positions), len(set(positions)))

    def test_provider_checks_the_selected_model(self):
        self.post.return_value = response({"choices": [{"message": {"content": "pong"}}]})
        for model in ("", "other/restricted"):
            self.provider.validate_provider_credentials({**self.key, "validation_model": model})
            args, kwargs = self.post.call_args
            self.assertEqual(args, (ENDPOINT,))
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-only")
            self.assertEqual(kwargs["json"]["model"], model or MODEL)
            self.assertEqual(kwargs["json"]["max_tokens"], 5)
            self.assertFalse(kwargs["allow_redirects"])

    def test_invalid_inputs_fail_before_network(self):
        for key in (
            {},
            {"api_key": " "},
            {**self.key, "context_size": "-1"},
            {**self.key, "max_tokens_to_sample": "x"},
        ):
            with self.assertRaises(CredentialsValidateFailedError):
                self.llm.validate_credentials(MODEL, key)
        self.post.assert_not_called()

    def test_failed_key_checks(self):
        for result in (
            response({"error": "test-only"}, 401),
            response({"choices": []}),
            response("bad json"),
        ):
            self.post.return_value = result
            with self.assertRaises(CredentialsValidateFailedError) as caught:
                self.provider.validate_provider_credentials(self.key)
            self.assertNotIn("test-only", str(caught.exception))
        self.post.side_effect = requests.Timeout()
        with self.assertRaises(CredentialsValidateFailedError):
            self.provider.validate_provider_credentials(self.key)

    def test_block_usage_is_reported_without_local_pricing_or_tokenization(self):
        for usage in (
            None,
            {"prompt_tokens": 13},
            {"prompt_tokens": 0, "completion_tokens": 4, "total_tokens": 4},
        ):
            self.post.return_value = response({"choices": [{"message": {"content": "Hi"}}], "usage": usage})
            with patch.object(self.llm, "_get_num_tokens_by_gpt2", side_effect=AssertionError):
                (chunk,) = self.llm.invoke(MODEL, self.key, self.messages, {"max_tokens": 17}, stream=False)
            self.assertEqual(chunk.delta.message.content, "Hi")
            self.assertEqual(chunk.delta.usage.prompt_tokens, (usage or {}).get("prompt_tokens", 0))
            self.assertEqual(chunk.delta.usage.completion_tokens, (usage or {}).get("completion_tokens", 0))
            self.assertEqual(chunk.delta.usage.total_price, 0)
            payload = json.loads(self.post.call_args.kwargs["data"])
            self.assertEqual(payload["max_tokens"], 17)
            self.assertNotIn("stream_options", payload)
        self.assertEqual(self.key, {"api_key": "test-only"})

    def test_stream_reads_usage_after_finish(self):
        self.post.return_value = response(
            'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":2,"total_tokens":11,'
            '"total_price":"0.000021","currency":"USD"}}\n\n'
            "data: [DONE]\n\n"
        )
        chunks = list(self.llm.invoke(MODEL, self.key, self.messages))
        self.assertEqual("".join(c.delta.message.content or "" for c in chunks), "Hi")
        self.assertEqual(chunks[-1].delta.usage.total_tokens, 11)
        self.assertEqual(chunks[-1].delta.usage.total_price, Decimal("0.000021"))
        payload = json.loads(self.post.call_args.kwargs["data"])
        self.assertTrue(payload["stream_options"]["include_usage"])

    def test_custom_model_vision_and_tools(self):
        credentials = {
            **self.key,
            "context_size": "8192",
            "max_tokens_to_sample": "1024",
            "function_calling_type": "tool_call",
            "vision_support": "support",
        }
        schema = self.llm.get_model_schema("custom/chat", credentials)
        self.assertEqual(schema.model_properties[ModelPropertyKey.CONTEXT_SIZE], 8192)
        self.assertIn(ModelFeature.VISION, schema.features)
        self.assertIn(ModelFeature.MULTI_TOOL_CALL, schema.features)
        image = ImagePromptMessageContent(format="png", mime_type="image/png", base64_data="YQ==")
        tool = PromptMessageTool(name="lookup", description="Lookup", parameters={"type": "object"})
        self.post.return_value = response({"choices": [{"message": {"content": "Hi"}}]})
        list(
            self.llm.invoke(
                "custom/chat", credentials, [UserPromptMessage(content=[image])], tools=[tool], stream=False
            )
        )
        args, kwargs = self.post.call_args
        self.assertEqual(args, (ENDPOINT,))
        payload = json.loads(kwargs["data"])
        self.assertEqual(payload["model"], "custom/chat")
        self.assertEqual(payload["messages"][0]["content"][0]["type"], "image_url")
        self.assertEqual(payload["tools"][0]["function"]["name"], "lookup")
        self.assertNotIn("api_key", payload)

    def test_http_errors_do_not_expose_response_bodies(self):
        for status, error in [
            (401, InvokeAuthorizationError),
            (402, InvokeBadRequestError),
            (403, InvokeAuthorizationError),
            (429, InvokeRateLimitError),
            (503, InvokeServerUnavailableError),
        ]:
            self.post.return_value = response({"error": "test-only"}, status)
            with self.assertRaises(error) as caught:
                list(self.llm.invoke(MODEL, self.key, self.messages))
            self.assertNotIn("test-only", str(caught.exception))
