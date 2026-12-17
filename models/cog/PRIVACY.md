# CogFoundry plugin privacy policy

When you save credentials, the plugin sends the API key, model ID and a short validation message to CogFoundry. During inference, it sends the key as a bearer credential over HTTPS to `router.cogfoundry.ai`. The request can include the selected model, generation parameters, conversation history, images or image URLs, tool definitions, tool results and a user identifier supplied by Dify.

CogFoundry processes requests for authentication, model routing, inference and usage accounting. Request content may be processed by the upstream provider for the chosen model. Responses and usage data are returned to Dify. Review the [CogFoundry privacy policy](https://cogfoundry.ai/en/legal/privacy/) and [provider logging guidance](https://docs.cogfoundry.ai/documentation/privacy/provider-logging) before sending personal or confidential data.

The plugin has no separate analytics service or persistent data store. It does not intentionally log API keys, prompts or responses. Dify manages saved credentials and workspace history according to your deployment settings. CogFoundry and upstream services apply their own data retention policies.

Contact [support@cogfoundry.ai](mailto:support@cogfoundry.ai) with privacy questions.
