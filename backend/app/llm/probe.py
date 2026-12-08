"""Operator diagnostic: which request settings does the configured provider model accept? (DV-19)

Run inside the backend container:  docker compose exec backend python -m app.llm.probe [MODEL ...]
With model names, checks only the configuration the agent sends (effort none, temperature 0, tools).

Sends one tiny request per combination of reasoning effort and temperature, with and without the real tool
schemas, and prints the provider's verdict. Uses the same config and key as the agent (never printed).
Cost: about a dozen requests of a few hundred tokens each. Prompts are fixed text, no student data.
"""

from __future__ import annotations

from ..contracts.tools import openai_tool_schemas
from . import LlmConfig

MSG = [{"role": "user", "content": "Reply with the single word OK."}]


def check_models(client, models: list[str]) -> int:
    """For each model: does it accept what the agent sends (effort none, temperature 0, the real tools)?"""
    tools = openai_tool_schemas()
    for model in models:
        kw = {"model": model, "messages": MSG, "max_completion_tokens": 512, "temperature": 0,
              "extra_body": {"reasoning_effort": "none"}, "tools": tools}
        try:
            r = client.chat.completions.create(**kw).model_dump()
            u = r.get("usage") or {}
            print(f"OK    {model:<22} served={r.get('model')}  tokens in/out={u.get('prompt_tokens')}/{u.get('completion_tokens')}")
        except Exception as exc:                  # operator console only; the provider message has no secrets
            print(f"FAIL  {model:<22} {type(exc).__name__}: {str(exc)[:240]}")
    return 0


def main() -> int:
    import sys
    cfg = LlmConfig.from_env()
    if not cfg.api_key:
        print("LLM_API_KEY is not set in the container")
        return 1
    from openai import OpenAI
    client = OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, timeout=60, max_retries=0)
    if len(sys.argv) > 1:                         # python -m app.llm.probe MODEL [MODEL ...]
        return check_models(client, sys.argv[1:])
    print(f"provider={cfg.provider} model={cfg.model}")
    tools = openai_tool_schemas()
    for effort in ("none", "low", "medium", "high", "default"):
        for temp in (0, None):
            if effort != "none" and temp == 0:
                continue                      # temperature is only accepted with effort none
            for with_tools in (False, True):
                kw = {"model": cfg.model, "messages": MSG, "max_completion_tokens": 512}
                if effort != "default":
                    kw["extra_body"] = {"reasoning_effort": effort}
                if temp is not None:
                    kw["temperature"] = temp
                if with_tools:
                    kw["tools"] = tools
                label = f"effort={effort:<7} temperature={'-' if temp is None else temp} tools={'yes' if with_tools else 'no '}"
                try:
                    r = client.chat.completions.create(**kw).model_dump()
                    u = r.get("usage") or {}
                    print(f"OK    {label}  served={r.get('model')}  tokens in/out={u.get('prompt_tokens')}/{u.get('completion_tokens')}")
                except Exception as exc:              # operator console only; the provider message has no secrets
                    print(f"FAIL  {label}  {type(exc).__name__}: {str(exc)[:300]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
