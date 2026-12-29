from math import hypot

from dify_plugin import OAICompatEmbeddingModel
from dify_plugin.entities.model import EmbeddingInputType
from dify_plugin.entities.model.text_embedding import TextEmbeddingResult
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeBadRequestError,
)

from models.gateway import base_url


class ShengsuanyunTextEmbeddingModel(OAICompatEmbeddingModel):
    def validate_credentials(self, model: str, credentials: dict) -> None:
        if not (credentials.get("api_key") or "").strip():
            raise CredentialsValidateFailedError("A ShengSuanYun API key is required.")
        super().validate_credentials(model, {**credentials, "endpoint_url": base_url(credentials)})

    def _invoke(
        self,
        model: str,
        credentials: dict,
        texts: list[str],
        user: str | None = None,
        input_type: EmbeddingInputType = EmbeddingInputType.DOCUMENT,
    ) -> TextEmbeddingResult:
        # Preserve long documents instead of letting the compatible client truncate them.
        limit = self._get_context_size(model, credentials)
        if limit <= 0:
            raise InvokeBadRequestError("The embedding context size must be positive.")
        chunks, weights, ends = [], [], []
        for text in texts:
            pending = [text]
            while pending:
                part = pending.pop()
                count = self._get_num_tokens_by_gpt2(part)
                if count > limit:
                    if len(part) <= 1:
                        raise InvokeBadRequestError("The embedding context size is too small.")
                    middle = len(part) // 2
                    pending.extend((part[middle:], part[:middle]))
                    continue
                chunks.append(part)
                weights.append(count or 1)
            ends.append(len(chunks))

        result = super()._invoke(
            model, {**credentials, "endpoint_url": base_url(credentials)}, chunks, user, input_type
        )
        # Keep one normalized, token-weighted vector per original document.
        vectors = []
        start = 0
        for end in ends:
            parts = result.embeddings[start:end]
            sizes = weights[start:end]
            vector = [sum(v * w for v, w in zip(values, sizes)) for values in zip(*parts)]
            norm = hypot(*vector)
            if not norm:
                raise InvokeBadRequestError("Received a zero embedding vector.")
            vectors.append([v / norm for v in vector])
            start = end
        return TextEmbeddingResult(model=model, embeddings=vectors, usage=result.usage)
