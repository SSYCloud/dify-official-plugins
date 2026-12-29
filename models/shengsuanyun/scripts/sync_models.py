"""Refresh ShengSuanYun's bundled models from its public catalogs."""

import argparse
import json
import re
import subprocess
import sys
import tomllib
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import requests
import yaml

ROOT = Path(__file__).resolve().parents[1] / "models"
CATALOG = "https://router.shengsuanyun.com/api/v1/models"
EMBEDDINGS = "https://api.shengsuanyun.com/modelrouter/list?page=1&pageSize=100&modelTypeId=2"
MODEL_ID = re.compile(r"(?:[\w-]+/)?[\w-][\w.:-]*")
UNIT = "0.000001"


def fetch(url: str) -> dict:
    with requests.get(url, timeout=(10, 30), allow_redirects=False) as response:
        response.raise_for_status()
        return response.json(parse_float=Decimal)


def select(items: list, endpoint: str) -> dict:
    models = {}
    for item in items:
        apis = item["supported_apis"].split(",") if endpoint == "/v1/embeddings" else item["support_apis"]
        if endpoint not in apis:
            continue
        model = item["api_name"]
        if model in models or not MODEL_ID.fullmatch(model):
            raise ValueError(f"Duplicate or invalid model ID: {model}")
        models[model] = item
    if not models:
        raise ValueError(f"No models for {endpoint}")
    return models


def router_models(url: str, endpoint: str) -> dict:
    catalog = fetch(url)
    if catalog.get("success") is not True or not isinstance(catalog.get("data"), list):
        raise ValueError(f"Invalid catalog from {url}")
    return select(catalog["data"], endpoint)


def chat_config(item: dict) -> dict:
    features = ["agent-thought"]
    if "image" in item["architecture"]["input"].split("+"):
        features.append("vision")
    properties = {"mode": "chat"}
    if item["context_window"] > 0:
        properties["context_size"] = item["context_window"]
    rules = []
    if (limit := item["max_tokens"]) > 0:
        rules.append(
            {
                "name": "max_tokens",
                "use_template": "max_tokens",
                "default": limit,
                "min": 1,
                "max": limit,
            }
        )
    rules.append({"name": "response_format", "use_template": "response_format"})
    config = {
        "model": item["api_name"],
        "label": {"en_US": item["name"]},
        "model_type": "llm",
        "features": features,
        "model_properties": properties,
        "parameter_rules": rules,
    }
    price = item["pricing"]
    # Router rates are already per million tokens. Per-request models have no token rates.
    if not price.get("price") or price["input_price"] or price["output_price"]:
        config["pricing"] = {
            "input": str(price["input_price"]),
            "output": str(price["output_price"]),
            "currency": price["currency"],
            "unit": UNIT,
        }
    return config


def embeddings() -> dict:
    catalog = fetch(EMBEDDINGS)
    data = catalog["data"]
    if catalog.get("code") != 0 or data["total"] != len(data["infos"]):
        raise ValueError("Incomplete embedding catalog")
    configs = {}
    for model, item in select(data["infos"], "/v1/embeddings").items():
        price = item["pricing"]
        # The console list uses ten-thousandths of the quoted currency per million tokens.
        configs[model] = {
            "model": model,
            "label": {"en_US": item["name"]},
            "model_type": "text-embedding",
            "model_properties": {"context_size": item["context"]} if item["context"] else {},
            "pricing": {
                "input": str(Decimal(price["input_price"]) / 10000),
                "currency": price["currency"],
                "unit": UNIT,
            },
        }
    return configs


def media_input(schema: dict) -> str:
    for variant in schema.get("oneOf") or schema.get("anyOf") or [schema]:
        fields = variant.get("properties", {})
        required = set(variant.get("required", [])) - {"model"}
        if required == {"prompt"} and fields.get("prompt", {}).get("type") == "string":
            return "prompt"
        nested = fields.get("input", {})
        if required == {"input"} and nested.get("required") == ["prompt"]:
            return "input.prompt"
        content = fields.get("content", {}).get("items", {}).get("properties", {})
        if required == {"content"} and "text" in content.get("type", {}).get("enum", []):
            return "content"
    return "json"


