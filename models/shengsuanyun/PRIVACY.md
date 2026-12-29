# 胜算云 AI 网关隐私说明

Dify 管理已保存的凭据和工作区历史。插件默认通过 HTTPS 将 API Key 和请求发送至 `router.shengsuanyun.com`。如果你修改 Base URL，请确认目标网关可信。保存供应商密钥时会发送验证模型 ID 和一条简短的测试消息。

根据所用功能，请求可能包含模型 ID、参数、对话记录、工具定义与结果、图片、待向量化的文本、语音内容、音色、素材链接和 Dify 提供的用户标识。胜算云及所选模型的服务商会处理执行请求所需的数据。Dify 保存异步任务的请求 ID 用于查询结果。多媒体节点返回文本或链接，语音合成会从结果链接下载音频，下载请求不携带网关密钥。

首次估算 token 数量时，Dify SDK 可能从 `openaipublic.blob.core.windows.net` 下载公开词表，下载请求不包含输入内容或 API Key。插件没有独立的数据存储或分析服务。请仅发送有权处理的内容，并阅读[胜算云隐私政策](https://lean.shengsuanyun.com/apidocs/account/privacy-policy)。如有疑问，请联系 [support@shengsuanyun.com](mailto:support@shengsuanyun.com)。

## Privacy notice

Dify manages saved credentials and workspace history. The plugin sends the API key and requests to `router.shengsuanyun.com` over HTTPS by default. A custom Base URL receives these requests instead. Saving provider credentials sends a model ID and a short validation message.

Depending on the feature, requests can include model settings, conversation history, tool definitions and results, images, text for embedding or speech, voice presets, asset URLs and a Dify user identifier. ShengSuanYun and the selected upstream provider process data needed to fulfill requests. Dify keeps the request ID to check asynchronous tasks. Media nodes return text or URLs. Speech synthesis downloads audio from the result URL without forwarding the gateway key.

On first use, the Dify SDK may fetch public tokenizer files from `openaipublic.blob.core.windows.net` without sending prompts or API keys. The plugin has no separate data store or analytics service. Review the [ShengSuanYun privacy policy](https://lean.shengsuanyun.com/apidocs/account/privacy-policy) or contact [support@shengsuanyun.com](mailto:support@shengsuanyun.com).
