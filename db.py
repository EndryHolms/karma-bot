from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any, Dict, Optional

REFERRAL_DAILY_BONUS = 1

logger = logging.getLogger(__name__)


class InsufficientBalanceError(Exception):
    pass


@dataclass(frozen=True)
class UserDoc:
    user_id: int
    username: str
    first_name: str
    balance: int


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def parse_iso_datetime(value: Any) -> Optional[datetime.datetime]:
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=datetime.timezone.utc)
        return value
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except ValueError:
        return None


class KarmaDB:
    """Thread-safe SQLite database with WAL mode and immediate transactions."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            db_path,
            check_same_thread=False,
            isolation_level=None,  # explicit BEGIN / COMMIT
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL DEFAULT '',
                first_name TEXT NOT NULL DEFAULT '',
                balance INTEGER NOT NULL DEFAULT 0,
                language TEXT NOT NULL DEFAULT 'uk',
                zodiac_sign TEXT NOT NULL DEFAULT 'all',
                horoscope_enabled INTEGER NOT NULL DEFAULT 1,
                joined_at TEXT,
                referred_by INTEGER,
                referred_at TEXT,
                referral_bonus_granted INTEGER NOT NULL DEFAULT 0,
                referral_bonus_granted_at TEXT,
                referrals_count INTEGER NOT NULL DEFAULT 0,
                referral_rewards_total INTEGER NOT NULL DEFAULT 0,
                last_daily_card_date TEXT,
                daily_card_lock_date TEXT,
                daily_card_lock_at TEXT,
                active_ai_lock TEXT,
                active_ai_lock_at TEXT,
                matrix_dob TEXT,
                matrix_last_own_req TEXT,
                matrix_free_slots INTEGER NOT NULL DEFAULT 2,
                last_horoscope_share_text TEXT,
                last_horoscope_share_date TEXT,
                last_monthly_card_reminder_month TEXT,
                extra_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE INDEX IF NOT EXISTS idx_users_referred_by ON users(referred_by);

            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chat_history_user_id ON chat_history(user_id, id DESC);

            CREATE TABLE IF NOT EXISTS daily_horoscopes (
                date_key TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT 'gemini',
                payload_json TEXT,
                current_version_id TEXT,
                created_at TEXT,
                generation_error TEXT,
                generation_attempt INTEGER,
                generation_failed_at TEXT,
                preview_sent_at TEXT,
                delivery_started_at TEXT,
                delivery_completed_at TEXT,
                delivery_sent_count INTEGER,
                delivery_error TEXT,
                delivery_failed_at TEXT,
                selected_by_admin INTEGER,
                selected_at TEXT
            );

            CREATE TABLE IF NOT EXISTS horoscope_versions (
                date_key TEXT NOT NULL,
                version_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'gemini',
                created_at TEXT,
                PRIMARY KEY (date_key, version_id)
            );

            CREATE TABLE IF NOT EXISTS bot_navigation (
                nav_key TEXT PRIMARY KEY,
                message_id INTEGER NOT NULL,
                disposable INTEGER NOT NULL DEFAULT 0
            );
            """
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def run_tx(self, fn):
        """Execute a synchronous callable inside an exclusive BEGIN IMMEDIATE transaction."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                result = fn(self._conn)
                self._conn.execute("COMMIT")
                return result
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def run_read(self, fn):
        with self._lock:
            return fn(self._conn)


def _row_to_user_dict(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    extra_raw = data.pop("extra_json", None)
    if extra_raw:
        try:
            extra = json.loads(extra_raw)
            if isinstance(extra, dict):
                for k, v in extra.items():
                    data.setdefault(k, v)
        except json.JSONDecodeError:
            pass
    data["horoscope_enabled"] = bool(data.get("horoscope_enabled", 1))
    data["referral_bonus_granted"] = bool(data.get("referral_bonus_granted", 0))
    return data


async def init_db(db_path: str) -> KarmaDB:
    db = await asyncio.to_thread(KarmaDB, db_path)
    logger.info("Initialized SQLite database at %s (WAL mode)", os.path.abspath(db_path))
    return db


async def ensure_user(
    db: KarmaDB,
    *,
    user_id: int,
    username: str = "",
    first_name: str = "",
) -> bool:
    def _tx(conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT username, first_name FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO users (user_id, username, first_name, balance, joined_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (int(user_id), username or "", first_name or "", _utc_now_iso()),
            )
            return True
        updates: list[str] = []
        params: list[Any] = []
        if username and row["username"] != username:
            updates.append("username = ?")
            params.append(username)
        if first_name and row["first_name"] != first_name:
            updates.append("first_name = ?")
            params.append(first_name)
        if updates:
            params.append(int(user_id))
            conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", params)
        return False

    return await asyncio.to_thread(db.run_tx, _tx)


async def get_user(db: KarmaDB, user_id: int) -> Optional[Dict[str, Any]]:
    def _read(conn: sqlite3.Connection) -> Optional[Dict[str, Any]]:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (int(user_id),)).fetchone()
        return _row_to_user_dict(row) if row is not None else None

    return await asyncio.to_thread(db.run_read, _read)


async def get_all_users(db: KarmaDB) -> list[Dict[str, Any]]:
    def _read(conn: sqlite3.Connection) -> list[Dict[str, Any]]:
        rows = conn.execute("SELECT * FROM users").fetchall()
        return [_row_to_user_dict(r) for r in rows]

    return await asyncio.to_thread(db.run_read, _read)


async def update_user_fields(db: KarmaDB, user_id: int, **fields: Any) -> None:
    if not fields:
        return
    allowed = {
        "username",
        "first_name",
        "balance",
        "language",
        "zodiac_sign",
        "horoscope_enabled",
        "referred_by",
        "referred_at",
        "referral_bonus_granted",
        "referral_bonus_granted_at",
        "referrals_count",
        "referral_rewards_total",
        "last_daily_card_date",
        "daily_card_lock_date",
        "daily_card_lock_at",
        "active_ai_lock",
        "active_ai_lock_at",
        "matrix_dob",
        "matrix_last_own_req",
        "matrix_free_slots",
        "last_horoscope_share_text",
        "last_horoscope_share_date",
        "last_monthly_card_reminder_month",
    }
    clean = {k: v for k, v in fields.items() if k in allowed}
    if not clean:
        return

    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, joined_at) VALUES (?, ?)",
            (int(user_id), _utc_now_iso()),
        )
        assignments = ", ".join(f"{k} = ?" for k in clean)
        values = [int(v) if isinstance(v, bool) else v for v in clean.values()]
        values.append(int(user_id))
        conn.execute(f"UPDATE users SET {assignments} WHERE user_id = ?", values)

    await asyncio.to_thread(db.run_tx, _tx)


async def get_balance(db: KarmaDB, user_id: int) -> int:
    user = await get_user(db, user_id)
    if not user:
        return 0
    try:
        return int(user.get("balance", 0))
    except (TypeError, ValueError):
        return 0


async def increment_balance(db: KarmaDB, user_id: int, delta: int) -> int:
    def _tx(conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (int(user_id),)).fetchone()
        if row is None:
            current = 0
            conn.execute(
                "INSERT INTO users (user_id, balance, joined_at) VALUES (?, 0, ?)",
                (int(user_id), _utc_now_iso()),
            )
        else:
            current = int(row["balance"] or 0)

        new_balance = current + int(delta)
        if new_balance < 0:
            raise InsufficientBalanceError("Not enough balance")

        conn.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_balance, int(user_id)))
        return new_balance

    return await asyncio.to_thread(db.run_tx, _tx)


async def increment_matrix_free_slots(db: KarmaDB, user_id: int, delta: int = 1) -> int:
    def _tx(conn: sqlite3.Connection) -> int:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, joined_at) VALUES (?, ?)",
            (int(user_id), _utc_now_iso()),
        )
        row = conn.execute(
            "SELECT matrix_free_slots FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        current = int(row["matrix_free_slots"] if row and row["matrix_free_slots"] is not None else 2)
        new_slots = max(0, current + int(delta))
        conn.execute(
            "UPDATE users SET matrix_free_slots = ? WHERE user_id = ?",
            (new_slots, int(user_id)),
        )
        return new_slots

    return await asyncio.to_thread(db.run_tx, _tx)


async def bind_referrer(db: KarmaDB, user_id: int, referrer_id: int) -> bool:
    if int(user_id) == int(referrer_id):
        return False

    def _tx(conn: sqlite3.Connection) -> bool:
        user_row = conn.execute(
            "SELECT referred_by FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        ref_row = conn.execute(
            "SELECT 1 FROM users WHERE user_id = ?",
            (int(referrer_id),),
        ).fetchone()
        if user_row is None or ref_row is None:
            return False
        if user_row["referred_by"]:
            return False
        conn.execute(
            """
            UPDATE users
            SET referred_by = ?, referred_at = ?, referral_bonus_granted = 0
            WHERE user_id = ?
            """,
            (int(referrer_id), _utc_now_iso(), int(user_id)),
        )
        return True

    return await asyncio.to_thread(db.run_tx, _tx)


async def grant_referral_bonus_for_daily_card(
    db: KarmaDB,
    user_id: int,
    bonus: int = REFERRAL_DAILY_BONUS,
) -> Optional[int]:
    def _tx(conn: sqlite3.Connection) -> Optional[int]:
        user_row = conn.execute(
            "SELECT referred_by, referral_bonus_granted FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        if user_row is None:
            return None
        referrer_id = user_row["referred_by"]
        if not referrer_id or user_row["referral_bonus_granted"]:
            return None
        referrer_id_int = int(referrer_id)
        if referrer_id_int == int(user_id):
            return None

        ref_row = conn.execute(
            """
            SELECT balance, referrals_count, referral_rewards_total, matrix_free_slots
            FROM users WHERE user_id = ?
            """,
            (referrer_id_int,),
        ).fetchone()
        if ref_row is None:
            return None

        conn.execute(
            """
            UPDATE users
            SET balance = ?, referrals_count = ?, referral_rewards_total = ?, matrix_free_slots = ?
            WHERE user_id = ?
            """,
            (
                int(ref_row["balance"] or 0) + bonus,
                int(ref_row["referrals_count"] or 0) + 1,
                int(ref_row["referral_rewards_total"] or 0) + bonus,
                int(ref_row["matrix_free_slots"] if ref_row["matrix_free_slots"] is not None else 2) + 1,
                referrer_id_int,
            ),
        )
        conn.execute(
            """
            UPDATE users
            SET referral_bonus_granted = 1, referral_bonus_granted_at = ?
            WHERE user_id = ?
            """,
            (_utc_now_iso(), int(user_id)),
        )
        return referrer_id_int

    return await asyncio.to_thread(db.run_tx, _tx)


async def get_referred_users(db: KarmaDB, referrer_id: int) -> list[Dict[str, Any]]:
    def _read(conn: sqlite3.Connection) -> list[Dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM users WHERE referred_by = ? ORDER BY user_id ASC",
            (int(referrer_id),),
        ).fetchall()
        return [_row_to_user_dict(r) for r in rows]

    return await asyncio.to_thread(db.run_read, _read)


async def set_balance(db: KarmaDB, user_id: int, balance: int) -> int:
    def _tx(conn: sqlite3.Connection) -> int:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, joined_at) VALUES (?, ?)",
            (int(user_id), _utc_now_iso()),
        )
        conn.execute("UPDATE users SET balance = ? WHERE user_id = ?", (int(balance), int(user_id)))
        return int(balance)

    return await asyncio.to_thread(db.run_tx, _tx)


async def get_user_stats(db: KarmaDB) -> Dict[str, int]:
    def _read(conn: sqlite3.Connection) -> Dict[str, int]:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_users,
                SUM(CASE WHEN balance > 0 THEN 1 ELSE 0 END) AS users_with_balance,
                SUM(CASE WHEN last_daily_card_date IS NOT NULL AND last_daily_card_date != '' THEN 1 ELSE 0 END) AS users_with_daily_card,
                SUM(CASE WHEN zodiac_sign IS NOT NULL AND zodiac_sign != '' AND zodiac_sign != 'all' THEN 1 ELSE 0 END) AS users_with_zodiac,
                SUM(CASE WHEN referred_by IS NOT NULL THEN 1 ELSE 0 END) AS users_referred,
                SUM(CASE WHEN referrals_count > 0 THEN 1 ELSE 0 END) AS active_referrers,
                COALESCE(SUM(referral_rewards_total), 0) AS total_referral_rewards,
                SUM(CASE WHEN language = 'en' THEN 1 ELSE 0 END) AS lang_en,
                SUM(CASE WHEN language = 'ru' THEN 1 ELSE 0 END) AS lang_ru,
                SUM(CASE WHEN language NOT IN ('en', 'ru') THEN 1 ELSE 0 END) AS lang_uk
            FROM users
            """
        ).fetchone()
        return {k: int(row[k] or 0) for k in row.keys()}

    return await asyncio.to_thread(db.run_read, _read)


