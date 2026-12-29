"""全局环境变量加载与大语言模型客户端工厂模块。"""

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=True)


@dataclass
class AgentConfig:
    """统一管理外部 API 凭证与模型参数（零硬编码地域假设）。"""

    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    amap_api_key: str = os.getenv("AMAP_API_KEY", "")
    feishu_app_id: str = os.getenv("FEISHU_APP_ID", "")
    feishu_app_secret: str = os.getenv("FEISHU_APP_SECRET", "")

    def is_deepseek_configured(self) -> bool:
        key = self.deepseek_api_key.strip()
        return bool(key) and ("your-" not in key)

    def is_amap_configured(self) -> bool:
        key = self.amap_api_key.strip()
        return bool(key) and ("your-" not in key)

    def is_feishu_configured(self) -> bool:
        aid, sec = self.feishu_app_id.strip(), self.feishu_app_secret.strip()
        return bool(aid and sec) and ("your-" not in aid) and ("your-" not in sec)


def get_llm(temperature: float = 0.1, max_tokens: int = 300) -> ChatOpenAI:
    """构造兼容 OpenAI 协议的 DeepSeek 客户端，内置 max_tokens 输出熔断保护。"""
    cfg = AgentConfig()
    if not cfg.is_deepseek_configured():
        raise ValueError(f"未检测到有效的 DEEPSEEK_API_KEY，请检查 {ENV_PATH}")

    return ChatOpenAI(
        model=cfg.deepseek_model,
        api_key=cfg.deepseek_api_key,
        base_url=cfg.deepseek_base_url,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=20,
        max_retries=1,
    )
