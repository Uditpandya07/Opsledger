"""A small Gemini REST client. The key stays on the server."""
import os

import httpx

MODELS = [m for m in os.getenv("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",") if m]
TIMEOUT = 15


def enabled() -> bool:
    return bool(os.getenv("GEMINI_API_KEY"))


def generate(system: str, contents: list, tools: list | None = None) -> dict:
    """Returns {"parts": [...], "model": str, "tokens": int}. Tries each model once."""
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
            "generationConfig": {"temperature": 0}}
    if tools:
        body["tools"] = [{"functionDeclarations": tools}]
    last = "no model configured"
    for model in MODELS:
        try:
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                           headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            return {"parts": data["candidates"][0]["content"].get("parts", []), "model": model,
                    "tokens": data.get("usageMetadata", {}).get("totalTokenCount", 0)}
        except (httpx.HTTPError, KeyError, IndexError) as err:
            last = f"{model}: {type(err).__name__}"
    raise RuntimeError(last)
