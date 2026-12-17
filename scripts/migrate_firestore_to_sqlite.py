"""One-time migration script: exports all Firestore data into local SQLite karma.db."""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import load_settings
from db import KarmaDB
from firebase_db import init_firestore


def _to_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=datetime.timezone.utc)
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, datetime.datetime) or hasattr(value, "isoformat"):
        return _to_iso(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return str(value)


async def migrate() -> None:
    settings = load_settings()
    fs_db = await init_firestore(
        settings.firebase_cred_path,
        firebase_credentials_json=settings.firebase_credentials_json,
        firebase_credentials_b64=settings.firebase_credentials_b64,
    )
    sq_db = KarmaDB(settings.db_path)

    known_user_cols = {
        "username",
        "first_name",
        "balance",
        "language",
        "zodiac_sign",
        "horoscope_enabled",
        "joined_at",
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

    users_count = 0
    chat_count = 0
    horoscopes_count = 0
    versions_count = 0
    nav_count = 0

    print("Exporting users and chat_history from Firestore...")
    user_snaps = list(fs_db.collection("users").stream())

    def _insert_users(conn):
        nonlocal users_count, chat_count
        for snap in user_snaps:
            try:
                user_id = int(snap.id)
            except ValueError:
                continue
            data = snap.to_dict() or {}
            extra = {k: _json_safe(v) for k, v in data.items() if k not in known_user_cols}
            conn.execute(
                """
                INSERT INTO users (
                    user_id, username, first_name, balance, language, zodiac_sign,
                    horoscope_enabled, joined_at, referred_by, referred_at,
                    referral_bonus_granted, referral_bonus_granted_at,
                    referrals_count, referral_rewards_total,
                    last_daily_card_date, daily_card_lock_date, daily_card_lock_at,
                    active_ai_lock, active_ai_lock_at,
                    matrix_dob, matrix_last_own_req, matrix_free_slots,
                    last_horoscope_share_text, last_horoscope_share_date,
                    last_monthly_card_reminder_month, extra_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    balance = excluded.balance,
                    language = excluded.language,
                    zodiac_sign = excluded.zodiac_sign,
                    horoscope_enabled = excluded.horoscope_enabled,
                    joined_at = COALESCE(excluded.joined_at, users.joined_at),
                    referred_by = excluded.referred_by,
                    referred_at = excluded.referred_at,
                    referral_bonus_granted = excluded.referral_bonus_granted,
                    referral_bonus_granted_at = excluded.referral_bonus_granted_at,
                    referrals_count = excluded.referrals_count,
                    referral_rewards_total = excluded.referral_rewards_total,
                    last_daily_card_date = excluded.last_daily_card_date,
                    daily_card_lock_date = excluded.daily_card_lock_date,
                    daily_card_lock_at = excluded.daily_card_lock_at,
                    active_ai_lock = excluded.active_ai_lock,
                    active_ai_lock_at = excluded.active_ai_lock_at,
                    matrix_dob = excluded.matrix_dob,
                    matrix_last_own_req = excluded.matrix_last_own_req,
                    matrix_free_slots = excluded.matrix_free_slots,
                    last_horoscope_share_text = excluded.last_horoscope_share_text,
                    last_horoscope_share_date = excluded.last_horoscope_share_date,
                    last_monthly_card_reminder_month = excluded.last_monthly_card_reminder_month,
                    extra_json = excluded.extra_json
                """,
                (
                    user_id,
                    str(data.get("username") or ""),
                    str(data.get("first_name") or ""),
                    int(data.get("balance") or 0),
                    str(data.get("language") or "uk"),
                    str(data.get("zodiac_sign") or "all"),
                    1 if data.get("horoscope_enabled", True) is not False else 0,
                    _to_iso(data.get("joined_at")),
                    int(data["referred_by"]) if data.get("referred_by") is not None else None,
                    _to_iso(data.get("referred_at")),
                    1 if data.get("referral_bonus_granted") else 0,
                    _to_iso(data.get("referral_bonus_granted_at")),
                    int(data.get("referrals_count") or 0),
                    int(data.get("referral_rewards_total") or 0),
                    data.get("last_daily_card_date"),
                    data.get("daily_card_lock_date"),
                    _to_iso(data.get("daily_card_lock_at")),
                    data.get("active_ai_lock"),
                    _to_iso(data.get("active_ai_lock_at")),
                    data.get("matrix_dob"),
                    _to_iso(data.get("matrix_last_own_req")),
                    int(data["matrix_free_slots"]) if data.get("matrix_free_slots") is not None else 2,
                    data.get("last_horoscope_share_text"),
                    data.get("last_horoscope_share_date"),
                    data.get("last_monthly_card_reminder_month"),
                    json.dumps(extra, ensure_ascii=False),
                ),
            )
            users_count += 1

            history_snaps = list(
                fs_db.collection("users").document(snap.id).collection("chat_history").stream()
            )
            history_items = []
            for h_snap in history_snaps:
                h_data = h_snap.to_dict() or {}
                ts = _to_iso(h_data.get("timestamp")) or ""
                history_items.append((ts, str(h_data.get("role") or "user"), str(h_data.get("text") or "")))
            history_items.sort(key=lambda item: item[0])
            for ts, role, text in history_items:
                conn.execute(
                    "INSERT INTO chat_history (user_id, role, text, timestamp) VALUES (?, ?, ?, ?)",
                    (user_id, role, text, ts),
                )
                chat_count += 1

    sq_db.run_tx(_insert_users)

    print("Exporting daily_horoscopes and versions from Firestore...")
    horoscope_snaps = list(fs_db.collection("daily_horoscopes").stream())

    def _insert_horoscopes(conn):
        nonlocal horoscopes_count, versions_count
        for snap in horoscope_snaps:
            date_key = snap.id
            data = snap.to_dict() or {}
            payload = data.get("payload")
            payload_json = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else None
            conn.execute(
                """
                INSERT INTO daily_horoscopes (
                    date_key, source, payload_json, current_version_id, created_at,
                    generation_error, generation_attempt, generation_failed_at,
                    preview_sent_at, delivery_started_at, delivery_completed_at,
                    delivery_sent_count, delivery_error, delivery_failed_at,
                    selected_by_admin, selected_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date_key) DO UPDATE SET
                    source = excluded.source,
                    payload_json = excluded.payload_json,
                    current_version_id = excluded.current_version_id,
                    created_at = excluded.created_at,
                    generation_error = excluded.generation_error,
                    generation_attempt = excluded.generation_attempt,
                    generation_failed_at = excluded.generation_failed_at,
                    preview_sent_at = excluded.preview_sent_at,
                    delivery_started_at = excluded.delivery_started_at,
                    delivery_completed_at = excluded.delivery_completed_at,
                    delivery_sent_count = excluded.delivery_sent_count,
                    delivery_error = excluded.delivery_error,
                    delivery_failed_at = excluded.delivery_failed_at,
                    selected_by_admin = excluded.selected_by_admin,
                    selected_at = excluded.selected_at
                """,
                (
                    date_key,
                    str(data.get("source") or "gemini"),
                    payload_json,
                    data.get("current_version_id"),
                    _to_iso(data.get("created_at")),
                    data.get("generation_error"),
                    int(data["generation_attempt"]) if data.get("generation_attempt") is not None else None,
                    _to_iso(data.get("generation_failed_at")),
                    _to_iso(data.get("preview_sent_at")),
                    _to_iso(data.get("delivery_started_at")),
                    _to_iso(data.get("delivery_completed_at")),
                    int(data["delivery_sent_count"]) if data.get("delivery_sent_count") is not None else None,
                    data.get("delivery_error"),
                    _to_iso(data.get("delivery_failed_at")),
                    int(data["selected_by_admin"]) if data.get("selected_by_admin") is not None else None,
                    _to_iso(data.get("selected_at")),
                ),
            )
            horoscopes_count += 1

            for v_snap in fs_db.collection("daily_horoscopes").document(date_key).collection("versions").stream():
                v_data = v_snap.to_dict() or {}
                v_payload = v_data.get("payload")
                if not isinstance(v_payload, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO horoscope_versions (date_key, version_id, payload_json, source, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(date_key, version_id) DO UPDATE SET
                        payload_json = excluded.payload_json,
                        source = excluded.source,
                        created_at = excluded.created_at
                    """,
                    (
                        date_key,
                        v_snap.id,
                        json.dumps(v_payload, ensure_ascii=False),
                        str(v_data.get("source") or "gemini"),
                        _to_iso(v_data.get("created_at")),
                    ),
                )
                versions_count += 1

    sq_db.run_tx(_insert_horoscopes)

    print("Exporting bot_navigation from Firestore...")
    nav_snaps = list(fs_db.collection("bot_navigation").stream())

    def _insert_nav(conn):
        nonlocal nav_count
        for snap in nav_snaps:
            data = snap.to_dict() or {}
            msg_id = data.get("message_id")
            if msg_id is None:
                continue
            conn.execute(
                """
                INSERT INTO bot_navigation (nav_key, message_id, disposable)
                VALUES (?, ?, ?)
                ON CONFLICT(nav_key) DO UPDATE SET
                    message_id = excluded.message_id,
                    disposable = excluded.disposable
                """,
                (snap.id, int(msg_id), 1 if data.get("disposable") else 0),
            )
            nav_count += 1

    sq_db.run_tx(_insert_nav)
    sq_db.close()

    print(
        f"MIGRATION_COMPLETE db_path={os.path.abspath(settings.db_path)} "
        f"users={users_count} chat_history={chat_count} "
        f"horoscopes={horoscopes_count} versions={versions_count} bot_navigation={nav_count}"
    )


if __name__ == "__main__":
    asyncio.run(migrate())
