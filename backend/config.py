"""从开发目录或用户目录的 .env 读取配置，统一执行类型与边界校验。"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr

FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
MODELS = Path(sys.executable).parent.parent / "models" if FROZEN else ROOT / "models"
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "XiaoPeng"
ENV_FILE = (HOME if FROZEN else ROOT) / ".env"
TEMPLATE = ROOT / ".env.example"
LOG = logging.getLogger("xiaopeng")


class Settings(BaseModel):
    """每个字段对应 .env 中的同名大写选项。"""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)
    deepseek_base_url: str = Field(pattern=r"^https://[^\s?#@]+$")
    deepseek_model: str = Field(min_length=1, max_length=128)
    deepseek_api_key: SecretStr
    model_timeout_seconds: float = Field(ge=1, le=300)
    model_max_tokens: int = Field(ge=128, le=32000)
    voice_listen: bool
    voice_wake_word: str = Field(pattern=r"^[\u4e00-\u9fffA-Za-z0-9]{2,12}$")
    voice_speak: bool
    voice_silence_seconds: float = Field(ge=0.25, le=3)
    voice_max_seconds: float = Field(ge=3, le=30)
    voice_threads: int = Field(ge=1, le=8)
    tts_speaker: int = Field(ge=3, le=57)
    tts_speed: float = Field(ge=0.7, le=1.4)
    tts_threads: int = Field(ge=1, le=8)
    voice_min_speech_seconds: float = Field(ge=0.1, le=0.5)
    wake_timeout_seconds: int = Field(ge=3, le=60)
    followup_seconds: int = Field(ge=5, le=180)
    allow_screenshots: bool
    max_agent_steps: int = Field(ge=1, le=100)
    tool_timeout_seconds: float = Field(ge=2, le=120)
    question_timeout_seconds: int = Field(ge=10, le=600)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"]
    log_max_bytes: int = Field(ge=1024)
    log_backups: int = Field(ge=1, le=50)

    @classmethod
    def load(cls, path: Path = ENV_FILE) -> "Settings":
        raw = dotenv_values(TEMPLATE, interpolate=False)
        if path.is_file():
            raw.update(dotenv_values(path, interpolate=False))
        return cls.model_validate({k.lower(): v for k, v in raw.items()})

    @property
    def endpoint(self) -> str:
        return self.deepseek_base_url.rstrip("/") + "/v1/messages"


def setup_log(config: Settings, home: Path = HOME) -> None:
    (home / "logs").mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        home / "logs" / "assistant.log",
        maxBytes=config.log_max_bytes,
        backupCount=config.log_backups,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOG.setLevel(config.log_level)
    LOG.addHandler(handler)
    LOG.propagate = False
