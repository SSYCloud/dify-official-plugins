from dify_plugin import ModelProvider
from dify_plugin.entities.model import ModelType


class ShengsuanyunModelProvider(ModelProvider):
    def validate_provider_credentials(self, credentials: dict) -> None:
        # The public /models catalog does not authenticate the key.
        model = (credentials.get("validation_model") or "").strip() or "deepseek/deepseek-v4-flash"
        self.get_model_instance(ModelType.LLM).validate_credentials(model, credentials)
