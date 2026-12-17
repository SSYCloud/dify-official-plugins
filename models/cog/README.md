# CogFoundry

Connect Dify to [CogFoundry chat models](https://cogfoundry.ai/en/models/) with one API key. The plugin supports streaming, image inputs on vision models, and custom chat models.

## Setup

1. Create a [CogFoundry API key](https://console.cogfoundry.ai/api-keys) and check your [credits](https://console.cogfoundry.ai/credits).
2. Install the CogFoundry plugin in Dify. The plugin needs outbound HTTPS access to `router.cogfoundry.ai` on port 443.
3. Open **Integrations → Model Provider → CogFoundry** and enter the key. Saving it sends a small, billable chat request with the message `ping` and a maximum of five output tokens. If the key is restricted, enter a permitted model ID in the key check field. The default is `deepseek/deepseek-v4-flash`.
4. Select **CogFoundry** in a Chatflow or Workflow LLM node, choose a model and send a message. For example, ask the model to summarize a paragraph.

To use another Chat Completions model, choose **Add Model**, enter its full CogFoundry ID, key, context window and maximum output tokens. Enable vision or tool calling only if the model supports it. Saving a custom model checks that model directly.

## Usage and limits

The bundled model IDs, context windows, output limits and prices come from the [CogFoundry models API](https://router.cogfoundry.ai/api/v1/models) at release time. A listed model can still be unavailable to your key. The plugin requests usage in streams and reports the API's usage fields. Dify displays zero for missing numeric fields, including any costs the API omits. Check your CogFoundry account for actual billing.

For an authentication error, check the key and its model permissions. For a quota error, check the key's limits and account credits. If requests are rate limited, wait before sending another request.

## Support

Contact [support@cogfoundry.ai](mailto:support@cogfoundry.ai) with the model ID and request time. Keep your API key and private prompts out of support requests.

[Source repository](https://github.com/SSYCloud/dify-official-plugins) · [Privacy policy](PRIVACY.md)
