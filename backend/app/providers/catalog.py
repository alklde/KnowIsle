from __future__ import annotations

import importlib.util
from typing import Any

KINDS = ("llm", "embedding", "vectorstore", "reranker")


def _field(
    key: str,
    label: str,
    *,
    type: str = "string",
    required: bool = False,
    secret: bool = False,
    placeholder: str = "",
    default: Any = None,
    help: str = "",
    choices: list[str] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "key": key,
        "label": label,
        "type": type,
        "required": required,
        "secret": secret,
        "placeholder": placeholder,
        "help": help,
    }
    if default is not None:
        item["default"] = default
    if choices:
        item["choices"] = choices
    return item


def _llm_fields(
    *,
    base_url: str,
    model: str,
    model_placeholder: str = "",
    extra: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    fields = [
        _field(
            "base_url",
            "接口地址",
            required=True,
            placeholder=base_url,
            default=base_url,
            help="一般以 /v1 结尾（由服务商决定）",
        ),
        _field("api_key", "API Key", secret=True, placeholder="sk-..."),
        _field(
            "model",
            "模型 / 部署名",
            required=True,
            placeholder=model,
            default=model,
            help=model_placeholder,
        ),
    ]
    fields.extend(extra or [])
    fields.extend(
        [
            _field("temperature", "温度", type="number", default=0.2),
            _field("max_tokens", "最大输出 tokens", type="number", default=2048),
        ]
    )
    return fields


def _embedding_fields(
    *,
    base_url: str,
    model: str,
    dim: int,
    batch_size: int = 16,
    needs_key: bool = True,
) -> list[dict[str, Any]]:
    fields = [
        _field("base_url", "接口地址", placeholder=base_url, default=base_url),
    ]
    if needs_key:
        fields.append(_field("api_key", "API Key", secret=True, placeholder="..."))
    fields.extend(
        [
            _field("model", "模型", required=True, placeholder=model, default=model),
            _field("dim", "向量维度", type="number", required=True, default=dim),
            _field("batch_size", "批大小", type="number", default=batch_size),
        ]
    )
    return fields


def _vectorstore_fields(*, url: str, needs_key: bool = False) -> list[dict[str, Any]]:
    fields = [
        _field("url", "服务地址", required=True, placeholder=url, default=url),
    ]
    if needs_key:
        fields.append(_field("api_key", "API Key", secret=True, placeholder="可选"))
    return fields


def _catalog() -> dict[str, list[dict[str, Any]]]:
    chroma_available = importlib.util.find_spec("chromadb") is not None
    return {
        "llm": [
            {
                "id": "openai_compatible",
                "label": "OpenAI 兼容",
                "description": "OpenAI、vLLM、LM Studio、DeepSeek、Groq 等兼容 /chat/completions 的服务",
                "fields": _llm_fields(
                    base_url="https://api.openai.com/v1",
                    model="gpt-4o-mini",
                    model_placeholder="例如 gpt-4o-mini、qwen2.5:7b",
                ),
            },
            {
                "id": "ollama",
                "label": "Ollama",
                "description": "本地 Ollama，自动使用其 OpenAI 兼容的 /v1 接口",
                "fields": _llm_fields(
                    base_url="http://localhost:11434",
                    model="qwen2.5:7b",
                    model_placeholder="ollama list 中的模型名",
                ),
            },
            {
                "id": "anthropic",
                "label": "Anthropic Claude",
                "description": "Anthropic Messages API，支持流式与 tool use",
                "fields": _llm_fields(
                    base_url="https://api.anthropic.com",
                    model="claude-sonnet-4-5",
                ),
            },
            {
                "id": "gemini",
                "label": "Google Gemini",
                "description": "Google AI Studio / Gemini API",
                "fields": _llm_fields(
                    base_url="https://generativelanguage.googleapis.com/v1beta",
                    model="gemini-2.5-flash",
                ),
            },
            {
                "id": "azure_openai",
                "label": "Azure OpenAI",
                "description": "按部署名调用，需填写资源端点与 api-version",
                "fields": _llm_fields(
                    base_url="https://<resource>.openai.azure.com",
                    model="gpt-4o-mini",
                    model_placeholder="这里是部署名（deployment），不是模型名",
                    extra=[
                        _field(
                            "api_version",
                            "api-version",
                            default="2024-10-21",
                            placeholder="2024-10-21",
                        )
                    ],
                ),
            },
            {
                "id": "deepseek",
                "label": "DeepSeek",
                "description": "DeepSeek 官方 API（OpenAI 兼容）",
                "fields": _llm_fields(
                    base_url="https://api.deepseek.com/v1",
                    model="deepseek-chat",
                ),
            },
        ],
        "embedding": [
            {
                "id": "ollama",
                "label": "Ollama",
                "description": "本地嵌入模型，默认 nomic-embed-text",
                "fields": _embedding_fields(
                    base_url="http://localhost:11434",
                    model="nomic-embed-text",
                    dim=768,
                ),
            },
            {
                "id": "openai_compatible",
                "label": "OpenAI 兼容",
                "description": "OpenAI、vLLM、TEI 等兼容 /embeddings 的服务",
                "fields": _embedding_fields(
                    base_url="https://api.openai.com/v1",
                    model="text-embedding-3-small",
                    dim=1536,
                ),
            },
            {
                "id": "cohere",
                "label": "Cohere Embed",
                "description": "Cohere 多语言嵌入模型",
                "fields": _embedding_fields(
                    base_url="https://api.cohere.com/v2",
                    model="embed-multilingual-v3.0",
                    dim=1024,
                    batch_size=32,
                ),
            },
            {
                "id": "gemini",
                "label": "Google Gemini",
                "description": "Gemini 文本嵌入模型",
                "fields": _embedding_fields(
                    base_url="https://generativelanguage.googleapis.com/v1beta",
                    model="text-embedding-004",
                    dim=768,
                ),
            },
            {
                "id": "hashing",
                "label": "离线哈希（示例）",
                "description": "无需网络的确定性哈希向量，仅用于演示与测试",
                "fields": [
                    _field("dim", "向量维度", type="number", required=True, default=256)
                ],
            },
        ],
        "vectorstore": [
            {
                "id": "qdrant",
                "label": "Qdrant",
                "description": "生产推荐；每个工作区使用独立的 ws_<id> collection",
                "fields": _vectorstore_fields(url="http://localhost:6333", needs_key=True),
            },
            {
                "id": "chroma",
                "label": "Chroma",
                "description": "轻量向量库，可连接 Chroma HTTP 服务",
                "available": chroma_available,
                "unavailable_reason": "未安装 chromadb 依赖",
                "fields": _vectorstore_fields(
                    url="http://localhost:8000", needs_key=False
                ),
            },
            {
                "id": "memory",
                "label": "内存（开发）",
                "description": "进程内存储，重启即丢失，仅用于测试与演示",
                "fields": [],
            },
        ],
        "reranker": [
            {
                "id": "none",
                "label": "不重排",
                "description": "直接使用混合检索的 RRF 排序",
                "fields": [],
            },
            {
                "id": "bge",
                "label": "本地 CrossEncoder",
                "description": "sentence-transformers 本地重排模型（首次使用会下载）",
                "fields": [
                    _field(
                        "model",
                        "模型名",
                        default="BAAI/bge-reranker-base",
                        placeholder="BAAI/bge-reranker-base",
                    )
                ],
            },
            {
                "id": "cohere",
                "label": "Cohere Rerank",
                "description": "Cohere Rerank v2 API",
                "fields": [
                    _field("api_key", "API Key", secret=True),
                    _field(
                        "model",
                        "模型",
                        default="rerank-v3.5",
                        placeholder="rerank-v3.5",
                    ),
                    _field(
                        "base_url",
                        "接口地址",
                        default="https://api.cohere.com/v2",
                    ),
                ],
            },
        ],
    }


def provider_catalog() -> dict[str, Any]:
    """Return the provider matrix consumed by the settings UI."""
    catalog = _catalog()
    for items in catalog.values():
        for item in items:
            item.setdefault("available", True)
            item.setdefault("unavailable_reason", "")
    return {"kinds": list(KINDS), "providers": catalog}
