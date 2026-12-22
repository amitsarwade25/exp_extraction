"""Model access for every ontology_llm stage. Model spec: "ollama:<tag>" or "gemini:<name>"."""
import json
import os
import time
import urllib.error
import urllib.request

HOST = os.environ.get("OLLAMA_URL", "http://localhost:11434")


class ModelError(Exception):
    def __init__(self, message, reply=""):
        super().__init__(message)
        self.reply = reply


def _ollama(path, body=None, timeout=1800):
    req = urllib.request.Request(HOST + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise ModelError(f"Ollama HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    except OSError as e:
        raise ModelError(f"Cannot reach Ollama at {HOST}: {e}")


class Model:
    def __init__(self, spec, num_ctx=16384, max_output=4096, think="off"):
        self.provider, _, self.name = spec.partition(":")
        if self.provider not in ("ollama", "gemini") or not self.name:
            raise SystemExit("--model must look like ollama:<tag> or gemini:<name>")
        self.num_ctx, self.max_output, self.think = num_ctx, max_output, think
        self.client = None

    def settings(self):
        """Everything besides the prompt and schema that can change an answer."""
        s = {"provider": self.provider, "model": self.name, "temperature": 0, "max_output": self.max_output}
        if self.provider == "ollama":
            s.update(num_ctx=self.num_ctx, think=self.think, seed=0)
        return s

    def version(self):
        """Model digest and server version, to record what produced a run."""
        if self.provider != "ollama":
            return {}
        tags = _ollama("/api/tags")["models"]
        wanted = self.name if ":" in self.name else self.name + ":latest"
        digest = next((m.get("digest") for m in tags if m.get("name") == wanted), None)
        if digest is None:
            raise ModelError(f"Model not installed. Run: ollama pull {self.name}")
        return {"digest": digest, "ollama": _ollama("/api/version").get("version")}

    def generate(self, prompt, schema):
        """Return (validated JSON text, stats). schema is a pydantic model."""
        start = time.time()
        text, stats = getattr(self, "_" + self.provider)(prompt, schema)
        try:
            schema.model_validate_json(text)
        except ValueError as e:
            raise ModelError(f"reply does not match the schema: {str(e)[:200]}", text)
        stats["seconds"] = round(time.time() - start, 1)
        return text, stats

    def _ollama(self, prompt, schema):
        body = {"model": self.name, "stream": False, "format": schema.model_json_schema(),
                "messages": [{"role": "user", "content": prompt}],
                "options": {"temperature": 0, "seed": 0, "num_ctx": self.num_ctx,
                            "num_predict": self.max_output}}
        if self.think != "default":
            body["think"] = {"on": True, "off": False}.get(self.think, self.think)
        r = _ollama("/api/chat", body)
        text = r.get("message", {}).get("content", "")
        used_in, used_out = r.get("prompt_eval_count", 0), r.get("eval_count", 0)
        if r.get("done_reason") == "length" or used_in + used_out >= self.num_ctx:
            raise ModelError("cut off: raise --num-ctx or --max-output", text)
        return text, {"input_tokens": used_in, "output_tokens": used_out}

    def _gemini(self, prompt, schema):
        try:
            if self.client is None:
                from google import genai
                self.client = genai.Client()
            r = self.client.models.generate_content(
                model=self.name, contents=prompt,
                config={"temperature": 0, "max_output_tokens": self.max_output,
                        "response_mime_type": "application/json", "response_schema": schema})
        except Exception as e:
            raise ModelError(f"Gemini: {e}")
        usage = getattr(r, "usage_metadata", None)
        return r.text or "", {"input_tokens": getattr(usage, "prompt_token_count", None),
                              "output_tokens": getattr(usage, "candidates_token_count", None)}