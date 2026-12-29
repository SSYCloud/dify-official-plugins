# 维护胜算云 Dify 插件

首次使用时安装 Python 3.12 和 Dify 插件 CLI，然后在仓库根目录创建虚拟环境。

```sh
python3.12 -m venv models/shengsuanyun/.venv
models/shengsuanyun/.venv/bin/python -m pip install -r models/shengsuanyun/requirements.txt
```

## 更新并打包

发布新版本前，手动更新插件目录下 `manifest.yaml` 的顶层 `version` 和 `pyproject.toml` 的项目版本。每次在仓库根目录执行以下命令。

```sh
models/shengsuanyun/.venv/bin/python models/shengsuanyun/scripts/sync_models.py --package
```

脚本依次同步模型、检查版本、运行单元测试并调用 Dify CLI。成功后在仓库根目录生成 `shengsuanyun-<版本>.difypkg`，替换已有的同版本包。失败时保留原包。发布到市场需手动完成。

同步只读取公开目录，无需密钥。省略 `--package` 可单独更新模型配置、各类型的 `_position.yaml` 和 `media_inputs.json`。如果有旧文件需要移除，脚本会先列出清单并停止写入。核对清单后，在上述命令末尾追加 `--prune` 重新运行。

- 对话和多媒体分别选取支持 `/v1/chat/completions`、`/v1/tasks/generations` 的模型。相同 ID 优先走对话。没有厂商前缀或带 `:thinking` 的 ID 只在文件路径中调整，发送时保留原值。
- 文本向量按 `/v1/embeddings` 筛选。网关的对话单价已经是每百万 token 的价格。控制台向量目录的金额为对应币种的万分之一。两者都由 Dify 按 `unit: 0.000001` 计算。
- 语音合成从多媒体目录中的 Runway 输入定义读取音色和字数限制。其他语音任务按各自的多媒体参数使用。
- 单元测试模拟推理请求。使用真实密钥保存配置或调用模型会产生费用。

自部署环境首次估算 token 数量时，Dify SDK 的 `tiktoken` 会从 `openaipublic.blob.core.windows.net` 获取 GPT-2 词表。限制外网的环境可提前在可联网的相同依赖环境中设置 `TIKTOKEN_CACHE_DIR`，运行 `python -c 'import tiktoken; tiktoken.get_encoding("gpt2")'`，再将缓存目录挂载到插件进程并设置同名环境变量。

新插件标识是 `ssycloud/shengsuanyun`，与旧供应商的工作流引用相互独立。
