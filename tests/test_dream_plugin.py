from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from dream_plugin import DreamGroupFunPlugin


class DreamPluginTests(unittest.TestCase):
    def make_plugin(self, values: dict | None = None):
        temp = tempfile.TemporaryDirectory()
        plugin_dir = Path(temp.name)
        config = {"database_path": "data/test.db", "meme_min_users": 3}
        config.update(values or {})
        (plugin_dir / "config.json").write_text(
            json.dumps(config, ensure_ascii=False), encoding="utf-8"
        )
        return temp, DreamGroupFunPlugin(plugin_dir)

    @staticmethod
    def message(**overrides):
        data = {
            "chat_id": "\u6d4b\u8bd5\u7fa4",
            "sender_id": "u1",
            "sender_name": "\u5c0f\u660e",
            "content": "\u5927\u5bb6\u597d",
            "bot_name": "\u673a\u5668\u4eba",
            "timestamp": datetime(2026, 7, 14, 12, 0, 0),
            "is_group": True,
            "is_self": False,
        }
        data.update(overrides)
        return data

    def test_group_command_returns_direct_reply_and_writes_local_data(self):
        temp, plugin = self.make_plugin()
        self.addCleanup(temp.cleanup)

        self.assertIsNone(plugin.handle_message(self.message()))
        reply = plugin.handle_message(self.message(content="\u4eca\u65e5\u6c34\u738b"))

        self.assertIn("\u4eca\u65e5\u6c34\u738b", reply)
        self.assertTrue((Path(temp.name) / "data" / "test.db").exists())

    def test_private_and_self_messages_are_ignored(self):
        temp, plugin = self.make_plugin()
        self.addCleanup(temp.cleanup)
        self.assertIsNone(plugin.handle_message(self.message(is_group=False)))
        self.assertIsNone(plugin.handle_message(self.message(is_self=True)))
        conn = sqlite3.connect(plugin.service.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_records").fetchone()[0], 0)
        finally:
            conn.close()

    def test_disabled_config_is_respected(self):
        temp, plugin = self.make_plugin({"enabled": False})
        self.addCleanup(temp.cleanup)
        self.assertIsNone(plugin.handle_message(self.message(content="\u4eca\u65e5\u6c34\u738b")))

    def test_template_is_public_valid_json(self):
        root = Path(__file__).resolve().parents[1]
        raw = (root / "config.json.template").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(data["database_path"], "data/fun_center.db")
        forbidden = ("api_key", "token", "password", "wxid", "phone", "email")
        lowered = raw.decode("utf-8").lower()
        for item in forbidden:
            self.assertNotIn(item, lowered)


if __name__ == "__main__":
    unittest.main()
