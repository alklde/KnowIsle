from __future__ import annotations

from typing import Any

from app.providers.llm.openai_compatible import OpenAICompatibleLLM


class AzureOpenAILLM(OpenAICompatibleLLM):
    """Azure OpenAI Service.

    Azure uses a per-resource endpoint and a deployment name instead of the
    model name on the URL path, plus an ``api-version`` query parameter.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        api_version: str = "2024-10-21",
        **kwargs: Any,
    ) -> None:
        if not base_url:
            raise ValueError("Azure OpenAI 需要填写资源端点 base_url")
        super().__init__(base_url=base_url, model=model, api_key=api_key, **kwargs)
        self.api_version = (api_version or "2024-10-21").strip()
        self.deployment = model

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["api-key"] = self.api_key
        return headers

    def _chat_url(self) -> str:
        return (
            f"{self.base_url}/openai/deployments/{self.deployment}"
            f"/chat/completions?api-version={self.api_version}"
        )

    async def list_models(self) -> list[str]:
        # Azure deployments are not listable without a management token.
        return []
