"""Regenerate CogFoundry's packaged model definitions from the public API before release."""

import re
from decimal import Decimal
from pathlib import Path

import requests
import yaml

LLM_DIR = Path(__file__).resolve().parents[1] / "models" / "llm"


def model_config(item: dict) -> dict:
    features = ["agent-thought"]
    if "image" in item["architecture"]["input"].split("+"):
        features.append("vision")
    pricing = item["pricing"]
    return {
        "model": item["api_name"],
        "label": {"en_US": item["name"]},
        "model_type": "llm",
        "features": features,
        "model_properties": {"mode": "chat", "context_size": item["context_window"]},
        "parameter_rules": [
            {
                "name": "max_tokens",
                "use_template": "max_tokens",
                "default": item["max_tokens"],
                "min": 1,
                "max": item["max_tokens"],
            },
            {"name": "response_format", "use_template": "response_format"},
        ],
        "pricing": {
            "input": str(pricing["input_price"]),
            "output": str(pricing["output_price"]),
            "currency": pricing["currency"],
            "unit": "0.000001",
        },
    }


def main() -> None:
    with requests.get("https://router.cogfoundry.ai/api/v1/models", timeout=(10, 30)) as response:
        response.raise_for_status()
        catalog = response.json(parse_float=Decimal)

    models = {}
    for item in catalog["data"]:
        if "/v1/chat/completions" not in item["support_apis"]:
            continue
        model = item["api_name"]
        if model in models or not re.fullmatch(r"[\w-]+/[\w-][\w.-]*", model):
            raise ValueError(f"Duplicate or unsupported model ID: {model}")
        models[model] = model_config(item)
    if not catalog["success"] or not models:
        raise ValueError("No CogFoundry chat models returned")

    existing = {path.relative_to(LLM_DIR).with_suffix("").as_posix() for path in LLM_DIR.glob("*/*.yaml")}
    removed = existing - models.keys()
    if removed:
        raise ValueError(f"Review models missing from the API before updating: {sorted(removed)}")

    for model, config in models.items():
        path = LLM_DIR / f"{model}.yaml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (LLM_DIR / "_position.yaml").write_text(yaml.safe_dump(list(models)), encoding="utf-8")


if __name__ == "__main__":
    main()