async def update_user_zodiac(db: KarmaDB, user_id: int, zodiac_key: str) -> None:
    await update_user_fields(db, user_id, zodiac_sign=zodiac_key)


async def update_user_language(db: KarmaDB, user_id: int, lang: str) -> None:
    await update_user_fields(db, user_id, language=lang)


async def get_user_language(db: KarmaDB, user_id: int) -> str:
    def _read(conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT language FROM users WHERE user_id = ?", (int(user_id),)).fetchone()
        return str(row["language"] or "uk") if row is not None else "uk"

    return await asyncio.to_thread(db.run_read, _read)


async def update_horoscope_enabled(db: KarmaDB, user_id: int, enabled: bool) -> None:
    await update_user_fields(db, user_id, horoscope_enabled=enabled)


async def claim_daily_card_slot(db: KarmaDB, user_id: int, date_key: str) -> str:
    def _tx(conn: sqlite3.Connection) -> str:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, joined_at) VALUES (?, ?)",
            (int(user_id), _utc_now_iso()),
        )
        row = conn.execute(
            "SELECT last_daily_card_date, daily_card_lock_date FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        if row["last_daily_card_date"] == date_key:
            return "opened"
        if row["daily_card_lock_date"] == date_key:
            return "locked"
        conn.execute(
            """
            UPDATE users
            SET daily_card_lock_date = ?, daily_card_lock_at = ?
            WHERE user_id = ?
            """,
            (date_key, _utc_now_iso(), int(user_id)),
        )
        return "claimed"

    return await asyncio.to_thread(db.run_tx, _tx)


async def complete_daily_card_slot(db: KarmaDB, user_id: int, date_key: str) -> None:
    await update_user_fields(
        db,
        user_id,
        last_daily_card_date=date_key,
        daily_card_lock_date=None,
        daily_card_lock_at=None,
    )


async def release_daily_card_slot(db: KarmaDB, user_id: int, date_key: str) -> None:
    def _tx(conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT last_daily_card_date, daily_card_lock_date FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        if row is None:
            return
        if row["last_daily_card_date"] == date_key or row["daily_card_lock_date"] != date_key:
            return
        conn.execute(
            "UPDATE users SET daily_card_lock_date = NULL, daily_card_lock_at = NULL WHERE user_id = ?",
            (int(user_id),),
        )

    await asyncio.to_thread(db.run_tx, _tx)


async def log_chat_message(db: KarmaDB, user_id: int, role: str, text: str) -> None:
    def _tx(conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO chat_history (user_id, role, text, timestamp) VALUES (?, ?, ?, ?)",
            (int(user_id), role, text, _utc_now_iso()),
        )

    await asyncio.to_thread(db.run_tx, _tx)


async def get_chat_history(db: KarmaDB, user_id: int, limit: int = 20) -> list[Dict[str, Any]]:
    def _read(conn: sqlite3.Connection) -> list[Dict[str, Any]]:
        rows = conn.execute(
            "SELECT role, text, timestamp FROM chat_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (int(user_id), int(limit)),
        ).fetchall()
        return [dict(r) for r in rows]

    return await asyncio.to_thread(db.run_read, _read)


async def claim_ai_action_lock(db: KarmaDB, user_id: int, action_key: str) -> bool:
    def _tx(conn: sqlite3.Connection) -> bool:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, joined_at) VALUES (?, ?)",
            (int(user_id), _utc_now_iso()),
        )
        row = conn.execute(
            "SELECT active_ai_lock, active_ai_lock_at FROM users WHERE user_id = ?",
            (int(user_id),),
        ).fetchone()
        if row["active_ai_lock"]:
            lock_at = parse_iso_datetime(row["active_ai_lock_at"])
            if lock_at:
                now = datetime.datetime.now(datetime.timezone.utc)
                if (now - lock_at).total_seconds() < 300:
                    return False
        conn.execute(
            "UPDATE users SET active_ai_lock = ?, active_ai_lock_at = ? WHERE user_id = ?",
            (action_key, _utc_now_iso(), int(user_id)),
        )
        return True

    return await asyncio.to_thread(db.run_tx, _tx)


