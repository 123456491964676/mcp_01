"""把 provider / model / api_key 解析成 browser-use 1.x 的 LLM 客户端。

browser-use 1.x 只保留 ChatOpenAI / ChatAnthropic / ChatGoogle / ChatBrowserUse，
其余厂商走 OpenAI 兼容端点（ChatOpenAI + base_url），这也是官方迁移建议。
"""

from __future__ import annotations

import os
from typing import Any

PROVIDERS: dict[str, dict[str, Any]] = {
    "openai": {"kind": "openai", "env": "OPENAI_API_KEY", "model": "gpt-4.1-mini"},
    "anthropic": {"kind": "anthropic", "env": "ANTHROPIC_API_KEY", "model": "claude-sonnet-4-0"},
    "google": {"kind": "google", "env": "GOOGLE_API_KEY", "model": "gemini-2.5-flash"},
    "browser-use": {"kind": "browser-use", "env": "BROWSER_USE_API_KEY", "model": "bu-4.0"},
    "openrouter": {
        "kind": "openai",
        "env": "OPENROUTER_API_KEY",
        "model": "anthropic/claude-sonnet-4",
        "base_url": "https://openrouter.ai/api/v1",
    },
    "deepseek": {
        "kind": "openai",
        "env": "DEEPSEEK_API_KEY",
        "model": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1",
    },
    "groq": {
        "kind": "openai",
        "env": "GROQ_API_KEY",
        "model": "meta-llama/llama-4-maverick-17b-128e-instruct",
        "base_url": "https://api.groq.com/openai/v1",
    },
    "ollama": {"kind": "openai", "env": None, "model": "qwen3:8b", "base_url": "http://localhost:11434/v1"},
}


def build_llm(
    provider: str = "openai",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> Any:
    """构造 LLM 客户端；provider 未知或缺少 Key 时抛出可读异常。"""
    key = (provider or "openai").strip().lower().replace("_", "-")
    spec = PROVIDERS.get(key)
    if spec is None:
        raise ValueError(f"不支持的 llm_provider: {provider}；可选值: {', '.join(PROVIDERS)}")

    resolved_key = api_key or (os.getenv(spec["env"]) if spec["env"] else None)
    if spec["env"] and not resolved_key:
        raise ValueError(f"provider={key} 需要 API Key：请传 api_key 或设置环境变量 {spec['env']}")

    kwargs: dict[str, Any] = {}
    if resolved_key:
        kwargs["api_key"] = resolved_key
    elif spec["kind"] == "openai":
        # 本地 Ollama 之类不需要真实 Key，但 ChatOpenAI 要求非空
        kwargs["api_key"] = "local"
    endpoint = base_url or spec.get("base_url")
    if endpoint:
        kwargs["base_url"] = endpoint

    from browser_use import ChatAnthropic, ChatBrowserUse, ChatGoogle, ChatOpenAI

    model_name = model or spec["model"]
    if spec["kind"] == "anthropic":
        return ChatAnthropic(model_name, **kwargs)
    if spec["kind"] == "google":
        return ChatGoogle(model_name, **kwargs)
    if spec["kind"] == "browser-use":
        return ChatBrowserUse(model=model_name, **kwargs)
    return ChatOpenAI(model_name, **kwargs)