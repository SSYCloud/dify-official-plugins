import time
from collections.abc import Iterator
from contextlib import closing

import requests
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeBadRequestError,
    InvokeError,
    InvokeServerUnavailableError,
)
from dify_plugin.interfaces.model.tts_model import TTSModel

from models.gateway import request_task


class ShengsuanyunTTSModel(TTSModel):
    def validate_credentials(self, model: str, credentials: dict, user: str | None = None) -> None:
        voice = self._get_model_default_voice(model, credentials)
        try:
            with closing(self._invoke(model, "", credentials, "你好", voice)) as stream:
                next(stream)
        except (InvokeError, StopIteration) as exc:
            raise CredentialsValidateFailedError(str(exc) or "No audio returned.") from None

    def _invoke(
        self,
        model: str,
        tenant_id: str,
        credentials: dict,
        content_text: str,
        voice: str,
        user: str | None = None,
    ) -> Iterator[bytes]:
        voices = self.get_tts_model_voices(model, credentials) or []
        voice = voice or self._get_model_default_voice(model, credentials)
        if not voice or voice not in {v["value"] for v in voices}:
            raise InvokeBadRequestError("Choose a supported ShengSuanYun voice preset.")
        limit = self._get_model_word_limit(model, credentials)
        if not content_text.strip() or (limit and len(content_text.encode("utf-16-le")) // 2 > limit):
            raise InvokeBadRequestError("Check the speech text and model length limit.")

        body = {
            "model": model,
            "promptText": content_text,
            "voice": {"type": "runway-preset", "presetId": voice},
        }
        # Dify's TTS interface expects audio bytes within the original request.
        deadline = time.monotonic() + 75
        job, task = request_task(credentials, body=body)
        while task is None:
            if time.monotonic() + 2 >= deadline:
                raise InvokeServerUnavailableError(f"Check ShengSuanYun task {job} before retrying.")
            time.sleep(2)
            job, task = request_task(credentials, request_id=job)

        urls = task["data"].get("audio_urls")
        if not isinstance(urls, list) or not urls:
            raise InvokeError("Missing ShengSuanYun audio output.")
        for url in urls:
            if not isinstance(url, str) or not url.startswith("https://"):
                raise InvokeError("Invalid ShengSuanYun audio URL.")
            try:
                # Never forward the gateway API key to file storage.
                with requests.get(url, stream=True, timeout=(5, 15), allow_redirects=False) as response:
                    if response.status_code != 200:
                        raise InvokeError(f"Audio download failed (HTTP {response.status_code}).")
                    yield from response.iter_content(chunk_size=8192)
            except requests.RequestException:
                raise InvokeServerUnavailableError("Audio download failed.") from None

    @property
    def _invoke_error_mapping(self) -> dict:
        return {InvokeServerUnavailableError: [requests.RequestException]}
