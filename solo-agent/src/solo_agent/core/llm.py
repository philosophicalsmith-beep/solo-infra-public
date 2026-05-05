"""Minimal OpenAI-compatible LLM wrapper for future tool-calling orchestration."""

from openai import OpenAI


class LlmClient:
    """Thin wrapper around an OpenAI-compatible chat completion client."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        max_tokens: int | None = None,
        temperature: float = 0.3,
    ) -> None:
        self.client = OpenAI(api_key=api_key, base_url=base_url)
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature

    def complete(self, messages: list[dict], tools: list[dict] | None = None):
        """Call the chat completion API."""
        params = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if self.max_tokens is not None:
            params["max_tokens"] = self.max_tokens
        if tools:
            params["tools"] = tools
            params["tool_choice"] = "auto"
        return self.client.chat.completions.create(**params)
