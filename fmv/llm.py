"""LLM layer: Anthropic Claude, OpenAI, or any OpenAI-compatible server (Ollama, vLLM, LM Studio, Groq...).
Plain HTTP so there are no SDK version issues. Supports a tool-use loop for the agent."""
import json
import os

import requests


class LLMUnavailable(RuntimeError):
    pass


class LLM:
    def __init__(self, cfg: dict):
        c = cfg["llm"]
        self.provider = c.get("provider", "anthropic")
        self.model = c.get("model")
        self.base_url = c.get("base_url") or ""
        self.timeout = int(c.get("timeout") or (600 if self.provider == "ollama" else 180))   # a local model can be slow

    # ------------------------------------------------------------------ helpers
    def available(self) -> bool:
        if self.provider == "anthropic":
            return bool(os.environ.get("ANTHROPIC_API_KEY"))
        if self.provider == "openai":
            return bool(os.environ.get("OPENAI_API_KEY"))
        return True  # ollama / custom servers: assume reachable

    def complete(self, system: str, prompt: str, max_tokens: int = 2000) -> str:
        return self.run_tools(system, prompt, tools=[], executor=None, max_tokens=max_tokens)

    # ------------------------------------------------------------------ tool loop
    def run_tools(self, system, user, tools, executor, max_steps=8, max_tokens=3000, history=None, on_tool=None):
        if not self.available():
            raise LLMUnavailable(f"No credentials for LLM provider '{self.provider}'. Set the API key in .env.")
        if self.provider == "anthropic":
            return self._anthropic_loop(system, user, tools, executor, max_steps, max_tokens, history, on_tool)
        return self._openai_loop(system, user, tools, executor, max_steps, max_tokens, history, on_tool)

    def _anthropic_loop(self, system, user, tools, executor, max_steps, max_tokens, history, on_tool):
        url = (self.base_url or "https://api.anthropic.com") + "/v1/messages"
        headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
        msgs = list(history or []) + [{"role": "user", "content": user}]
        atools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        for _ in range(max_steps):
            body = {"model": self.model, "max_tokens": max_tokens, "system": system, "messages": msgs}
            if atools:
                body["tools"] = atools
            r = requests.post(url, headers=headers, json=body, timeout=self.timeout)
            if r.status_code >= 400:
                raise RuntimeError(f"Anthropic API {r.status_code}: {r.text[:500]}")
            data = r.json()
            msgs.append({"role": "assistant", "content": data["content"]})
            calls = [b for b in data["content"] if b["type"] == "tool_use"]
            if not calls or data.get("stop_reason") != "tool_use":
                return "".join(b.get("text", "") for b in data["content"] if b["type"] == "text")
            results = []
            for c in calls:
                if on_tool:
                    on_tool(c["name"], c["input"])
                out = executor(c["name"], c["input"])
                results.append({"type": "tool_result", "tool_use_id": c["id"], "content": out[:60000]})
            msgs.append({"role": "user", "content": results})
        return "(stopped: tool-step limit reached)"

    def _openai_loop(self, system, user, tools, executor, max_steps, max_tokens, history, on_tool):
        base = self.base_url or ("http://localhost:11434/v1" if self.provider == "ollama" else "https://api.openai.com/v1")
        key = os.environ.get("OPENAI_API_KEY", "ollama")
        headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
        msgs = [{"role": "system", "content": system}] + list(history or []) + [{"role": "user", "content": user}]
        otools = [{"type": "function", "function": t} for t in tools]
        for _ in range(max_steps):
            body = {"model": self.model, "messages": msgs, "max_tokens": max_tokens}
            if otools:
                body["tools"] = otools
            try:
                r = requests.post(base + "/chat/completions", headers=headers, json=body, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as e:
                hint = " Is Ollama running? Start the Ollama app, or run: ollama serve" if self.provider == "ollama" else ""
                raise LLMUnavailable(f"Cannot reach the model server at {base} ({type(e).__name__}).{hint}") from None
            if r.status_code == 404 and self.provider == "ollama":
                raise LLMUnavailable(f"Ollama does not have the model '{self.model}'. Download it with: ollama pull {self.model}")
            if r.status_code >= 400:
                raise RuntimeError(f"LLM API {r.status_code}: {r.text[:500]}")
            m = r.json()["choices"][0]["message"]
            msgs.append(m)
            calls = m.get("tool_calls") or []
            if not calls:
                return m.get("content") or ""
            for c in calls:
                args = json.loads(c["function"].get("arguments") or "{}")
                if on_tool:
                    on_tool(c["function"]["name"], args)
                out = executor(c["function"]["name"], args)
                msgs.append({"role": "tool", "tool_call_id": c["id"], "content": out[:60000]})
        return "(stopped: tool-step limit reached)"


def extract_json(text: str):
    """Pull the first JSON array/object out of an LLM reply."""
    for open_c, close_c in (("[", "]"), ("{", "}")):
        s, e = text.find(open_c), text.rfind(close_c)
        if s != -1 and e > s:
            try:
                return json.loads(text[s:e + 1])
            except json.JSONDecodeError:
                continue
    return None
