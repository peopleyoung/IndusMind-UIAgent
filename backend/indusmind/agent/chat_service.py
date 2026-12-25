"""Application service wiring LLM streaming layout generation to the A2UI hub."""

from ..core.config import load_config
from .layout_agent import describe_intent, generate_layout_intent_stream
from .llm_client import OpenAIClient


def create_chat_handler(config_path=None):
    def chat_handler(text, hub, emit_delta=None):
        oai = load_config(config_path).get("openai", {})
        if not oai.get("api_key") and "api.openai.com" in oai.get("base_url", ""):
            return ("尚未配置 OpenAI API Key。请在 config/config.json 的 openai.api_key 填入密钥，"
                    "或设置环境变量 OPENAI_API_KEY 后重启服务；使用本地兼容服务（Ollama/vLLM 等）时请将 base_url 改为本地地址。")
        client = OpenAIClient.from_config({"openai": oai}, timeout=180)
        intent, reply_text = generate_layout_intent_stream(
            text, hub.project, client, current_intent=hub.intent, on_reply_delta=emit_delta
        )
        if intent is None:
            return reply_text
        hub.apply_intent(intent)
        summary = "已应用布局：" + describe_intent(intent)
        if emit_delta is not None:
            emit_delta("\n" + summary)
        return reply_text + "\n" + summary

    return chat_handler
