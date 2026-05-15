"""LLM factory. Returns an OpenAI-compatible chat model.

Supports two providers — pick one in `.env`:
  - OPENAI_API_KEY     → talk to OpenAI directly (default model `gpt-4o-mini`)
  - OPENROUTER_API_KEY → talk to OpenRouter      (default model `openai/gpt-4o-mini`)

OpenAI takes precedence if both are set. `LLM_MODEL` / `LLM_BASE_URL` override the
provider defaults when present.
"""

import os

from langchain_openai import ChatOpenAI


def get_llm(temperature: float = 0.2) -> ChatOpenAI:
    openai_key = os.environ.get("OPENAI_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")

    if openai_key:
        api_key = openai_key
        default_model = "gpt-4o-mini"
        default_base_url = None  # ChatOpenAI defaults to the OpenAI endpoint
    elif openrouter_key:
        api_key = openrouter_key
        default_model = "openai/gpt-4o-mini"
        default_base_url = "https://openrouter.ai/api/v1"
    else:
        raise RuntimeError(
            "No LLM key found — set OPENAI_API_KEY (or OPENROUTER_API_KEY) in .env "
            "(copy .env.example to .env first)."
        )

    return ChatOpenAI(
        model=os.environ.get("LLM_MODEL", default_model),
        base_url=os.environ.get("LLM_BASE_URL", default_base_url),
        api_key=api_key,
        temperature=temperature,
    )
