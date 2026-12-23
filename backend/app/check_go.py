"""Run one synthetic request through the chat handler in a private process."""

import asyncio
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .api import chat


def main():
    path = Path(".secrets/opencode-go.env")
    if path.stat().st_mode & 0o077:
        raise SystemExit("Set the key file permissions to 600")
    values = {}
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip().startswith("OPENCODE_GO_"):
            values[key.strip()] = value.strip().strip('"').strip("'")
    url = "https://opencode.ai/inference/go/openai/v1"
    model = "deepseek-v4.1-flash"
    if (
        values.get("OPENCODE_GO_BASE_URL") not in (url, f"[{url}]({url})")
        or values.get("OPENCODE_GO_MODEL") != model
        or values.get("OPENCODE_GO_ALLOW_PAID_FALLBACK") != "false"
        or values.get("OPENCODE_GO_SYNTHETIC_ONLY") != "true"
        or values.get("OPENCODE_GO_MAX_CONCURRENCY") != "1"
    ):
        raise SystemExit("Unexpected Go settings")
    key = values.get("OPENCODE_GO_API_KEY")
    if not key or not key.isascii() or not key.isprintable():
        raise SystemExit("Missing or invalid key")
    # Explicit CLI invocation only. The public server never loads this key.
    provider = replace(
        chat.OPENROUTER,
        name="OpenCode Go",
        headers=lambda token: {"Authorization": f"Bearer {token}", "x-opencode-session": str(uuid4())},
        url=lambda: url + "/chat/completions",
        models=lambda: [model],
        payload=lambda model, messages: {"model": model, "messages": messages, "max_tokens": 1500},
    )
    try:
        result = asyncio.run(
            chat.request_ai_reply(
                key,
                model,
                chat.build_messages(chat.ChatMessageIn(content="Как устроен приход? Ответь одним предложением.")),
                provider=provider,
            )
        )
    except chat.HTTPException as exc:
        raise SystemExit(f"Go check failed ({exc.status_code})") from None
    if not result.strip():
        raise SystemExit("Missing model reply")
    print(f"Go synthetic chat OK ({len(result)} characters)")


if __name__ == "__main__":
    main()
