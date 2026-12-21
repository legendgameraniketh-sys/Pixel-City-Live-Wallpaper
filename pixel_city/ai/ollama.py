"""A small client for the Ollama service on this computer. Standard library only; never leaves the machine."""
from __future__ import annotations

import json
import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_URL = "http://127.0.0.1:11434"
# Good at short dialogue and light enough for a laptop, best first. Used when the user has not chosen.
PREFERRED = ("gemma3:4b", "qwen3:8b", "llama3.1:8b", "gemma3", "qwen", "llama", "mistral", "phi")


class OllamaError(RuntimeError):
    """Message is written for the user."""


class Ollama:
    def __init__(self, url: str = DEFAULT_URL):
        if urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("PIXEL CITY only talks to Ollama on this computer")
        self.url = url.rstrip("/")
        # Ignore proxy settings: this must never be sent over a network.
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def _call(self, path: str, body: dict | None = None, timeout: float = 4.0) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"})
        try:
            with self._open(request, timeout=timeout) as r:
                out = json.loads(r.read())
        except urllib.error.HTTPError as exc:
            try:
                reason = json.loads(exc.read()).get("error", "")
            except (ValueError, AttributeError, OSError):
                reason = ""
            if "aborted" in reason or "repeat limit" in reason:      # this answer ran in circles; the service is fine
                raise BadAnswer("the answer went round in circles") from exc
            raise OllamaError(f"Ollama refused: {reason or exc.reason}") from exc
        except (OSError, ValueError) as exc:
            raise OllamaError("Ollama does not answer") from exc
        if not isinstance(out, dict):
            raise OllamaError("Ollama sent something unreadable")
        return out

    @staticmethod
    def installed() -> bool:
        local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        return shutil.which("ollama") is not None or local.exists()

    def models(self) -> list[str]:
        """Installed models that can write text."""
        found = self._call("/api/tags").get("models") or []
        return [m["name"] for m in found if isinstance(m, dict) and m.get("name")
                and "completion" in (m.get("capabilities") or ["completion"]) and "embed" not in m["name"]]

    def ready_model(self, wanted: str = "") -> str:
        """The model to use, or an OllamaError that tells the user what to do."""
        try:
            models = self.models()
        except OllamaError:
            if not self.installed():
                raise OllamaError("Ollama is not installed (get it from ollama.com)") from None
            raise OllamaError("Ollama is not running (start it from the Start menu)") from None
        if not models:
            raise OllamaError("no model installed (run: ollama pull gemma3:4b)")
        if wanted:
            if wanted in models or wanted + ":latest" in models:
                return wanted
            raise OllamaError(f"{wanted} is not installed (press M to choose another)")
        return next((m for p in PREFERRED for m in models if m.startswith(p)), models[0])

    def release(self, model: str) -> None:
        """Give the graphics memory back at once instead of after five quiet minutes."""
        self._call("/api/generate", {"model": model, "keep_alive": 0}, 10)

    def ask(self, model: str, system: str, user: str, schema: dict, *, temperature=0.9, max_tokens=500,
            timeout=120.0) -> dict:
        """One question, one JSON object that follows the schema."""
        user += "\nAnswer with one compact JSON object with the keys: " + ", ".join(schema["properties"]) + "."
        reply = self._call("/api/chat", {
            "model": model, "stream": False, "format": schema, "keep_alive": "5m", "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": 4096,
                        "min_p": 0.08, "top_p": 1.0, "repeat_penalty": 1.0}}, timeout)
        try:
            out = json.loads(reply["message"]["content"])
        except (KeyError, TypeError, ValueError):
            raise BadAnswer("the answer is not complete JSON") from None
        if not isinstance(out, dict):
            raise BadAnswer("the answer is not an object")
        return out


class BadAnswer(ValueError):
    """The service works but this answer is unusable; asking again may help."""
