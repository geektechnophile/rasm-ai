"""The only code that talks to Ollama."""
import asyncio, json

import httpx

from common.errors import Fault

NO_MEMORY = ("out of memory", "failed to allocate", "cudamalloc failed", "unable to allocate", "requires more system memory")


class ModelFault(Fault):
    """kind: "memory" = does not fit on the GPU, "too_long" = prompt over the context limit, "other"."""
    def __init__(self, message):
        text = message.lower()
        self.kind = ("memory" if any(m in text for m in NO_MEMORY) else
                     "too_long" if "exceed" in text and "context" in text else "other")
        super().__init__("E_TOO_LARGE" if self.kind == "too_long" else "E_MODEL", message)


class Ollama:
    def __init__(self, url):
        # No read limit: loading a model or a long prompt can take a while. Every caller sets its own time limit.
        self.http = httpx.AsyncClient(base_url=url, trust_env=False, timeout=httpx.Timeout(None, connect=5))

    async def chat(self, body, on_text=None):
        """Streams one answer. Leaving early closes the connection, and Ollama then stops generating.

        truncate and shift are off, because otherwise Ollama silently drops the start of a long prompt.
        """
        text = []
        try:
            async with self.http.stream("POST", "/api/chat", json={"stream": True, "truncate": False, "shift": False, **body}) as r:
                if r.status_code == 404:
                    raise ModelFault(f"The model {body['model']} is not installed. Run scripts/setup_idempotent.sh.")
                if r.status_code != 200:
                    raise ModelFault(_error(await r.aread()))
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    part = json.loads(line)
                    if "error" in part:                           # comes with status 200 once the stream has begun
                        raise ModelFault(str(part["error"]))
                    if piece := part.get("message", {}).get("content"):
                        text.append(piece)
                        if on_text:
                            on_text(piece)
                    if part.get("done"):
                        return "".join(text), part
        except (httpx.HTTPError, ValueError) as e:
            raise ModelFault(f"Ollama is not answering ({type(e).__name__})") from e
        raise ModelFault("Ollama stopped in the middle of an answer")

    async def loaded(self):
        try:
            return (await self.http.get("/api/ps", timeout=5)).raise_for_status().json()["models"] or []
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise ModelFault(f"Ollama is not answering ({type(e).__name__})") from e

    async def unload_all(self, limit=30):
        """Frees the GPU, and waits until it is really free before the next model is loaded."""
        for model in await self.loaded():
            await self.chat({"model": model["name"], "messages": [], "keep_alive": 0})
        async with asyncio.timeout(limit):
            while await self.loaded():
                await asyncio.sleep(0.2)


def _error(raw):
    try:
        return str(json.loads(raw)["error"])
    except (ValueError, KeyError, TypeError):
        return "Ollama answered with an error"
