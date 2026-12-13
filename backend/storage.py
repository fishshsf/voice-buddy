"""设置写回 .env，SQLite 只保存经过验证的使用偏好。"""

import base64
import os
import shutil
import sqlite3
from pathlib import Path

import win32crypt
from dotenv import set_key

from .config import ENV_FILE, HOME, LOG, TEMPLATE, Settings

FIELDS = {
    "listen": "voice_listen",
    "speak": "voice_speak",
    "wake": "voice_wake_word",
    "screenshots": "allow_screenshots",
}


class Store:
    def __init__(self, directory: Path = HOME):
        directory.mkdir(parents=True, exist_ok=True)
        self.env_file = ENV_FILE if directory == HOME else directory / ".env"
        if not self.env_file.exists():
            shutil.copyfile(TEMPLATE, self.env_file)
        self.config = Settings.load(self.env_file)
        self.db = sqlite3.connect(directory / "assistant.sqlite3")
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS preferences (k TEXT PRIMARY KEY, v TEXT)")

    def close(self) -> None:
        self.db.close()

    def get(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT v FROM preferences WHERE k=?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (key, value))

    def settings(self) -> dict:
        return {k: getattr(self.config, v) for k, v in FIELDS.items()}

    def change(self, patch: dict) -> None:
        if not patch:
            return
        # 先校验临时文件，再一次替换，避免半写入及破坏用户的注释。
        staging = self.env_file.with_suffix(".env.tmp")
        try:
            shutil.copyfile(self.env_file, staging)
            for field, value in patch.items():
                val = str(value).lower() if isinstance(value, bool) else str(value)
                set_key(staging, field.upper(), val, quote_mode="never")
            updated = Settings.load(staging)
            staging.replace(self.env_file)
            self.config = updated
        finally:
            staging.unlink(missing_ok=True)

    def save_settings(self, patch: dict) -> None:
        self.change({FIELDS[k]: v for k, v in patch.items()})

    def save_key(self, value: str) -> None:
        value = value.strip()
        if value:
            if len(value) < 12 or not value.isascii() or any(c.isspace() for c in value):
                raise ValueError("密钥格式不正确")
            blob = win32crypt.CryptProtectData(value.encode(), "XiaoPeng", None, None, None, 1)
            value = "dpapi:" + base64.b64encode(blob).decode("ascii")
        self.change({"deepseek_api_key": value})

    def key(self) -> str:
        value = self.config.deepseek_api_key.get_secret_value()
        if not value.startswith("dpapi:"):
            return value or os.environ.get("DEEPSEEK_API_KEY", "")
        try:
            blob = base64.b64decode(value[6:], validate=True)
            return win32crypt.CryptUnprotectData(blob, None, None, None, 1)[1].decode()
        except win32crypt.error, ValueError:
            LOG.warning("key.decrypt_failed")
            return ""