def tts_config(model: str, schema: dict) -> dict:
    fields = schema["properties"]
    preset = fields["voice"]["properties"]["presetId"]
    if preset["default"] not in preset["enum"] or fields["promptText"]["maxLength"] <= 0:
        raise ValueError(f"Invalid voice presets for {model}")
    return {
        "model": model,
        "model_type": "tts",
        "model_properties": {
            "default_voice": preset["default"],
            "audio_type": "mp3",
            "word_limit": fields["promptText"]["maxLength"],
            "voices": [{"name": voice, "mode": voice, "language": ["zh-Hans"]} for voice in preset["enum"]],
        },
    }


def sync(*, prune: bool = False) -> None:
    chat = router_models(CATALOG, "/v1/chat/completions")
    if "deepseek/deepseek-v4-flash" not in chat:
        raise ValueError("Update the default validation model before publishing")
    media = router_models(f"{CATALOG}/multimodal", "/v1/tasks/generations")
    llm = {model: chat_config(item) for model, item in chat.items()}
    inputs, tts = {}, {}
    for model, item in media.items():
        schema = json.loads(item.get("input_schema") or "{}")
        if model == "runway/eleven_multilingual_v2":
            tts[model] = tts_config(model, schema)
        if model in llm:
            continue
        inputs[model] = media_input(schema)
        llm[model] = {
            "model": model,
            "label": {"en_US": item["name"]},
            "model_type": "llm",
            "features": ["polling"],
            "model_properties": {"mode": "chat"},
        }

    groups = {"llm": llm, "text_embedding": embeddings(), "tts": tts}
    files = {}
    stale = set()
    for kind, configs in groups.items():
        if not configs:
            raise ValueError(f"Empty {kind} catalog")
        directory = ROOT / kind
        paths = directory.glob("*.yaml" if kind == "text_embedding" else "*/*.yaml")
        existing = {p for p in paths if p.name != "_position.yaml"}
        # Keep the repository's vendor directory names even if the display name changes.
        folders = {p.parent.name.lower(): p.parent.name for p in existing}
        folders.update({"meta": "Meta.AI", "x-ai": "xAI"})
        filenames = set()
        for model, config in configs.items():
            prefix, _, name = model.rpartition("/")
            folder = "" if kind == "text_embedding" else folders.get(prefix, prefix or "other")
            path = directory / folder / (name.replace(":", "-") + ".yaml")
            if path.name == "_position.yaml" or str(path).casefold() in filenames:
                raise ValueError(f"Duplicate filename: {path}")
            filenames.add(str(path).casefold())
            files[path] = yaml.safe_dump(config, sort_keys=False, allow_unicode=True)
        stale.update(existing - files.keys())
        files[directory / "_position.yaml"] = yaml.safe_dump(list(configs))
    files[ROOT / "llm/media_inputs.json"] = json.dumps(inputs, indent=2) + "\n"

    if stale and not prune:
        for path in sorted(stale):
            print(f"Obsolete: {path.relative_to(ROOT)}")
        raise ValueError(f"Review {len(stale)} obsolete definitions, then rerun with --prune")
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    for path in stale:
        path.unlink()
    print(
        f"{len(chat)} chat, {len(inputs)} media, {len(groups['text_embedding'])} embeddings, {len(tts)} TTS",
        flush=True,
    )


def package() -> None:
    plugin = ROOT.parent
    manifest = yaml.safe_load((plugin / "manifest.yaml").read_text(encoding="utf-8"))
    project = tomllib.loads((plugin / "pyproject.toml").read_text(encoding="utf-8"))
    version = manifest["version"]
    if version != project["project"]["version"]:
        raise ValueError("Version mismatch between manifest.yaml and pyproject.toml")

    tests = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-b"]
    subprocess.run(tests, cwd=plugin, check=True)
    output = plugin.parents[1] / f"{manifest['name']}-{version}.difypkg"
    with TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / output.name
        subprocess.run(["dify", "plugin", "package", ".", "-o", str(archive)], cwd=plugin, check=True)
        archive.replace(output)
    print(f"Packaged: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prune", action="store_true", help="Remove obsolete model YAML files")
    parser.add_argument("--package", action="store_true", help="Test and package after sync")
    args = parser.parse_args()
    try:
        sync(prune=args.prune)
        if args.package:
            package()
    except (ValueError, requests.RequestException, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