async def release_ai_action_lock(db: KarmaDB, user_id: int, action_key: str | None = None) -> None:
    def _tx(conn: sqlite3.Connection) -> None:
        if action_key is not None:
            row = conn.execute(
                "SELECT active_ai_lock FROM users WHERE user_id = ?",
                (int(user_id),),
            ).fetchone()
            if row is None or row["active_ai_lock"] != action_key:
                return
        conn.execute(
            "UPDATE users SET active_ai_lock = NULL, active_ai_lock_at = NULL WHERE user_id = ?",
            (int(user_id),),
        )

    try:
        await asyncio.to_thread(db.run_tx, _tx)
    except Exception as exc:
        logger.warning(
            "AI_ACTION_LOCK_RELEASE_FAILED user_id=%s error_type=%s error=%s",
            user_id,
            type(exc).__name__,
            exc,
        )


async def get_and_set_nav_menu(
    db: KarmaDB,
    nav_key: str,
    message_id: int,
    disposable: bool,
) -> Dict[str, Any]:
    """Atomically fetch previous navigation entry and replace it with the new one."""
    def _tx(conn: sqlite3.Connection) -> Dict[str, Any]:
        row = conn.execute(
            "SELECT message_id, disposable FROM bot_navigation WHERE nav_key = ?",
            (nav_key,),
        ).fetchone()
        previous = {"message_id": row["message_id"], "disposable": bool(row["disposable"])} if row else {}
        conn.execute(
            """
            INSERT INTO bot_navigation (nav_key, message_id, disposable)
            VALUES (?, ?, ?)
            ON CONFLICT(nav_key) DO UPDATE SET
                message_id = excluded.message_id,
                disposable = excluded.disposable
            """,
            (nav_key, int(message_id), 1 if disposable else 0),
        )
        return previous

    return await asyncio.to_thread(db.run_tx, _tx)
