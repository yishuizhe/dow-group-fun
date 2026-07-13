"""SQLite-backed group entertainment features.

The module intentionally has no dependency on Dream-Moments-Dify or the legacy
chatgpt-on-wechat plugin framework. Framework adapters only need to construct a
``GroupMessage`` and send the optional string returned by ``process``.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class GroupMessage:
    group_id: str
    user_id: str
    user_name: str
    content: str
    bot_name: str = ""
    created_at: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True, slots=True)
class GroupFunConfig:
    enabled: bool = True
    max_record_days: int = 30
    top_limit: int = 3
    meme_min_users: int = 3
    meme_max_length: int = 50
    water_king_threshold: int = 50
    night_owl_threshold: int = 3
    early_bird_threshold: int = 3
    command_prefix: str = ""

    @classmethod
    def from_mapping(cls, values: Mapping[str, Any] | None) -> "GroupFunConfig":
        values = values or {}

        def integer(name: str, default: int, minimum: int = 1) -> int:
            try:
                return max(minimum, int(values.get(name, default)))
            except (TypeError, ValueError):
                return default

        enabled = values.get("enabled", True)
        if isinstance(enabled, str):
            enabled = enabled.strip().lower() not in {"0", "false", "no", "off"}

        return cls(
            enabled=bool(enabled),
            max_record_days=integer("max_record_days", 30),
            top_limit=integer("top_limit", 3),
            meme_min_users=integer("meme_min_users", 3, minimum=2),
            meme_max_length=integer("meme_max_length", 50),
            water_king_threshold=integer("water_king_threshold", 50),
            night_owl_threshold=integer("night_owl_threshold", 3),
            early_bird_threshold=integer("early_bird_threshold", 3),
            command_prefix=str(values.get("command_prefix", "") or "").strip(),
        )


class GroupFunService:
    """Collect group messages and answer entertainment commands."""

    def __init__(
        self,
        db_path: str | Path,
        config: GroupFunConfig | Mapping[str, Any] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.config = config if isinstance(config, GroupFunConfig) else GroupFunConfig.from_mapping(config)
        self.logger = logger or logging.getLogger(__name__)
        self._lock = threading.RLock()
        self._init_database()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_database(self) -> None:
        with self._lock, self._connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS chat_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id TEXT NOT NULL,
                    user_nickname TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    create_time TEXT NOT NULL,
                    hour_group INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_group_time
                    ON chat_records(group_id, create_time);
                CREATE INDEX IF NOT EXISTS idx_chat_group_user_time
                    ON chat_records(group_id, user_id, create_time);
                CREATE INDEX IF NOT EXISTS idx_chat_group_content
                    ON chat_records(group_id, content);

                CREATE TABLE IF NOT EXISTS meme_dict (
                    group_id TEXT NOT NULL,
                    meme_text TEXT NOT NULL,
                    creator TEXT NOT NULL,
                    creator_id TEXT NOT NULL,
                    usage_count INTEGER NOT NULL DEFAULT 1,
                    create_time TEXT NOT NULL,
                    PRIMARY KEY (group_id, meme_text)
                );

                CREATE TABLE IF NOT EXISTS meme_users (
                    group_id TEXT NOT NULL,
                    meme_text TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    first_use_time TEXT NOT NULL,
                    PRIMARY KEY (group_id, meme_text, user_id)
                );

                CREATE TABLE IF NOT EXISTS user_meme_stats (
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    meme_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, group_id)
                );

                CREATE TABLE IF NOT EXISTS user_achievements (
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    achievement_id TEXT NOT NULL,
                    unlock_time TEXT NOT NULL,
                    PRIMARY KEY (user_id, group_id, achievement_id)
                );

                CREATE TABLE IF NOT EXISTS hour_stats (
                    user_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    hour_group INTEGER NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    date TEXT NOT NULL,
                    PRIMARY KEY (user_id, group_id, hour_group, date)
                );
                """
            )
            cutoff = (datetime.now() - timedelta(days=self.config.max_record_days)).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            cutoff_date = cutoff[:10]
            conn.execute("DELETE FROM chat_records WHERE create_time < ?", (cutoff,))
            conn.execute("DELETE FROM hour_stats WHERE date < ?", (cutoff_date,))

    def process(self, message: GroupMessage) -> str | None:
        """Record one incoming group message and return a command reply if any."""
        if not self.config.enabled:
            return None

        group_id = str(message.group_id or "").strip()
        user_id = str(message.user_id or message.user_name or "").strip()
        user_name = str(message.user_name or user_id).strip()
        content = str(message.content or "").strip()
        if not group_id or not user_id or not content:
            return None

        created_at = message.created_at if isinstance(message.created_at, datetime) else datetime.now()
        normalized = GroupMessage(
            group_id=group_id,
            user_id=user_id,
            user_name=user_name,
            content=content,
            bot_name=str(message.bot_name or "").strip(),
            created_at=created_at,
        )

        with self._lock, self._connection() as conn:
            self._save_message(conn, normalized)
            self._update_hour_stats(conn, normalized)
            if self.is_potential_meme(content):
                self._update_meme(conn, normalized)
            self._update_achievements(conn, normalized)
            command = self._extract_command(content, normalized.bot_name)
            return self._execute_command(conn, command, normalized)

    def is_potential_meme(self, content: str) -> bool:
        text = str(content or "").strip()
        if not text or len(text) > self.config.meme_max_length:
            return False
        if text.startswith("[") and text.endswith("]"):
            return False
        if any(keyword in text for keyword in ("梗百科", "梗排行榜", "水王", "我的成就", "娱乐帮助")):
            return False
        return True

    def _save_message(self, conn: sqlite3.Connection, message: GroupMessage) -> None:
        conn.execute(
            """
            INSERT INTO chat_records
                (group_id, user_nickname, user_id, content, create_time, hour_group)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                message.group_id,
                message.user_name,
                message.user_id,
                message.content,
                message.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                message.created_at.hour,
            ),
        )

    def _update_hour_stats(self, conn: sqlite3.Connection, message: GroupMessage) -> None:
        conn.execute(
            """
            INSERT INTO hour_stats (user_id, group_id, hour_group, count, date)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(user_id, group_id, hour_group, date)
            DO UPDATE SET count = count + 1
            """,
            (
                message.user_id,
                message.group_id,
                message.created_at.hour,
                message.created_at.strftime("%Y-%m-%d"),
            ),
        )

    def _update_meme(self, conn: sqlite3.Connection, message: GroupMessage) -> None:
        first_use = message.created_at.strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            INSERT OR IGNORE INTO meme_users
                (group_id, meme_text, user_id, first_use_time)
            VALUES (?, ?, ?, ?)
            """,
            (message.group_id, message.content, message.user_id, first_use),
        )
        distinct_users = conn.execute(
            """
            SELECT COUNT(*) FROM meme_users
            WHERE group_id = ? AND meme_text = ?
            """,
            (message.group_id, message.content),
        ).fetchone()[0]
        if distinct_users < self.config.meme_min_users:
            return

        existing = conn.execute(
            "SELECT creator_id FROM meme_dict WHERE group_id = ? AND meme_text = ?",
            (message.group_id, message.content),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE meme_dict SET usage_count = ?
                WHERE group_id = ? AND meme_text = ?
                """,
                (distinct_users, message.group_id, message.content),
            )
            return

        creator = conn.execute(
            """
            SELECT user_nickname, user_id, create_time
            FROM chat_records
            WHERE group_id = ? AND content = ?
            ORDER BY id ASC LIMIT 1
            """,
            (message.group_id, message.content),
        ).fetchone()
        if not creator:
            return

        conn.execute(
            """
            INSERT INTO meme_dict
                (group_id, meme_text, creator, creator_id, usage_count, create_time)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                message.group_id,
                message.content,
                creator["user_nickname"],
                creator["user_id"],
                distinct_users,
                creator["create_time"],
            ),
        )
        conn.execute(
            """
            INSERT INTO user_meme_stats (user_id, group_id, meme_count)
            VALUES (?, ?, 1)
            ON CONFLICT(user_id, group_id)
            DO UPDATE SET meme_count = meme_count + 1
            """,
            (creator["user_id"], message.group_id),
        )

    def _update_achievements(self, conn: sqlite3.Connection, message: GroupMessage) -> None:
        date = message.created_at.strftime("%Y-%m-%d")
        water_count = conn.execute(
            """
            SELECT COUNT(*) FROM chat_records
            WHERE group_id = ? AND user_id = ? AND date(create_time) = ?
            """,
            (message.group_id, message.user_id, date),
        ).fetchone()[0]
        if water_count >= self.config.water_king_threshold:
            self._grant(conn, message.user_id, message.group_id, "water_king", message.created_at)

        night_count = conn.execute(
            """
            SELECT COALESCE(SUM(count), 0) FROM hour_stats
            WHERE user_id = ? AND group_id = ? AND hour_group BETWEEN 0 AND 4 AND date = ?
            """,
            (message.user_id, message.group_id, date),
        ).fetchone()[0]
        if night_count >= self.config.night_owl_threshold:
            self._grant(conn, message.user_id, message.group_id, "night_owl", message.created_at)

        early_count = conn.execute(
            """
            SELECT COALESCE(SUM(count), 0) FROM hour_stats
            WHERE user_id = ? AND group_id = ? AND hour_group BETWEEN 6 AND 8 AND date = ?
            """,
            (message.user_id, message.group_id, date),
        ).fetchone()[0]
        if early_count >= self.config.early_bird_threshold:
            self._grant(conn, message.user_id, message.group_id, "early_bird", message.created_at)

        meme_count_row = conn.execute(
            """
            SELECT meme_count FROM user_meme_stats
            WHERE user_id = ? AND group_id = ?
            """,
            (message.user_id, message.group_id),
        ).fetchone()
        meme_count = int(meme_count_row[0]) if meme_count_row else 0
        if meme_count >= 10:
            self._grant(conn, message.user_id, message.group_id, "meme_lord", message.created_at)

    @staticmethod
    def _grant(
        conn: sqlite3.Connection,
        user_id: str,
        group_id: str,
        achievement_id: str,
        created_at: datetime,
    ) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO user_achievements
                (user_id, group_id, achievement_id, unlock_time)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, group_id, achievement_id, created_at.strftime("%Y-%m-%d %H:%M:%S")),
        )

    def _extract_command(self, content: str, bot_name: str) -> str:
        text = content.strip()
        if bot_name:
            for prefix in (f"@{bot_name}", bot_name):
                if text.startswith(prefix):
                    text = text[len(prefix) :].lstrip(" \t\u2005,，:：")
                    break
        if self.config.command_prefix:
            if not text.startswith(self.config.command_prefix):
                return ""
            text = text[len(self.config.command_prefix) :].lstrip()
        return text.strip().lower()

    def _execute_command(
        self,
        conn: sqlite3.Connection,
        command: str,
        message: GroupMessage,
    ) -> str | None:
        if not command:
            return None
        if command.startswith("今日水王"):
            return self._water_rank(conn, message.group_id, "day", message.created_at)
        if command.startswith("本周水王"):
            return self._water_rank(conn, message.group_id, "week", message.created_at)
        if command.startswith("本月水王"):
            return self._water_rank(conn, message.group_id, "month", message.created_at)
        if command.startswith(("梗百科", "梗排行榜")):
            return self._meme_rank(conn, message.group_id)
        if command.startswith("我的成就"):
            return self._achievements(conn, message.group_id, message.user_id, message.created_at)
        if command.startswith(("群聊娱乐帮助", "娱乐帮助", "群聊娱乐")):
            return self.help_text()
        return None

    def _water_rank(
        self,
        conn: sqlite3.Connection,
        group_id: str,
        period: str,
        now: datetime,
    ) -> str:
        if period == "day":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            title = "今日水王🏆"
        elif period == "week":
            day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            start = day_start - timedelta(days=day_start.weekday())
            title = "本周水王🏆"
        elif period == "month":
            start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            title = "本月水王🏆"
        else:
            return "无效的时间范围"

        rows = conn.execute(
            """
            SELECT user_nickname, COUNT(*) AS message_count
            FROM chat_records
            WHERE group_id = ? AND create_time >= ?
            GROUP BY user_id, user_nickname
            ORDER BY message_count DESC, MIN(id) ASC
            LIMIT ?
            """,
            (group_id, start.strftime("%Y-%m-%d %H:%M:%S"), self.config.top_limit),
        ).fetchall()
        if not rows:
            return f"{title.replace('🏆', '')}还没有水王哦~"
        medals = ["🥇", "🥈", "🥉"]
        lines = [f"【{title}】"]
        for index, row in enumerate(rows):
            marker = medals[index] if index < len(medals) else f"{index + 1}."
            lines.append(f"{marker} {row['user_nickname']}: {row['message_count']}条")
        return "\n".join(lines)

    def _meme_rank(self, conn: sqlite3.Connection, group_id: str) -> str:
        rows = conn.execute(
            """
            SELECT meme_text, creator, usage_count
            FROM meme_dict
            WHERE group_id = ?
            ORDER BY usage_count DESC, create_time ASC
            LIMIT 10
            """,
            (group_id,),
        ).fetchall()
        if not rows:
            return "本群还没有流行梗哦~"
        lines = ["【梗百科🤪】"]
        for index, row in enumerate(rows, 1):
            lines.append(
                f"{index}. {row['meme_text']}（最早由 {row['creator']} 使用，{row['usage_count']} 人用过）"
            )
        return "\n".join(lines)

    def _achievements(
        self,
        conn: sqlite3.Connection,
        group_id: str,
        user_id: str,
        now: datetime,
    ) -> str:
        unlocked = {
            row[0]
            for row in conn.execute(
                """
                SELECT achievement_id FROM user_achievements
                WHERE user_id = ? AND group_id = ?
                """,
                (user_id, group_id),
            ).fetchall()
        }
        date = now.strftime("%Y-%m-%d")
        water_count = conn.execute(
            """
            SELECT COUNT(*) FROM chat_records
            WHERE group_id = ? AND user_id = ? AND date(create_time) = ?
            """,
            (group_id, user_id, date),
        ).fetchone()[0]
        night_count = conn.execute(
            """
            SELECT COALESCE(SUM(count), 0) FROM hour_stats
            WHERE user_id = ? AND group_id = ? AND hour_group BETWEEN 0 AND 4 AND date = ?
            """,
            (user_id, group_id, date),
        ).fetchone()[0]
        early_count = conn.execute(
            """
            SELECT COALESCE(SUM(count), 0) FROM hour_stats
            WHERE user_id = ? AND group_id = ? AND hour_group BETWEEN 6 AND 8 AND date = ?
            """,
            (user_id, group_id, date),
        ).fetchone()[0]
        meme_row = conn.execute(
            """
            SELECT meme_count FROM user_meme_stats
            WHERE user_id = ? AND group_id = ?
            """,
            (user_id, group_id),
        ).fetchone()
        meme_count = int(meme_row[0]) if meme_row else 0

        definitions = {
            "meme_lord": ("🤪梗王", "原创梗累计达到10个", meme_count, 10),
            "water_king": (
                "🏆水王",
                f"单日发言达到{self.config.water_king_threshold}条",
                water_count,
                self.config.water_king_threshold,
            ),
            "night_owl": (
                "🌙夜猫子",
                f"凌晨0-5点发言达到{self.config.night_owl_threshold}次",
                night_count,
                self.config.night_owl_threshold,
            ),
            "early_bird": (
                "🐦早起鸟",
                f"早上6-8点发言达到{self.config.early_bird_threshold}次",
                early_count,
                self.config.early_bird_threshold,
            ),
        }
        lines = ["【我的成就🏅】"]
        if unlocked:
            lines.append("=== 已解锁 ===")
            for achievement_id, (name, description, _, _) in definitions.items():
                if achievement_id in unlocked:
                    lines.append(f"{name}: {description}")
        lines.append("\n=== 当前进度 ===")
        for achievement_id, (name, _, current, target) in definitions.items():
            state = "已完成" if achievement_id in unlocked else f"{current}/{target}"
            lines.append(f"{name}: {state}")
        return "\n".join(lines)

    def help_text(self) -> str:
        prefix = self.config.command_prefix
        commands = [
            "今日水王 - 查看今日发言排行",
            "本周水王 - 查看本周发言排行",
            "本月水王 - 查看本月发言排行",
            "梗百科 / 梗排行榜 - 查看本群流行梗",
            "我的成就 - 查看个人成就和进度",
            "娱乐帮助 - 查看本说明",
        ]
        if prefix:
            commands = [f"{prefix}{item}" for item in commands]
        return "【群聊娱乐中心】\n" + "\n".join(f"{i}. {item}" for i, item in enumerate(commands, 1))
