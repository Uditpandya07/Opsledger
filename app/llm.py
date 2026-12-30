"""Sends questions to Gemini. The key stays on the server and never reaches the browser."""
import os
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import httpx

MODELS = [m for m in os.getenv("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",") if m]
TIMEOUT = 15   # seconds before giving up on a model
PATIENCE = 1.5  # seconds before also asking the next model; the first good answer wins
pool = ThreadPoolExecutor(16)


def enabled() -> bool:
    return bool(os.getenv("GEMINI_API_KEY"))


def _ask(model: str, body: dict) -> dict:
    r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                   headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()
    return {"parts": data["candidates"][0]["content"].get("parts", []), "model": model,
            "tokens": data.get("usageMetadata", {}).get("totalTokenCount", 0)}


def generate(system: str, contents: list, tools: list | None = None) -> dict:
    """Returns {"parts": [...], "model": str, "tokens": int}.

    Asks the first model. If it fails, or is slow, the next model is asked as well and the first good answer is used.
    """
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
            "generationConfig": {"temperature": 0}}
    if tools:
        body["tools"] = [{"functionDeclarations": tools}]
    running, error = set(), "no model configured"
    for n, model in enumerate(MODELS, 1):
        running.add(pool.submit(_ask, model, body))
        until = time.monotonic() + (TIMEOUT if n == len(MODELS) else PATIENCE)
        while running:
            done, running = wait(running, timeout=max(0, until - time.monotonic()), return_when=FIRST_COMPLETED)
            if not done:
                break  # too slow: ask the next model too
            for job in done:
                if job.exception() is None:
                    return job.result()
                error = type(job.exception()).__name__
    raise RuntimeError(error)
