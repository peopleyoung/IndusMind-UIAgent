import json
import re
import urllib.error
import urllib.request


class OpenAIError(Exception):
    pass


def strip_think(text):
    s = (text or "")
    if s.lstrip().startswith("<think>") and "</think>" not in s:
        return ""
    return re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL).strip()


def parse_json_text(text):
    s = strip_think(text)
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, flags=re.DOTALL)
    if fence:
        s = fence.group(1)
    else:
        start, end = s.find("{"), s.rfind("}")
        if start != -1 and end > start:
            s = s[start:end + 1]
    try:
        return json.loads(s)
    except ValueError:
        raise OpenAIError("模型未返回有效 JSON，请重试或换更明确的描述。原始片段: %s" % s[:200])


def _default_transport(url, headers, payload, timeout):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise OpenAIError("HTTP %s from %s: %s" % (e.code, url, detail[:500]))
    except urllib.error.URLError as e:
        raise OpenAIError("Connection failed to %s: %s" % (url, e.reason))
    return json.loads(raw)


def _default_stream_transport(url, headers, payload, timeout):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise OpenAIError("HTTP %s from %s: %s" % (e.code, url, detail[:500]))
    except urllib.error.URLError as e:
        raise OpenAIError("Connection failed to %s: %s" % (url, e.reason))

    def gen():
        try:
            while True:
                line = resp.readline()
                if not line:
                    break
                yield line
        finally:
            try:
                resp.close()
            except Exception:
                pass
    return gen()


class OpenAIClient(object):
    """Minimal OpenAI-compatible chat client using only stdlib."""

    def __init__(self, base_url, api_key="", model="gpt-4o-mini", timeout=60, transport=None, stream_transport=None):
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model
        self.timeout = timeout
        self.transport = transport or _default_transport
        self.stream_transport = stream_transport or _default_stream_transport

    @classmethod
    def from_config(cls, cfg, **kwargs):
        oai = cfg.get("openai", {})
        return cls(
            base_url=oai.get("base_url", ""),
            api_key=oai.get("api_key", ""),
            model=oai.get("model", "gpt-4o-mini"),
            **kwargs
        )

    def _headers(self):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        return headers

    def chat(self, messages, model=None, temperature=0.2, response_format=None, extra=None):
        url = self.base_url + "/chat/completions"
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if extra:
            payload.update(extra)
        resp = self.transport(url, self._headers(), payload, self.timeout)
        try:
            return resp["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise OpenAIError("Unexpected response payload: %s" % str(resp)[:300])

    def chat_stream(self, messages, on_delta=None, on_reasoning=None, model=None, temperature=0.2, extra=None):
        url = self.base_url + "/chat/completions"
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if extra:
            payload.update(extra)
        payload["stream"] = True
        parts = []
        for raw_line in self.stream_transport(url, self._headers(), payload, self.timeout):
            if isinstance(raw_line, bytes):
                line = raw_line.decode("utf-8", errors="replace")
            else:
                line = str(raw_line)
            line = line.strip()
            if not line or line.startswith(":") or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data:
                continue
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            rc = delta.get("reasoning_content")
            if rc and on_reasoning is not None:
                on_reasoning(rc)
            content = delta.get("content")
            if isinstance(content, list):
                content = "".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )
            if content:
                parts.append(content)
                if on_delta is not None:
                    on_delta(content)
        return "".join(parts)

    def chat_text(self, messages, **kwargs):
        msg = self.chat(messages, **kwargs)
        return msg.get("content") or ""

    def chat_json(self, messages, **kwargs):
        return parse_json_text(self.chat_text(messages, **kwargs))
