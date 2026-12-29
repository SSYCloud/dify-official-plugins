import json
import subprocess
import sys
import unittest
from contextlib import chdir
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

# Load the SDK's gevent hooks before requests imports SSL.
from dify_plugin import DifyPluginEnv

# isort: split

import requests
import yaml
from dify_plugin.core.plugin_registration import PluginRegistration
from dify_plugin.entities.model import ModelFeature, ModelPropertyKey, ModelType
from dify_plugin.entities.model.llm import LLMPollingStatus
from dify_plugin.entities.model.message import (
    ImagePromptMessageContent,
    PromptMessageTool,
    UserPromptMessage,
)
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)

PLUGIN = Path(__file__).resolve().parents[1]
MODEL = "deepseek/deepseek-v4-flash"
ENDPOINT = "https://router.shengsuanyun.com/api/v1/chat/completions"
TASKS = "https://router.shengsuanyun.com/api/v1/tasks/generations"
IMAGE = "openai/gpt-image-2"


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


class ShengsuanyunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with chdir(PLUGIN), patch.object(sys, "path", [str(PLUGIN), *sys.path]):
            registry = PluginRegistration(DifyPluginEnv())
            cls.provider = registry.get_model_provider_instance("shengsuanyun")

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
        media = json.loads((PLUGIN / "models/llm/media_inputs.json").read_text())
        self.assertCountEqual(media, [m for m in positions if self.llm.supports_polling(m, self.key)])
        self.assertIn(IMAGE, media)
        self.assertNotIn(MODEL, media)
        for model in media:
            schema = self.llm.get_model_schema(model)
            self.assertIsNone(schema.pricing)
            self.assertNotIn(ModelPropertyKey.CONTEXT_SIZE, schema.model_properties)
            self.assertEqual(self.llm.get_num_tokens(model, self.key, self.messages), 0)

    def test_media_payloads_follow_input_schema(self):
        tasks = [
            (IMAGE, "Sunset", {"prompt": "Sunset"}),
            ("ali/wan3.0-video", "Sunset", {"input": {"prompt": "Sunset"}}),
            ("bytedance/doubao-seedance-2-0", "Sunset", {"content": [{"type": "text", "text": "Sunset"}]}),
            (
                "openai/whisper",
                '{"file":"https://example.org/a.wav","chunking_strategy":"auto"}',
                {"file": "https://example.org/a.wav", "chunking_strategy": "auto"},
            ),
        ]
        for model, text, expected in tasks:
            self.post.return_value = response(
                {
                    "code": "success",
                    "data": {"request_id": "req-1", "task_id": "upstream", "status": "SUBMITTING"},
                }
            )
            result = self.llm.start_polling(
                model, self.key, [*self.messages, UserPromptMessage(content=text)]
            )
            self.assertEqual(result.status, LLMPollingStatus.RUNNING)
            self.assertEqual(result.plugin_state, {"request_id": "req-1"})
            self.assertGreater(result.max_attempts, 0)
            args, kwargs = self.post.call_args
            self.assertEqual(args, (TASKS,))
            self.assertEqual(kwargs["json"], {"model": model, **expected})
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-only")
            self.assertFalse(kwargs["allow_redirects"])

    def test_media_results_and_check_retries(self):
        state = {"request_id": "req-1"}
        urls = {
            kind: [f"https://example.org/{kind}"]
            for kind in ("image_urls", "video_urls", "audio_urls", "file_urls", "text_urls")
        }
        with patch("requests.get") as get:
            get.side_effect = [
                requests.Timeout(),
                response({}, 429),
                response({}, 503),
                response({"code": "success", "data": {**state, "status": "IN_PROGRESS"}}),
                response(
                    {
                        "code": "success",
                        "data": {
                            **state,
                            "status": "COMPLETED",
                            "cost": 3,
                            "data": {"text": "transcript", **urls},
                        },
                    }
                ),
            ]
            for _ in range(4):
                pending = self.llm.check_polling(IMAGE, self.key, state)
                self.assertEqual(pending.status, LLMPollingStatus.RUNNING)
                self.assertEqual(pending.plugin_state, state)
            done = self.llm.check_polling(IMAGE, self.key, state)
            self.assertEqual(get.call_args.args, (TASKS + "/req-1",))
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertEqual(done.status, LLMPollingStatus.SUCCEEDED)
            self.assertEqual(
                done.result.message.content.splitlines(), ["transcript", *(v[0] for v in urls.values())]
            )
            self.assertEqual(done.result.usage.total_price, 0)  # No billing currency in this response.
            self.assertEqual(done.result.usage.total_tokens, 0)
        self.post.assert_not_called()

    def test_media_immediate_result_and_invalid_responses(self):
        task = {"request_id": "job", "status": "COMPLETED", "data": {"text": "Done"}, "currency": "CNY"}
        self.post.return_value = response({"code": "success", "data": {**task, "cost": 0.1234}})
        result = self.llm.start_polling(IMAGE, self.key, self.messages)
        self.assertEqual(result.result.usage.total_price, Decimal("0.1234"))
        self.assertEqual(result.result.message.content, "Done")
        with patch("requests.get") as get:
            for invalid in (
                response({"code": "success", "data": task}),  # different request ID
                response({"code": "error", "data": task}),
                response({"error": "test-only"}, 403),
                response("not json"),
            ):
                get.return_value = invalid
                result = self.llm.check_polling(IMAGE, self.key, {"request_id": "other"})
                self.assertEqual(result.status, LLMPollingStatus.FAILED)
                self.assertNotIn("test-only", result.error)

    def test_media_errors_do_not_submit_or_leak_secrets(self):
        with self.assertRaises(CredentialsValidateFailedError):
            self.provider.validate_provider_credentials({**self.key, "validation_model": IMAGE})
        with self.assertRaises(InvokeBadRequestError):
            list(self.llm.invoke(IMAGE, self.key, self.messages))
        for text in (
            "",
            "not JSON",
            "{",
            "[]",
            "{}",
            '{"model":"other/model","prompt":"wrong"}',
            '{"callback_url":"https://example.org"}',
        ):
            result = self.llm.start_polling("openai/whisper", self.key, [UserPromptMessage(content=text)])
            self.assertEqual(result.status, LLMPollingStatus.FAILED)
        self.post.assert_not_called()
        self.post.side_effect = requests.Timeout("test-only")
        failed = self.llm.start_polling(IMAGE, self.key, self.messages)
        self.assertEqual(failed.status, LLMPollingStatus.FAILED)
        self.assertNotIn("test-only", failed.error)
        self.post.assert_called_once()
        with patch("requests.get") as get:
            for state in ({}, {"request_id": "../bad"}, {"request_id": None}):
                self.assertEqual(
                    self.llm.check_polling(IMAGE, self.key, state).status, LLMPollingStatus.FAILED
                )
            get.assert_not_called()
            for status in ("FAILED", "CANCELLED", "TIMEOUT", "UNKNOWN", "COMPLETED"):
                get.return_value = response(
                    {
                        "code": "success",
                        "data": {
                            "request_id": "abc",
                            "status": status,
                            "fail_reason": "test-only",
                            "data": {},
                        },
                    }
                )
                result = self.llm.check_polling(IMAGE, self.key, {"request_id": "abc"})
                self.assertEqual(result.status, LLMPollingStatus.FAILED)
                self.assertNotIn("test-only", result.error)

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

    def test_chat_usage_at_catalog_rates(self):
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
            price = self.llm.get_model_schema(MODEL).pricing
            self.assertEqual(chunk.delta.usage.currency, "CNY")
            self.assertEqual(
                chunk.delta.usage.total_price,
                (
                    chunk.delta.usage.prompt_tokens * price.input
                    + chunk.delta.usage.completion_tokens * price.output
                )
                * price.unit,
            )
            payload = json.loads(self.post.call_args.kwargs["data"])
            self.assertEqual(payload["max_tokens"], 17)
            self.assertNotIn("stream_options", payload)
        self.assertEqual(self.key, {"api_key": "test-only"})

    def test_stream_reads_usage_after_finish(self):
        self.post.return_value = response(
            'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":2,"total_tokens":11,'
            '"total_price":"0.000021","currency":"CNY"}}\n\n'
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

    def test_other_model_types_and_voice_values(self):
        for kind, folder in ((ModelType.TEXT_EMBEDDING, "text_embedding"), (ModelType.TTS, "tts")):
            positions = yaml.safe_load((PLUGIN / "models" / folder / "_position.yaml").read_text())
            instance = self.provider.get_model_instance(kind)
            self.assertCountEqual(positions, [m.model for m in instance.predefined_models()])
            self.assertEqual(len(positions), len(set(positions)))
        tts = self.provider.get_model_instance(ModelType.TTS)
        voices = tts.get_tts_model_voices("runway/eleven_multilingual_v2", self.key, "zh-Hans")
        self.assertIn({"name": "Maya", "value": "Maya"}, voices)
        self.assertEqual(len(voices), len({v["value"] for v in voices}))

    def test_speech_uses_preset_and_downloads_without_key(self):
        model = "runway/eleven_multilingual_v2"
        tts = self.provider.get_model_instance(ModelType.TTS)
        self.post.return_value = response(
            {"code": "success", "data": {"request_id": "abcd", "status": "PENDING"}}
        )
        audio = "https://files.shengsuanyun.com/test.mp3"
        completed = {"request_id": "abcd", "status": "COMPLETED", "data": {"audio_urls": [audio]}}
        file = response({})
        file._content = b"audio"
        with patch("time.sleep"), patch("requests.get") as get:
            get.side_effect = [response({"code": "success", "data": completed}), file]
            data = b"".join(tts.invoke(model, "tenant", self.key, "你好", "Maya"))
            self.assertEqual(data, b"audio")
            self.post.assert_called_once()
            self.assertEqual(self.post.call_args.args, (TASKS,))
            self.assertEqual(
                self.post.call_args.kwargs["json"],
                {
                    "model": model,
                    "promptText": "你好",
                    "voice": {"type": "runway-preset", "presetId": "Maya"},
                },
            )
            self.assertEqual([c.args[0] for c in get.call_args_list], [TASKS + "/abcd", audio])
            self.assertNotIn("headers", get.call_args.kwargs)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_speech_rejects_bad_inputs_and_failed_validation(self):
        model = "runway/eleven_multilingual_v2"
        tts = self.provider.get_model_instance(ModelType.TTS)
        for text, voice in (("你好", model), ("", "Maya"), ("字" * 1001, "Maya")):
            with self.assertRaises(InvokeError):
                list(tts.invoke(model, "tenant", self.key, text, voice))
        self.post.assert_not_called()
        self.post.return_value = response({"error": "test-only"}, 401)
        with self.assertRaises(CredentialsValidateFailedError) as caught:
            tts.validate_credentials(model, self.key)
        self.assertNotIn("test-only", str(caught.exception))
        self.post.assert_called_once()

    def test_embeddings_send_text_and_keep_long_input(self):
        embed = self.provider.get_model_instance(ModelType.TEXT_EMBEDDING)
        model = "baai/bge-m3"
        self.post.side_effect = [
            response({"data": [{"embedding": v}], "usage": {"total_tokens": 2}})
            for v in ([1, 0], [0, 1], [3, 4])
        ]
        with (
            patch.object(embed, "_get_num_tokens_by_gpt2", side_effect=len),
            patch.object(embed, "_get_context_size", return_value=2),
        ):
            result = embed.invoke(model, self.key, ["编程助手", "测试"])
        calls = self.post.call_args_list
        self.assertEqual(
            [json.loads(c.kwargs["data"])["input"] for c in calls], [["编程"], ["助手"], ["测试"]]
        )
        self.assertEqual(calls[0].args[0], "https://router.shengsuanyun.com/api/v1/embeddings")
        self.assertEqual(calls[0].kwargs["headers"]["Authorization"], "Bearer test-only")
        self.assertEqual(result.usage.total_tokens, 6)
        self.assertAlmostEqual(result.embeddings[0][0], 2**-0.5)
        self.assertEqual(result.embeddings[1], [0.6, 0.8])

    def test_base_url_is_consistent(self):
        for base in ("https://gateway.example/api/", "https://gateway.example/api/v1/"):
            key = {**self.key, "base_url": base}
            urls = "https://gateway.example/api/v1/"
            self.post.return_value = response({"choices": [{"message": {"content": "Hi"}}]})
            self.provider.validate_provider_credentials(key)
            self.assertEqual(self.post.call_args.args[0], urls + "chat/completions")
            self.post.return_value = response(
                {"code": "success", "data": {"request_id": "ab", "status": "QUEUED"}}
            )
            self.llm.start_polling(IMAGE, key, self.messages)
            self.assertEqual(self.post.call_args.args[0], urls + "tasks/generations")
            self.post.return_value = response({"model": "baai/bge-m3"})
            embed = self.provider.get_model_instance(ModelType.TEXT_EMBEDDING)
            embed.validate_credentials("baai/bge-m3", key)
            self.assertEqual(self.post.call_args.kwargs["url"], urls + "embeddings")


class SyncTests(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, "path", [str(PLUGIN), *sys.path]):
            from scripts import sync_models
        self.sync = sync_models
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(sync_models, "ROOT", self.root))
        self.get = self.enterContext(patch("requests.get"))
        self.chat = {
            "api_name": MODEL,
            "name": "Chat",
            "support_apis": ["/v1/chat/completions"],
            "architecture": {"input": "text+image"},
            "max_tokens": 128,
            "context_window": 1024,
            "pricing": {"input_price": 1.125, "output_price": 4, "currency": "CNY"},
        }
        self.media = {
            "api_name": "runway/eleven_multilingual_v2",
            "name": "Speech",
            "support_apis": ["/v1/tasks/generations"],
            "input_schema": json.dumps(
                {
                    "properties": {
                        "promptText": {"maxLength": 1000},
                        "voice": {"properties": {"presetId": {"enum": ["Maya"], "default": "Maya"}}},
                    }
                }
            ),
        }
        self.embedding = {
            "api_name": "a/embedding",
            "name": "Embed",
            "supported_apis": "/v1/embeddings",
            "context": 0,
            "pricing": {"input_price": 220, "currency": "USD"},
        }

    def catalogs(self, extra=(), total=1):
        self.get.side_effect = [
            response({"success": True, "data": [self.chat, *extra]}),
            response({"success": True, "data": [self.media, {**self.media, "api_name": MODEL}]}),
            response({"code": 0, "data": {"infos": [self.embedding], "total": total}}),
        ]

    def test_catalog_prices_ids_and_routing(self):
        self.catalogs(
            [
                {**self.chat, "api_name": "chat:thinking"},
                {**self.chat, "api_name": "other/ocr", "max_tokens": 0, "context_window": 0},
                {**self.chat, "api_name": "other/unsupported", "support_apis": ["/v1/realtime"]},
            ]
        )
        self.sync.sync()
        self.assertEqual(self.get.call_count, 3)
        for call in self.get.call_args_list:
            self.assertNotIn("headers", call.kwargs)
            self.assertIn("timeout", call.kwargs)
            self.assertFalse(call.kwargs["allow_redirects"])
        llm = self.root / "llm"
        self.assertEqual(
            yaml.safe_load((llm / "_position.yaml").read_text()),
            [MODEL, "chat:thinking", "other/ocr", self.media["api_name"]],
        )
        self.assertEqual(
            json.loads((llm / "media_inputs.json").read_text()), {self.media["api_name"]: "json"}
        )
        chat = yaml.safe_load((llm / "other/chat-thinking.yaml").read_text())
        self.assertEqual(chat["model"], "chat:thinking")
        self.assertEqual(
            chat["pricing"], {"input": "1.125", "output": "4", "currency": "CNY", "unit": "0.000001"}
        )
        self.assertIn("vision", chat["features"])
        ocr = yaml.safe_load((llm / "other/ocr.yaml").read_text())
        self.assertNotIn("max_tokens", [r["name"] for r in ocr["parameter_rules"]])
        embed = yaml.safe_load((self.root / "text_embedding/embedding.yaml").read_text())
        self.assertEqual(embed["pricing"], {"input": "0.022", "currency": "USD", "unit": "0.000001"})

    def test_invalid_or_incomplete_catalog_writes_nothing(self):
        for name in ("../invalid", MODEL, "foo/bar/baz"):
            self.catalogs([{**self.chat, "api_name": name}])
            with self.assertRaises(ValueError):
                self.sync.sync(prune=True)
        self.catalogs(total=2)
        with self.assertRaises(ValueError):
            self.sync.sync(prune=True)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_prune_requires_review(self):
        old = self.root / "llm/provider/old.yaml"
        old.parent.mkdir(parents=True)
        old.write_text("old")
        self.catalogs()
        with self.assertRaisesRegex(ValueError, "obsolete"):
            self.sync.sync()
        self.assertEqual(old.read_text(), "old")
        self.assertEqual(list(self.root.rglob("*.yaml")), [old])
        self.catalogs()
        self.sync.sync(prune=True)
        self.assertFalse(old.exists())

    def test_package_only_replaces_previous_build_after_success(self):
        plugin = self.root / "models/shengsuanyun"
        plugin.mkdir(parents=True)
        self.sync.ROOT = plugin / "models"
        (plugin / "manifest.yaml").write_text("name: shengsuanyun\nversion: 0.0.2\n")
        project = plugin / "pyproject.toml"
        project.write_text('[project]\nversion = "0.0.1"\n')
        output = self.root / "shengsuanyun-0.0.2.difypkg"
        output.write_bytes(b"old")

        def build(cmd, *, cwd, check):
            self.assertEqual(cwd, plugin)
            self.assertTrue(check)
            if cmd[0] == "dify":
                self.assertEqual(cmd[1:-1], ["plugin", "package", ".", "-o"])
                Path(cmd[-1]).write_bytes(b"new")
            else:
                self.assertEqual(cmd, [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-b"])

        with patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "Version mismatch"):
                self.sync.package()
            run.assert_not_called()
            project.write_text('[project]\nversion = "0.0.2"\n')
            run.side_effect = subprocess.CalledProcessError(1, "unittest")
            with self.assertRaises(subprocess.CalledProcessError):
                self.sync.package()
            run.assert_called_once()
            self.assertEqual(output.read_bytes(), b"old")

            run.reset_mock()
            run.side_effect = build
            self.sync.package()
            self.assertEqual([c.args[0][0] for c in run.call_args_list], [sys.executable, "dify"])
            self.assertEqual(output.read_bytes(), b"new")
