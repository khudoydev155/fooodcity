"""Persistent Aiogram FSM storage backed by PostgreSQL (with optional Redis override)."""

import json
import logging
from typing import Any, Dict, Optional

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from psycopg.types.json import Jsonb

from bot.config import config
from bot.database import db

logger = logging.getLogger(__name__)


def _encode_key(key: StorageKey) -> str:
    return ":".join(
        [
            str(key.bot_id),
            str(key.chat_id),
            str(key.user_id),
            str(key.thread_id or ""),
            str(key.business_connection_id or ""),
            str(key.destiny or "default"),
        ]
    )


class PostgresFSMStorage(BaseStorage):
    """Persists aiogram FSM state & wizard payloads in PostgreSQL (`aiogram_fsm_states`)."""

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        state_str = state.state if isinstance(state, State) else state
        s_key = _encode_key(key)
        await db._query(
            """
            INSERT INTO aiogram_fsm_states (storage_key, state, data, updated_at)
            VALUES (%s, %s, '{}'::jsonb, NOW())
            ON CONFLICT (storage_key) DO UPDATE SET
                state = EXCLUDED.state,
                updated_at = NOW()
            """,
            (s_key, state_str),
        )

    async def get_state(self, key: StorageKey) -> Optional[str]:
        rows = await db._query(
            "SELECT state FROM aiogram_fsm_states WHERE storage_key = %s LIMIT 1",
            (_encode_key(key),),
        )
        return rows[0]["state"] if rows else None

    async def set_data(self, key: StorageKey, data: Dict[str, Any]) -> None:
        clean_data = dict(data or {})
        s_key = _encode_key(key)
        await db._query(
            """
            INSERT INTO aiogram_fsm_states (storage_key, state, data, updated_at)
            VALUES (%s, NULL, %s, NOW())
            ON CONFLICT (storage_key) DO UPDATE SET
                data = EXCLUDED.data,
                updated_at = NOW()
            """,
            (s_key, Jsonb(clean_data)),
        )

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        rows = await db._query(
            "SELECT data FROM aiogram_fsm_states WHERE storage_key = %s LIMIT 1",
            (_encode_key(key),),
        )
        if not rows:
            return {}
        raw = rows[0].get("data")
        if isinstance(raw, dict):
            return dict(raw)
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                return dict(parsed) if isinstance(parsed, dict) else {}
            except Exception:
                return {}
        return {}

    async def close(self) -> None:
        return None


_ACTIVE_FSM_MODE = "memory"


def get_active_fsm_mode() -> str:
    return _ACTIVE_FSM_MODE


def build_fsm_storage() -> BaseStorage:
    global _ACTIVE_FSM_MODE
    redis_url = (getattr(config, "REDIS_URL", "") or "").strip()
    if redis_url:
        try:
            from aiogram.fsm.storage.redis import RedisStorage
            _ACTIVE_FSM_MODE = "redis"
            logger.info("FSM storage: using RedisStorage")
            return RedisStorage.from_url(redis_url)
        except Exception as exc:
            logger.warning("RedisStorage unavailable (%s); falling back to PostgreSQL FSM storage", exc)

    if db.is_configured:
        _ACTIVE_FSM_MODE = "postgres"
        logger.info("FSM storage: using PostgresFSMStorage")
        return PostgresFSMStorage()

    _ACTIVE_FSM_MODE = "memory"
    logger.warning("FSM storage: DB unconfigured, falling back to MemoryStorage")
    return MemoryStorage()
