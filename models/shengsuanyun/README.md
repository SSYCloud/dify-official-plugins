# ShengSuanYun AI Gateway

**Author** `ssycloud/shengsuanyun` · [Simplified Chinese](readme/README_zh_Hans.md) · [Source code](https://github.com/SSYCloud/dify-official-plugins/tree/ssy/models/shengsuanyun) · [Privacy](PRIVACY.md)

## Choose models in Dify. Manage access and costs in ShengSuanYun.

Use one ShengSuanYun project API key across Dify workflows, agents, and chat apps. You can choose a different model for each step without adding each provider’s API key to Dify.

1. **Match each step to a model.** In a product listing workflow, DeepSeek can extract specs from supplier documents, GPT can draft the listing, and Claude can check it against the source. If the supplier says “water-repellent” but the draft says “fully waterproof,” Claude can flag the claim for review.
2. **Roll out a new model gradually.** On the Enterprise plan, use weighted routing to send a small share of reviews to a new model. Compare review quality, response times, and costs before adjusting the split for all workflows that use the same route ID.
3. **Set up automatic failover.** On the Enterprise plan, choose backup models for the same route. If a request meets your failover conditions, the gateway tries the backups in the order you specify.
4. **Set separate limits for testing and production.** Choose which models your team can use in each project. Give each environment its own API key with separate spending and rate limits.
5. **Track usage and costs.** View trends in project analytics. To investigate a slow response, search the logs by request ID to see which model handled the request, how long it took, and what ShengSuanYun charged.
6. **Bring your own key (BYOK).** On the Enterprise plan, add your existing provider keys to the gateway. Your team can then use approved models in Dify with a single project API key.

## Get started

1. **Install the plugin.** Add ShengSuanYun AI Gateway to your Dify workspace.
2. **Get a project API key.** In the [ShengSuanYun console](https://enterprise.shengsuanyun.com/), open API Keys in your project. Create a key for Dify and copy it.
3. **Connect Dify.** Go to **Integrations → Model Provider**, find **ShengSuanYun AI Gateway**, and click **Add API Key**. Paste your key and save.
4. **Test the connection.** In a workflow or agent, select a model under ShengSuanYun AI Gateway and run a test prompt. Once you get a response, look up the request by time and model in your project logs.

> Saving sends one billable `ping` request with up to five output tokens. The default is `deepseek/deepseek-v4-flash`. If your key has restricted access, enter an allowed chat model ID for this check.

## Model availability and billing

Available models depend on your plugin version and project API key permissions. Weighted routing and failover require the Enterprise plan. To use these features, send requests to a configured route ID. Requests sent directly to a model ID bypass these rules.

For models billed through ShengSuanYun, you pay for what you use. For requests billed to your own provider account, check that provider’s invoice.

## About ShengSuanYun

ShengSuanYun helps developers and teams use models from multiple providers through one gateway. Teams can manage access, route requests, and track costs across projects.

[Website](https://www.shengsuanyun.com/) | [Get an API key](https://enterprise.shengsuanyun.com/) | [Documentation](https://lean.shengsuanyun.com/apidocs/egw-start)

## Configuration notes

The default Base URL is `https://router.shengsuanyun.com/api/v1`. Only change it to a trusted gateway that should receive the key and inputs. To add another compatible chat model, use its full model ID, context window and output limit. Enable vision or tools only when supported.

If you have the previous provider installed, configure this one separately. Select the new provider and model in a copy of your workflow before switching live apps.

## Generate media

In a Workflow LLM node with polling support, select `bytedance/doubao-seedream-5-5` and enter “A blue sailboat at sunrise” in the last **USER** message. For advanced inputs, provide one JSON object matching the model's `input_schema` in the [media catalog](https://router.shengsuanyun.com/api/v1/models/multimodal). For example, with `bytedance/doubao-seedance-2-0` use the following input.

```json
{"content":[{"type":"text","text":"A blue sailboat passes the lighthouse at sunrise."}]}
```

Dify supplies the model ID. Use URLs for input assets and omit attachments, callbacks and credentials. The node returns text or temporary output URLs. Save files promptly. If a request times out, check the task in ShengSuanYun before submitting again to avoid duplicate charges.

## Usage and support

The plugin bundles [chat models](https://router.shengsuanyun.com/api/v1/models), media models, text embeddings and voice presets at release time. Dify may estimate cost from token usage and catalog rates or show zero when data is missing.

For help, contact [support@shengsuanyun.com](mailto:support@shengsuanyun.com) with the plugin version, model ID and request ID. Keep API keys private.
