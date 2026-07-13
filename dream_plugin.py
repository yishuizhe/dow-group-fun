"""Dream-Moments-Dify adapter entry point.

Dream discovers this file from ``plugins/<plugin-name>/dream_plugin.py`` and
calls ``create_plugin``. The adapter records all incoming group text messages;
a non-empty return value is sent directly to the group and bypasses the LLM.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from group_fun import GroupFunConfig, GroupFunService, GroupMessage


class DreamGroupFunPlugin:
    name = "GroupFun"
    version = "4.0.0"

    def __init__(self, plugin_dir: str | Path, logger: logging.Logger | None = None) -> None:
        self.plugin_dir = Path(plugin_dir).resolve()
        self.logger = logger or logging.getLogger(__name__)
        values = self._load_config()
        self.config = GroupFunConfig.from_mapping(values)
        db_value = str(values.get("database_path", "data/fun_center.db") or "data/fun_center.db")
        db_path = Path(db_value)
        if not db_path.is_absolute():
            db_path = self.plugin_dir / db_path
        self.service = GroupFunService(db_path, self.config, self.logger)
        self.enabled = self.config.enabled

    def _load_config(self) -> dict[str, Any]:
        config_path = self.plugin_dir / "config.json"
        if not config_path.exists():
            config_path = self.plugin_dir / "config.json.template"
        if not config_path.exists():
            return {}
        try:
            data = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            self.logger.warning("[GroupFun] 配置读取失败，使用默认值: %s", type(exc).__name__)
            return {}
        return data if isinstance(data, dict) else {}

    def handle_message(self, message: dict[str, Any]) -> str | None:
        if not self.enabled or not message.get("is_group") or message.get("is_self"):
            return None
        content = str(message.get("content") or "").strip()
        if not content:
            return None
        timestamp = message.get("timestamp")
        if not isinstance(timestamp, datetime):
            timestamp = datetime.now()
        return self.service.process(
            GroupMessage(
                group_id=str(message.get("chat_id") or ""),
                user_id=str(message.get("sender_id") or message.get("sender_name") or ""),
                user_name=str(message.get("sender_name") or message.get("sender_id") or ""),
                content=content,
                bot_name=str(message.get("bot_name") or ""),
                created_at=timestamp,
            )
        )


def create_plugin(plugin_dir: str | Path, logger: logging.Logger | None = None) -> DreamGroupFunPlugin:
    return DreamGroupFunPlugin(plugin_dir=plugin_dir, logger=logger)
