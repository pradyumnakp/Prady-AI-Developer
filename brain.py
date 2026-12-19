"""
brain.py - the "AI brain". It talks to the local Ollama server over HTTP.

Only the standard library is used (urllib), so there is nothing extra to install.
"""
import json
import logging
import re
import socket
import urllib.error
import urllib.request

import config

log = logging.getLogger("prady.brain")


class BrainError(Exception):
    """Raised when the model cannot be reached or answers badly."""


# ---------- helpers that work without any network ----------
def extract_json(text: str) -> dict:
    """Pull one JSON object out of a model reply.

    Small models sometimes wrap JSON in ```code fences```, add <think> blocks,
    or talk before/after the JSON. We clean all of that up.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty reply")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object found")
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("JSON reply is not an object")
    return data


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n...[trimmed]...\n" + text[-half:]


def trim_messages(messages: list, max_chars: int = None) -> list:
    """Keep the conversation small enough for a 4B model on a laptop.

    Always keeps: system messages and the first user message (the task).
    Then keeps as many of the NEWEST messages as fit in the budget.
    """
    max_chars = max_chars or config.MAX_CONTEXT_CHARS
    msgs = [{"role": m["role"], "content": _shorten(str(m["content"]), 6000)} for m in messages]
    head, rest, seen_user = [], [], False
    for m in msgs:
        if m["role"] == "system" or (m["role"] == "user" and not seen_user):
            head.append(m)
            seen_user = seen_user or m["role"] == "user"
        else:
            rest.append(m)
    budget = max_chars - sum(len(m["content"]) for m in head)
    kept = []
    for m in reversed(rest):
        if budget - len(m["content"]) < 0 and kept:
            break
        budget -= len(m["content"])
        kept.append(m)
    return head + list(reversed(kept))


class Brain:
    """Sends messages to Ollama and returns the model's answer."""

    def __init__(self, model: str = None, timeout: int = None):
        self.model = model or config.MODEL_NAME
        self.timeout = timeout or config.REQUEST_TIMEOUT

    # ----- status checks -----
    def list_models(self, timeout: int = 5) -> list:
        """Return the model tags installed in Ollama."""
        try:
            with urllib.request.urlopen(config.OLLAMA_TAGS_URL, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError, ValueError) as exc:
            raise BrainError(f"Cannot reach Ollama at {config.OLLAMA_BASE_URL}. "
                             f"Is it running? ({exc})") from exc
        return [m.get("name", "") for m in data.get("models", [])]

    def check(self) -> tuple:
        """Return (ok, message). ok is True only if Ollama runs AND the model is installed."""
        try:
            models = self.list_models(timeout=3)
        except BrainError as exc:
            return False, str(exc)
        if self.model in models or f"{self.model}:latest" in models:
            return True, f"Ollama is running and model '{self.model}' is installed."
        hint = [m for m in models if "qwen" in m.lower()]
        extra = f" Installed Qwen tags: {', '.join(hint)}." if hint else ""
        return False, (f"Ollama is running but model '{self.model}' is not installed.{extra} "
                       f"Run: ollama pull {self.model}  (or set $env:PRADY_MODEL to an installed tag).")

    # ----- talking to the model -----
    def chat(self, messages: list, json_mode: bool = False) -> str:
        payload = {
            "model": self.model,
            "messages": trim_messages(messages),
            "stream": False,
            "think": False,  # skip long hidden reasoning: faster on a laptop
            "options": {"temperature": config.MODEL_TEMPERATURE,
                        "num_ctx": config.MODEL_CONTEXT_TOKENS},
        }
        if json_mode:
            payload["format"] = "json"
        req = urllib.request.Request(config.OLLAMA_CHAT_URL,
                                     data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            if exc.code == 404:
                raise BrainError(f"Model '{self.model}' not found. Run: ollama pull {self.model}") from exc
            raise BrainError(f"Ollama returned HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, ConnectionError) as exc:
            raise BrainError(f"Cannot reach Ollama at {config.OLLAMA_BASE_URL}. "
                             f"Start it and try again. ({exc})") from exc
        except (socket.timeout, TimeoutError) as exc:
            raise BrainError("The model took too long to answer (timeout).") from exc
        except ValueError as exc:
            raise BrainError("Ollama sent a reply that is not valid JSON.") from exc
        content = (data.get("message") or {}).get("content", "")
        if not content.strip():
            raise BrainError("The model returned an empty answer.")
        return content

    def chat_json(self, messages: list, retries: int = None) -> dict:
        """Like chat(), but returns a parsed dict. Re-asks if the JSON is broken."""
        retries = config.JSON_RETRIES if retries is None else retries
        convo = list(messages)
        last_error = "unknown"
        for attempt in range(retries + 1):
            raw = self.chat(convo, json_mode=True)
            try:
                return extract_json(raw)
            except ValueError as exc:
                last_error = str(exc)
                log.warning("Bad JSON from model (attempt %d): %s", attempt + 1, last_error)
                convo = convo + [
                    {"role": "assistant", "content": raw[:1500]},
                    {"role": "user", "content": "That was not valid JSON. Reply with ONLY one valid "
                                                "JSON object, no extra text."},
                ]
        raise BrainError(f"The model kept returning invalid JSON ({last_error}).")
