from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from group_fun import GroupFunService, GroupMessage


class GroupFunServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "fun.db"
        self.service = GroupFunService(
            self.db_path,
            {
                "meme_min_users": 3,
                "water_king_threshold": 3,
                "night_owl_threshold": 2,
                "early_bird_threshold": 2,
            },
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def send(
        self,
        user: str,
        content: str,
        *,
        when: datetime | None = None,
        group: str = "\u6d4b\u8bd5\u7fa4",
        bot_name: str = "\u673a\u5668\u4eba",
    ) -> str | None:
        return self.service.process(
            GroupMessage(
                group_id=group,
                user_id=user,
                user_name=user,
                content=content,
                bot_name=bot_name,
                created_at=when or datetime(2026, 7, 14, 12, 0, 0),
            )
        )

    def scalar(self, sql: str, params: tuple = ()):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchone()[0]
        finally:
            conn.close()

    def test_plain_message_is_recorded_without_reply(self):
        self.assertIsNone(self.send("\u5c0f\u660e", "\u5927\u5bb6\u597d"))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM chat_records"), 1)

    def test_water_rank_commands_cover_day_week_and_month(self):
        now = datetime(2026, 7, 14, 12, 0, 0)
        self.send("\u5c0f\u660e", "\u7b2c\u4e00\u6761", when=now)
        self.send("\u5c0f\u660e", "\u7b2c\u4e8c\u6761", when=now)
        self.send("\u5c0f\u7ea2", "\u7b2c\u4e00\u6761", when=now)

        today = self.send("\u5c0f\u7ea2", "\u4eca\u65e5\u6c34\u738b", when=now)
        week = self.send("\u5c0f\u7ea2", "\u672c\u5468\u6c34\u738b", when=now)
        month = self.send("\u5c0f\u7ea2", "\u672c\u6708\u6c34\u738b", when=now)

        self.assertIn("\u4eca\u65e5\u6c34\u738b", today)
        self.assertIn("\u672c\u5468\u6c34\u738b", week)
        self.assertIn("\u672c\u6708\u6c34\u738b", month)
        self.assertIn("\u5c0f\u660e: 2\u6761", today)

    def test_at_bot_command_is_recognized(self):
        reply = self.send("\u5c0f\u660e", "@\u673a\u5668\u4eba \u4eca\u65e5\u6c34\u738b")
        self.assertIn("\u4eca\u65e5\u6c34\u738b", reply)

    def test_command_prefix_is_enforced(self):
        service = GroupFunService(
            Path(self.temp_dir.name) / "prefix.db",
            {"command_prefix": "/", "meme_min_users": 3},
        )
        msg = GroupMessage("\u7fa4", "u", "\u7528\u6237", "\u4eca\u65e5\u6c34\u738b", "\u673a\u5668\u4eba")
        self.assertIsNone(service.process(msg))
        self.assertIn(
            "\u4eca\u65e5\u6c34\u738b",
            service.process(GroupMessage("\u7fa4", "u", "\u7528\u6237", "/\u4eca\u65e5\u6c34\u738b", "\u673a\u5668\u4eba")),
        )

    def test_meme_requires_distinct_users_and_creator_is_counted_once(self):
        phrase = "\u8fd9\u4e5f\u592a\u53ef\u7231\u4e86"
        self.send("A", phrase)
        self.send("A", phrase)
        self.send("B", phrase)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM meme_dict"), 0)

        self.send("C", phrase)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM meme_dict"), 1)
        self.assertEqual(
            self.scalar("SELECT usage_count FROM meme_dict WHERE meme_text = ?", (phrase,)),
            3,
        )
        self.assertEqual(
            self.scalar("SELECT meme_count FROM user_meme_stats WHERE user_id = 'A'"),
            1,
        )

        self.send("D", phrase)
        self.send("D", phrase)
        self.assertEqual(
            self.scalar("SELECT usage_count FROM meme_dict WHERE meme_text = ?", (phrase,)),
            4,
        )
        self.assertEqual(
            self.scalar("SELECT meme_count FROM user_meme_stats WHERE user_id = 'A'"),
            1,
        )
        rank = self.send("A", "\u6897\u767e\u79d1")
        self.assertIn(phrase, rank)
        self.assertIn("4 \u4eba\u7528\u8fc7", rank)

    def test_achievements_unlock_for_water_night_and_early_messages(self):
        for index in range(3):
            self.send("A", f"day-{index}", when=datetime(2026, 7, 14, 12, index))
        for index in range(2):
            self.send("A", f"night-{index}", when=datetime(2026, 7, 14, 1, index))
        for index in range(2):
            self.send("A", f"early-{index}", when=datetime(2026, 7, 14, 7, index))

        reply = self.send("A", "\u6211\u7684\u6210\u5c31", when=datetime(2026, 7, 14, 12, 30))
        self.assertIn("\u6c34\u738b", reply)
        self.assertIn("\u591c\u732b\u5b50", reply)
        self.assertIn("\u65e9\u8d77\u9e1f", reply)
        self.assertGreaterEqual(reply.count("\u5df2\u5b8c\u6210"), 3)

    def test_disabled_service_does_not_write_database(self):
        service = GroupFunService(Path(self.temp_dir.name) / "disabled.db", {"enabled": False})
        result = service.process(GroupMessage("\u7fa4", "u", "\u7528\u6237", "\u4eca\u65e5\u6c34\u738b"))
        self.assertIsNone(result)
        conn = sqlite3.connect(service.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_records").fetchone()[0], 0)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
