import asyncio
import logging
import random
import re
import socket
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from cachetools import TTLCache
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from psycopg.types.json import Jsonb
from supabase import Client, create_client
from bot.config import config
from bot.utils.pricing import compute_order_totals

logger = logging.getLogger(__name__)

TASHKENT_TZ = timezone(timedelta(hours=5))
VALID_ORDER_STATUSES = {"new", "confirmed", "cooking", "delivering", "delivered", "cancelled"}
ORDER_STATUS_RANK = {"new": 1, "confirmed": 2, "cooking": 3, "delivering": 4, "delivered": 5}
VALID_PAYMENT_METHODS = {"cash", "click", "payme"}


def is_user_cash_restricted(user_row: dict | None) -> tuple[bool, int, str | None, str | None]:
    """
    Returns (restricted, cancelled_count, blocked_until_iso, reason) from a user row,
    respecting CASH_CANCEL_BLOCK_THRESHOLD and CASH_BLOCK_DURATION_HOURS expiry.
    """
    if not user_row:
        return False, 0, None, None
    cancelled_count = max(0, int(user_row.get("cash_cancelled_count") or 0))
    threshold = max(0, int(getattr(config, "CASH_CANCEL_BLOCK_THRESHOLD", 1) or 0))
    blocked_until_raw = user_row.get("cash_blocked_until")
    blocked_until_iso = str(blocked_until_raw) if blocked_until_raw else None
    reason = str(user_row.get("cash_restricted_reason") or "").strip() or None

    if blocked_until_iso:
        try:
            expiry = _parse_iso(blocked_until_iso)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) >= expiry:
                return False, 0, None, None
        except Exception:
            pass

    if bool(user_row.get("cash_payment_restricted")):
        return True, cancelled_count, blocked_until_iso, reason or "cash_order_cancelled"

    if threshold > 0 and cancelled_count >= threshold:
        return True, cancelled_count, blocked_until_iso, reason or "cash_order_cancelled"

    return False, cancelled_count, blocked_until_iso, reason

# Only opt into hardcoded Cloudflare IPv6 fallback when explicitly configured.
# Enabling it unconditionally breaks IPv4-only Docker/Railway containers.
if config.FORCE_SUPABASE_IPV6:
    _orig_getaddrinfo = socket.getaddrinfo

    def _supabase_ipv6_getaddrinfo(host, port, *args, **kwargs):
        if host and "supabase.co" in host:
            try:
                return [
                    (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:440b::ac40:911a", port, 0, 0)),
                    (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:4405::6812:2ae6", port, 0, 0)),
                ]
            except Exception:
                pass
        return _orig_getaddrinfo(host, port, *args, **kwargs)

    socket.getaddrinfo = _supabase_ipv6_getaddrinfo


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _resolve_date_range(start_date=None, end_date=None, *, log_prefix: str | None = None) -> tuple[datetime, datetime]:
    now = datetime.now(TASHKENT_TZ)
    default_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        start_dt = _parse_iso(start_date) if start_date else default_start
    except Exception:
        if log_prefix:
            logger.debug(f"{log_prefix}: invalid start_date={start_date!r}, using today")
        start_dt = default_start
    try:
        end_dt = _parse_iso(end_date) if end_date else now
    except Exception:
        if log_prefix:
            logger.debug(f"{log_prefix}: invalid end_date={end_date!r}, using now")
        end_dt = now
    return start_dt, end_dt


def _sanitize_search(raw: str) -> str:
    """Keep the legacy search normalization before building a parameterized LIKE query."""
    cleaned = re.sub(r"[,%*()\"'\\.;]+", " ", str(raw or ""))
    return " ".join(cleaned.split())[:80]


def _serialize_db_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: _serialize_db_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize_db_value(item) for item in value]
    return value


class DatabaseManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(DatabaseManager, cls).__new__(cls)
            cls._instance._init_db()
        return cls._instance

    def _init_db(self):
        workers = max(8, int(getattr(config, "DB_THREAD_WORKERS", 32) or 32))
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="postgres-db")
        self._pool = None
        self.storage_client: Client | None = None
        self._menu_cache: TTLCache = TTLCache(maxsize=2, ttl=30)
        self._categories_cache: TTLCache = TTLCache(maxsize=4, ttl=60)
        self._settings_cache: TTLCache = TTLCache(maxsize=2, ttl=30)
        self._promo_cache: TTLCache = TTLCache(maxsize=2, ttl=30)
        self._menu_lock = asyncio.Lock()
        self._categories_lock = asyncio.Lock()
        self._settings_lock = asyncio.Lock()
        self._promo_lock = asyncio.Lock()
        self._has_order_seq_function: bool | None = None

        if config.DATABASE_URL:
            self._pool = ConnectionPool(
                conninfo=config.DATABASE_URL,
                min_size=1,
                max_size=workers,
                max_idle=300,
                kwargs={
                    "row_factory": dict_row,
                    "connect_timeout": 10,
                    "prepare_threshold": 0,
                },
                open=False,
            )
            self._pool.open(wait=False)
        else:
            logger.error("PostgreSQL DATABASE_URL missing!")
        if config.SUPABASE_URL and config.SUPABASE_SERVICE_KEY:
            self.storage_client = create_client(config.SUPABASE_URL, config.SUPABASE_SERVICE_KEY)

    @property
    def is_configured(self) -> bool:
        return self._pool is not None

    def shutdown(self) -> None:
        if self._pool is not None:
            self._pool.close()
        if getattr(self, "_executor", None) is not None:
            self._executor.shutdown(wait=False)

    def invalidate_menu_cache(self) -> None:
        self._menu_cache.clear()
        self._categories_cache.clear()

    def invalidate_promo_cache(self) -> None:
        self._promo_cache.clear()

    def invalidate_settings_cache(self) -> None:
        self._settings_cache.clear()

    @staticmethod
    def _is_read_only_statement(statement) -> bool:
        try:
            text = statement.as_string(None) if hasattr(statement, "as_string") else str(statement)
        except Exception:
            return False
        s = " ".join(text.strip().lower().split())
        if not s.startswith("select "):
            return False
        mutating_tokens = (
            "for update",
            "insert ",
            "update ",
            "delete ",
            "_atomic(",
            "cancel_customer_order(",
            "cancel_order_admin(",
            "create_order",
            "expire_stale_pending_orders(",
            "settle_paid_order_benefits(",
            "award_order_loyalty",
            "soft_delete_menu_item(",
            "generate_daily_order_id(",
            "generate_product_code(",
        )
        return not any(tok in s for tok in mutating_tokens)

    async def _run_sync(self, func, *args, retry_transient: bool = True, **kwargs):
        """Runs synchronous PostgreSQL calls in a dedicated thread pool with async backoff."""
        loop = asyncio.get_running_loop()
        max_retries = 3 if retry_transient else 1
        for attempt in range(max_retries):
            try:
                return await loop.run_in_executor(self._executor, lambda: func(*args, **kwargs))
            except Exception as e:
                err_low = str(e).lower()
                is_transient = any(
                    marker in err_low
                    for marker in (
                        "name or service not known",
                        "connection",
                        "timed out",
                        "timeout",
                        "reset by peer",
                        "server disconnected",
                        "temporarily unavailable",
                    )
                )
                if retry_transient and is_transient and attempt < max_retries - 1:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                raise

    def _query_sync(self, statement, params: tuple | list = ()) -> list[dict]:
        if self._pool is None:
            raise RuntimeError("PostgreSQL DATABASE_URL is not configured")
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(statement, params)
                if not cur.description:
                    return []
                return [
                    {key: _serialize_db_value(value) for key, value in row.items()}
                    for row in cur.fetchall()
                ]

    async def _query(self, statement, params: tuple | list = ()) -> list[dict]:
        allow_retry = self._is_read_only_statement(statement)
        return await self._run_sync(self._query_sync, statement, params, retry_transient=allow_retry)

    async def _insert_row(self, table: str, data: dict) -> dict | None:
        columns = list(data)
        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
            sql.Identifier(table),
            sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(sql.Placeholder() for _ in columns),
        )
        values = [Jsonb(value) if isinstance(value, (dict, list)) else value for value in data.values()]
        rows = await self._query(statement, values)
        return rows[0] if rows else None

    async def _update_rows(self, table: str, data: dict, where: dict) -> list[dict]:
        set_clause = sql.SQL(", ").join(
            sql.SQL("{} = {}").format(sql.Identifier(column), sql.Placeholder())
            for column in data
        )
        where_clause = sql.SQL(" AND ").join(
            sql.SQL("{} = {}").format(sql.Identifier(column), sql.Placeholder())
            for column in where
        )
        statement = sql.SQL("UPDATE {} SET {} WHERE {} RETURNING *").format(
            sql.Identifier(table), set_clause, where_clause
        )
        values = [
            Jsonb(value) if isinstance(value, (dict, list)) else value
            for value in (*data.values(), *where.values())
        ]
        return await self._query(statement, values)

    # USERS
    async def get_or_create_user(self, tg_user):
        try:
            rows = await self._query(
                """
                INSERT INTO users (id, username, full_name, last_active)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    username = EXCLUDED.username,
                    full_name = EXCLUDED.full_name,
                    last_active = EXCLUDED.last_active
                RETURNING *
                """,
                (tg_user.id, tg_user.username, tg_user.full_name, _utc_now_iso()),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"DB Error upsert_user: {e}")
            return None

    async def get_user(self, user_id: int):
        try:
            rows = await self._query("SELECT * FROM users WHERE id = %s", (user_id,))
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_user({user_id}) failed: {e}")
            return None

    async def update_user_language(self, user_id: int, language: str) -> bool:
        if language not in ("uz", "ru", "en"):
            return False
        try:
            rows = await self._query(
                "UPDATE users SET language = %s, last_active = %s WHERE id = %s RETURNING id",
                (language, _utc_now_iso(), user_id),
            )
            return bool(rows)
        except Exception as e:
            logger.error(f"update_user_language({user_id}, {language}) failed: {e}")
            return False

    async def verify_user_phone(self, user_id: int, phone: str) -> bool:
        try:
            now = _utc_now_iso()
            rows = await self._query(
                "UPDATE users SET phone = %s, phone_verified_at = %s WHERE id = %s RETURNING id",
                (phone, now, user_id),
            )
            return bool(rows)
        except Exception as e:
            logger.error("Phone verification save failed for user %s: %s", user_id, e)
            return False

    async def save_unverified_user_phone(self, user_id: int, phone: str) -> bool:
        """Stores a checkout contact phone only if the user does not already have a verified phone."""
        try:
            rows = await self._query(
                """
                UPDATE users
                SET phone = %s
                WHERE id = %s AND (phone IS NULL OR phone = '' OR phone_verified_at IS NULL)
                RETURNING id
                """,
                (phone, user_id),
            )
            return bool(rows)
        except Exception as e:
            logger.error("Unverified phone save failed for user %s: %s", user_id, e)
            return False

    async def count_active_cash_orders(self, user_id: int) -> int:
        try:
            rows = await self._query(
                """
                SELECT COUNT(*)::INTEGER AS count
                FROM orders
                WHERE user_id = %s
                  AND LOWER(COALESCE(payment_method, 'cash')) = 'cash'
                  AND status IN ('new', 'confirmed', 'cooking', 'delivering')
                """,
                (int(user_id),),
            )
            return int(rows[0]["count"]) if rows else 0
        except Exception as e:
            logger.error("count_active_cash_orders(%s) failed: %s", user_id, e)
            return 0

    async def update_user_location(self, user_id: int, lat: float, lon: float, address: str):
        try:
            await self._query(
                """
                UPDATE users
                SET last_lat = %s, last_lon = %s, cached_address = %s, last_active = %s
                WHERE id = %s
                """,
                (lat, lon, address, _utc_now_iso(), user_id),
            )
        except Exception as e:
            logger.error(f"Error caching location: {e}")

    # MENU (with single-flight bounded TTL caching)
    async def get_public_menu(self):
        cached = self._menu_cache.get("public_menu")
        if cached is not None:
            return cached

        async with self._menu_lock:
            cached = self._menu_cache.get("public_menu")
            if cached is not None:
                return cached
            try:
                rows = await self._query(
                    """
                    SELECT m.id, m.category_id, m.name_uz, m.name_ru, m.name_en,
                           m.description_uz, m.description_ru, m.description_en,
                           m.price, m.image_url, m.image_thumb_url, m.image_blurhash,
                           m.emoji, m.badge, m.is_available, m.sort_order,
                           m.total_ordered, m.product_code,
                           CASE WHEN c.id IS NULL THEN NULL ELSE jsonb_build_object(
                               'id', c.id,
                               'name_uz', c.name_uz,
                               'name_ru', c.name_ru,
                               'name_en', c.name_en,
                               'emoji', c.emoji,
                               'sort_order', c.sort_order,
                               'is_active', c.is_active,
                               'is_deleted', c.is_deleted
                           ) END AS categories
                    FROM menu_items AS m
                    LEFT JOIN categories AS c ON c.id = m.category_id
                    WHERE m.is_available = TRUE AND m.is_deleted = FALSE
                    ORDER BY m.sort_order
                    """
                )
                filtered = []
                for item in rows:
                    cat = item.get("categories")
                    if cat and not cat.get("is_deleted") and cat.get("is_active"):
                        cat.pop("is_deleted", None)
                        cat.pop("is_active", None)
                        filtered.append(item)
                self._menu_cache["public_menu"] = filtered
                return filtered
            except Exception as e:
                logger.error(f"Error get_public_menu: {e}")
                raise

    async def get_menu_item(self, item_id: str):
        try:
            rows = await self._query(
                "SELECT * FROM menu_items WHERE id = %s AND is_deleted = FALSE",
                (item_id,),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"Error get_menu_item: {e}")
            return None

    async def get_menu_items_by_ids(self, item_ids: list[str], available_only: bool = True) -> dict[str, dict]:
        """Batch-fetches menu items in a single query to avoid N+1 checkout lookups."""
        unique_ids = list(dict.fromkeys(str(i) for i in item_ids if i))
        if not unique_ids:
            return {}
        try:
            sql = "SELECT * FROM menu_items WHERE id = ANY(%s::uuid[]) AND is_deleted = FALSE"
            if available_only:
                sql += " AND is_available = TRUE"
            rows = await self._query(sql, (unique_ids,))
            return {str(row["id"]): row for row in rows if row.get("id")}
        except Exception as e:
            logger.error(f"Error get_menu_items_by_ids: {e}")
            return {}

    async def validate_and_prepare_items(self, raw_items: list) -> tuple[list[dict], int, str | None]:
        """Validates cart items strictly against DB prices, availability, and integer quantities."""
        if not isinstance(raw_items, list) or len(raw_items) == 0:
            return [], 0, "Savat bo'sh bo'lishi mumkin emas"
        if len(raw_items) > 100:
            return [], 0, "Bir buyurtmada mahsulot turlari juda ko'p"

        qty_by_id: dict[str, int] = {}
        ordered_ids: list[str] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                return [], 0, "Buyurtma tarkibi noto'g'ri"
            item_id = str(entry.get("id") or "").strip()
            if not item_id:
                return [], 0, "Mahsulot identifikatori topilmadi"
            raw_qty = entry.get("qty")
            if isinstance(raw_qty, bool) or raw_qty is None:
                return [], 0, "Mahsulot miqdori noto'g'ri"
            try:
                qty_float = float(raw_qty)
            except (TypeError, ValueError):
                return [], 0, "Mahsulot miqdori son bo'lishi kerak"
            if not qty_float.is_integer():
                return [], 0, "Mahsulot miqdori butun son bo'lishi kerak"
            qty = int(qty_float)
            if qty < 1 or qty > 100:
                return [], 0, "Mahsulot miqdori 1 dan 100 gacha bo'lishi kerak"

            if item_id not in qty_by_id:
                ordered_ids.append(item_id)
                qty_by_id[item_id] = qty
            else:
                new_qty = qty_by_id[item_id] + qty
                if new_qty > 100:
                    return [], 0, "Mahsulot miqdori 100 dan oshmasligi kerak"
                qty_by_id[item_id] = new_qty

        db_items = await self.get_menu_items_by_ids(ordered_ids, available_only=True)
        validated_items: list[dict] = []
        calculated_subtotal = 0

        for item_id in ordered_ids:
            db_item = db_items.get(item_id)
            if not db_item:
                return [], 0, "Tanlangan mahsulotlardan biri topilmadi yoki hozircha mavjud emas"
            actual_price = int(float(db_item["price"]))
            if actual_price < 0:
                return [], 0, "Mahsulot narxi noto'g'ri"
            qty = qty_by_id[item_id]
            validated_items.append({
                "id": item_id,
                "qty": qty,
                "price": actual_price,
                "name_uz": db_item.get("name_uz"),
                "name_ru": db_item.get("name_ru"),
                "name_en": db_item.get("name_en"),
                "emoji": db_item.get("emoji"),
            })
            calculated_subtotal += actual_price * qty

        return validated_items, calculated_subtotal, None

    # PROMOTIONS (cached)
    async def get_public_promotions(self) -> list[dict]:
        cached = self._promo_cache.get("public_promos")
        if cached is not None:
            return cached

        async with self._promo_lock:
            cached = self._promo_cache.get("public_promos")
            if cached is not None:
                return cached
            fields = (
                "id,kind,title_uz,title_ru,title_en,subtitle_uz,subtitle_ru,subtitle_en,"
                "image_url,link_url,sort_order,is_active,created_at,updated_at"
            )
            rows = await self._query(
                f"SELECT {fields} FROM promotional_content WHERE is_active = TRUE ORDER BY sort_order"
            )
            data = rows or []
            self._promo_cache["public_promos"] = data
            return data

    # SYSTEM SETTINGS (cached)
    async def get_system_settings(self) -> dict:
        cached = self._settings_cache.get("system_settings")
        if cached is not None:
            return cached

        async with self._settings_lock:
            cached = self._settings_cache.get("system_settings")
            if cached is not None:
                return cached
            try:
                rows = await self._query(
                    "SELECT * FROM system_settings WHERE id = %s LIMIT 1",
                    ("foodcity_bot",),
                )
                data = rows[0] if rows else {}
                self._settings_cache["system_settings"] = data
                return data
            except Exception as e:
                logger.warning(f"get_system_settings failed: {e}")
                return {}

    async def _next_daily_order_id(self, day_key: str) -> str | None:
        if self._has_order_seq_function is False:
            return None
        try:
            rows = await self._query("SELECT generate_daily_order_id(%s) AS order_id", (day_key,))
            order_id = rows[0]["order_id"] if rows else None
            if isinstance(order_id, str) and order_id:
                self._has_order_seq_function = True
                return order_id
        except Exception as e:
            err_str = str(e).lower()
            if "could not find the function" in err_str or "pgrst202" in err_str or "42883" in err_str:
                self._has_order_seq_function = False
                logger.info("generate_daily_order_id function not found; using fallback sequential generator")
            else:
                logger.warning(f"generate_daily_order_id function failed: {e}")
        return None

    async def _next_daily_order_id_fallback(self, day_key: str, bump: int = 0) -> str:
        rows = await self._query(
            "SELECT id FROM orders WHERE id LIKE %s ORDER BY id DESC LIMIT 1",
            (f"{day_key}-%",),
        )
        max_num = 0
        if rows:
            top_id = str(rows[0].get("id") or "")
            if "-" in top_id:
                try:
                    max_num = int(top_id.rsplit("-", 1)[1])
                except ValueError:
                    max_num = 0
        next_num = max_num + 1 + bump
        return f"{day_key}-{next_num:03d}"

    # ORDERS
    async def create_order(
        self,
        user_id: int,
        payload: dict,
        prevalidated_items: list[dict] | None = None,
        prevalidated_subtotal: int | None = None,
        order_source: str = "telegram",
        customer_name: str | None = None,
        customer_phone: str | None = None,
    ) -> dict | None:
        """
        Creates an order using the atomic PostgreSQL function `create_order_atomic`.
        Enforces positive quantities, valid availability, non-negative totals,
        and 30% loyalty cap, and avoids concurrent order_id collisions.
        """
        try:
            # 1. Price Validation & Item Preparation (reuses prevalidated batch when provided)
            if prevalidated_items is not None and prevalidated_subtotal is not None:
                validated_items = prevalidated_items
                calculated_subtotal = int(prevalidated_subtotal)
            else:
                validated_items, calculated_subtotal, err = await self.validate_and_prepare_items(
                    payload.get("items", [])
                )
                if err:
                    logger.warning("create_order rejected invalid items for user %s: %s", user_id, err)
                    return {"_error": err}

            if not validated_items or calculated_subtotal < 0:
                return {"_error": "Buyurtma tarkibi noto'g'ri"}

            # 2. Validate Delivery Fee, Discount, Loyalty Points (strict invariants)
            try:
                delivery_fee = max(0, int(float(payload.get("delivery_fee", 0) or 0)))
                discount = max(0, int(float(payload.get("discount", 0) or 0)))
                raw_points_used = int(float(payload.get("loyalty_points_used", 0) or 0))
            except (TypeError, ValueError, OverflowError):
                return {"_error": "To'lov qiymatlari noto'g'ri"}

            if raw_points_used < 0:
                return {"_error": "Ball qiymati manfiy bo'lishi mumkin emas"}

            discount = min(discount, calculated_subtotal)
            _, points_used_uzs, points_earned, final_total = compute_order_totals(
                subtotal=calculated_subtotal,
                delivery_fee=delivery_fee,
                discount=discount,
                requested_points_uzs=raw_points_used,
            )

            payment_method = str(payload.get("payment_method") or "cash").lower().strip()
            if payment_method not in VALID_PAYMENT_METHODS:
                payment_method = "cash"

            # Sanitize location dict if present
            raw_loc = payload.get("location")
            clean_location = {}
            if isinstance(raw_loc, dict) and raw_loc.get("lat") is not None and raw_loc.get("lon") is not None:
                try:
                    lat = float(raw_loc["lat"])
                    lon = float(raw_loc["lon"])
                    if -90 <= lat <= 90 and -180 <= lon <= 180:
                        clean_location = {"lat": lat, "lon": lon}
                except (TypeError, ValueError):
                    clean_location = {}

            today_str = datetime.now(TASHKENT_TZ).strftime("%y%m%d")

            # 3. Atomic transaction in PostgreSQL
            max_attempts = 10
            last_error = None
            for attempt in range(max_attempts):
                if self._has_order_seq_function is True:
                    # The function generates the ID inside the transaction.
                    order_id = f"AUTO:{today_str}"
                else:
                    order_id = await self._next_daily_order_id(today_str)
                    if not order_id:
                        order_id = await self._next_daily_order_id_fallback(
                            today_str,
                            bump=(attempt + random.randint(0, attempt)) if attempt > 0 else 0,
                        )

                point_value = max(1, int(getattr(config, "LOYALTY_POINTS_VALUE", 10) or 10))
                cash_threshold = max(0, int(getattr(config, "CASH_CANCEL_BLOCK_THRESHOLD", 1) or 0))
                rpc_params = (
                    str(order_id),
                    int(user_id),
                    Jsonb(validated_items),
                    calculated_subtotal,
                    delivery_fee,
                    discount,
                    int(final_total),
                    str(payload.get("delivery_address", "") or "")[:300],
                    Jsonb(clean_location),
                    str(payload.get("note", "") or "")[:500],
                    str(payload.get("coupon_code", "") or "")[:64],
                    points_used_uzs,
                    points_earned,
                    str(payload.get("language", "uz") or "uz")[:5],
                    payment_method,
                    "web" if order_source == "web" else "telegram",
                    str(customer_name or "").strip()[:120] or None,
                    str(customer_phone or "").strip()[:32] or None,
                    point_value,
                    cash_threshold,
                )

                try:
                    result_rows = await self._query(
                        "SELECT create_order_atomic(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) AS result",
                        rpc_params,
                    )
                    outcome = result_rows[0]["result"] if result_rows else None
                except Exception as e:
                    err_str = str(e).lower()
                    is_id_collision = "duplicate" in err_str or "23505" in err_str or "already exists" in err_str
                    if is_id_collision and attempt < max_attempts - 1:
                        last_error = str(e)
                        await asyncio.sleep(0.02 * (attempt + 1))
                        continue
                    raise

                if outcome and outcome.get("success"):
                    final_id = outcome.get("order_id") or order_id
                    return {
                        "id": final_id,
                        "total": final_total,
                        "subtotal": calculated_subtotal,
                        "discount": discount,
                        "delivery_fee": delivery_fee,
                        "points_earned": points_earned,
                        "payment_method": payment_method,
                        **outcome,
                    }

                err_msg = (outcome or {}).get("error", "") if outcome else "noma'lum xato"
                err_code = (outcome or {}).get("code") if isinstance(outcome, dict) else None
                is_id_collision = any(s in err_msg.lower() for s in ("duplicate", "unique constraint", "orders_pkey"))
                if is_id_collision and attempt < max_attempts - 1:
                    last_error = err_msg
                    await asyncio.sleep(0.02 * (attempt + 1))
                    continue

                if err_msg:
                    logger.warning(f"create_order: PostgreSQL function failed: {err_msg}")
                err_result = {"_error": err_msg or "Buyurtmani saqlab bo'lmadi"}
                if err_code:
                    err_result["_code"] = err_code
                return err_result

            logger.error(f"create_order: {max_attempts} urinishdan keyin ham ID to'qnashuvi hal bo'lmadi: {last_error}")
            return {"_error": "Server band, iltimos qayta urinib ko'ring"}

        except Exception as e:
            logger.error(f"Atomic Transaction Error: {e}")
            return None

    async def get_admin_stats(self, start_date=None, end_date=None):
        try:
            start_dt, end_dt = _resolve_date_range(start_date, end_date, log_prefix="get_admin_stats")

            diff = end_dt - start_dt
            prior_start_dt = start_dt - diff
            prior_end_dt = start_dt

            curr_rows, users, prior_rows = await asyncio.gather(
                self._query(
                    """
                    SELECT
                        COUNT(*)::INTEGER AS total_orders,
                        COUNT(*) FILTER (WHERE status IN ('new', 'confirmed', 'cooking', 'delivering'))::INTEGER AS active_orders,
                        COUNT(*) FILTER (WHERE status = 'delivered')::INTEGER AS delivered_orders,
                        COUNT(*) FILTER (WHERE status = 'cancelled')::INTEGER AS cancelled_orders,
                        COUNT(*) FILTER (WHERE status <> 'cancelled' AND payment_status = 'paid')::INTEGER AS paid_orders,
                        COALESCE(SUM(total) FILTER (WHERE status <> 'cancelled' AND payment_status = 'paid'), 0)::BIGINT AS revenue,
                        COUNT(*) FILTER (WHERE status <> 'cancelled' AND payment_status <> 'paid')::INTEGER AS pending_payment_orders,
                        COALESCE(SUM(total) FILTER (WHERE status <> 'cancelled' AND payment_status <> 'paid'), 0)::BIGINT AS pending_payment_amount,
                        COUNT(DISTINCT user_id) FILTER (WHERE status <> 'cancelled' AND user_id IS NOT NULL)::INTEGER AS unique_customers
                    FROM orders
                    WHERE created_at >= %s AND created_at <= %s
                    """,
                    (start_dt.isoformat(), end_dt.isoformat()),
                ),
                self._query("SELECT COUNT(*) AS count FROM users"),
                self._query(
                    """
                    SELECT
                        COUNT(*)::INTEGER AS total_orders,
                        COALESCE(SUM(total) FILTER (WHERE status <> 'cancelled' AND payment_status = 'paid'), 0)::BIGINT AS revenue
                    FROM orders
                    WHERE created_at >= %s AND created_at < %s
                    """,
                    (prior_start_dt.isoformat(), prior_end_dt.isoformat()),
                ),
            )

            curr = curr_rows[0] if curr_rows else {}
            prior = prior_rows[0] if prior_rows else {}

            curr_count = int(curr.get("total_orders") or 0)
            curr_rev = int(curr.get("revenue") or 0)
            paid_order_count = int(curr.get("paid_orders") or 0)
            delivered_count = int(curr.get("delivered_orders") or 0)
            cancelled_count = int(curr.get("cancelled_orders") or 0)
            prior_count = int(prior.get("total_orders") or 0)
            prior_rev = int(prior.get("revenue") or 0)

            def calc_diff(c, p):
                if p == 0:
                    return 100 if c > 0 else 0
                return round(((c - p) / p) * 100)

            today = {
                "orders": curr_count,
                "orders_diff": calc_diff(curr_count, prior_count),
                "revenue": curr_rev,
                "revenue_diff": calc_diff(curr_rev, prior_rev),
                "average_order_value": round(curr_rev / paid_order_count) if paid_order_count else 0,
                "active_orders": int(curr.get("active_orders") or 0),
                "delivered_orders": delivered_count,
                "cancelled_orders": cancelled_count,
                "paid_orders": paid_order_count,
                "pending_payment_orders": int(curr.get("pending_payment_orders") or 0),
                "pending_payment_amount": int(curr.get("pending_payment_amount") or 0),
                "unique_customers": int(curr.get("unique_customers") or 0),
                "cancellation_rate": round(cancelled_count / curr_count * 100) if curr_count else 0,
                "delivery_rate": round(delivered_count / curr_count * 100) if curr_count else 0,
            }
            return {
                "today": today,
                "total_users": int(users[0]["count"]) if users else 0,
                "today_count": curr_count,
                "today_count_diff": calc_diff(curr_count, prior_count),
                "today_revenue": curr_rev,
                "today_revenue_diff": calc_diff(curr_rev, prior_rev),
                "top_items": [],
            }
        except Exception as e:
            logger.exception("Error get_admin_stats: %s", e)
            raise

    async def get_admin_role(self, user_id: int):
        if user_id in config.SUPERADMIN_IDS:
            return "superadmin"
        try:
            rows = await self._query("SELECT role FROM admins WHERE user_id = %s", (user_id,))
            return rows[0]["role"] if rows else None
        except Exception as e:
            logger.error(f"get_admin_role({user_id}) failed: {e}")
            return None

    async def get_user_orders(self, user_id: int, limit: int = 10, *, raise_on_error: bool = False) -> list:
        try:
            return await self._query(
                "SELECT * FROM orders WHERE user_id = %s ORDER BY created_at DESC LIMIT %s",
                (user_id, max(1, int(limit))),
            )
        except Exception as e:
            logger.error(f"get_user_orders({user_id}) failed: {e}")
            if raise_on_error:
                raise
            return []

    # ADMIN: ORDERS
    async def get_admin_orders(self, status=None, search=None, limit=20, offset=0, start_date=None, end_date=None):
        try:
            limit = max(1, min(int(limit), 1000))
            offset = max(0, int(offset))

            async def enrich_orders(orders):
                courier_ids = {
                    order.get("courier_id")
                    for order in orders
                    if order.get("courier_id") is not None
                }
                if not courier_ids:
                    return orders
                courier_rows = await self._query(
                    "SELECT id, full_name, username FROM users WHERE id = ANY(%s::bigint[])",
                    (list(courier_ids),),
                )
                couriers = {user["id"]: user for user in courier_rows}
                for order in orders:
                    order["courier"] = couriers.get(order.get("courier_id"))
                return orders

            conditions = []
            params: list = []
            if status:
                if isinstance(status, list):
                    conditions.append("o.status = ANY(%s)")
                    params.append(status)
                else:
                    conditions.append("o.status = %s")
                    params.append(status)
            if start_date:
                conditions.append("o.created_at >= %s")
                params.append(start_date)
            if end_date:
                conditions.append("o.created_at <= %s")
                params.append(end_date)
            safe_search = _sanitize_search(search) if search else ""
            if safe_search:
                conditions.append(
                    "(o.id ILIKE %s OR u.full_name ILIKE %s OR u.username ILIKE %s OR u.phone ILIKE %s OR o.customer_name ILIKE %s OR o.customer_phone ILIKE %s)"
                )
                pattern = f"%{safe_search}%"
                params.extend([pattern] * 6)
            where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            sql = f"""
                SELECT o.*,
                       CASE WHEN u.id IS NULL THEN NULL ELSE jsonb_build_object(
                           'full_name', u.full_name, 'username', u.username, 'phone', u.phone
                       ) END AS users
                FROM orders AS o
                LEFT JOIN users AS u ON u.id = o.user_id
                {where_clause}
                ORDER BY o.created_at DESC
                LIMIT %s OFFSET %s
            """
            params.extend((limit, offset))
            return await enrich_orders(await self._query(sql, params))
        except Exception as e:
            logger.exception("Error get_admin_orders: %s", e)
            raise

    async def get_admin_order_counts(self, search=None, start_date=None, end_date=None) -> dict:
        conditions = []
        params: list = []
        if start_date:
            conditions.append("o.created_at >= %s")
            params.append(start_date)
        if end_date:
            conditions.append("o.created_at <= %s")
            params.append(end_date)
        safe_search = _sanitize_search(search) if search else ""
        if safe_search:
            conditions.append(
                "(o.id ILIKE %s OR u.full_name ILIKE %s OR u.username ILIKE %s OR u.phone ILIKE %s OR o.customer_name ILIKE %s OR o.customer_phone ILIKE %s)"
            )
            pattern = f"%{safe_search}%"
            params.extend([pattern] * 6)
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = await self._query(
            f"""
            SELECT o.status, COUNT(*)::INTEGER AS count
            FROM orders AS o
            LEFT JOIN users AS u ON u.id = o.user_id
            {where_clause}
            GROUP BY o.status
            """,
            params,
        )
        by_status: dict[str, int] = {}
        total = 0
        for r in rows:
            st = str(r.get("status") or "")
            cnt = int(r.get("count") or 0)
            if st:
                by_status[st] = cnt
                total += cnt
        return {"total": total, "by_status": by_status}

    async def get_admin_analytics(self, start_date=None, end_date=None):
        """Returns SQL-aggregated analytics for Chart.js aligned to Asia/Tashkent."""
        try:
            start_dt, end_dt = _resolve_date_range(start_date, end_date)

            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=TASHKENT_TZ)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=TASHKENT_TZ)
            target_tz = start_dt.tzinfo

            if end_dt < start_dt:
                start_dt, end_dt = end_dt, start_dt

            diff_seconds = (end_dt - start_dt).total_seconds()
            hourly = diff_seconds <= 24 * 60 * 60

            rev_sql = (
                """
                SELECT
                    DATE_TRUNC('hour', created_at AT TIME ZONE 'Asia/Tashkent') AS bucket,
                    COALESCE(SUM(total), 0)::BIGINT AS revenue
                FROM orders
                WHERE created_at >= %s AND created_at <= %s
                  AND status <> 'cancelled' AND payment_status = 'paid'
                GROUP BY bucket
                ORDER BY bucket
                """
                if hourly
                else """
                SELECT
                    TO_CHAR(created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD') AS day_key,
                    COALESCE(SUM(total), 0)::BIGINT AS revenue
                FROM orders
                WHERE created_at >= %s AND created_at <= %s
                  AND status <> 'cancelled' AND payment_status = 'paid'
                GROUP BY day_key
                ORDER BY day_key
                """
            )

            rev_rows, top_rows, users_all_res, users_returning_res = await asyncio.gather(
                self._query(rev_sql, (start_dt.isoformat(), end_dt.isoformat())),
                self._query(
                    """
                    SELECT
                        COALESCE(elem->>'name_uz', elem->>'name_ru', elem->>'name_en', elem->>'id', 'Taom') AS item_name,
                        SUM(GREATEST(1, COALESCE(NULLIF(elem->>'qty', '')::INTEGER, 1)))::INTEGER AS qty_sum
                    FROM orders, LATERAL jsonb_array_elements(COALESCE(items, '[]'::jsonb)) AS elem
                    WHERE created_at >= %s AND created_at <= %s AND status <> 'cancelled'
                    GROUP BY item_name
                    ORDER BY qty_sum DESC
                    LIMIT 5
                    """,
                    (start_dt.isoformat(), end_dt.isoformat()),
                ),
                self._query("SELECT COUNT(*) AS count FROM users"),
                self._query("SELECT COUNT(*) AS count FROM users WHERE total_orders > 1"),
            )

            if hourly:
                bucket_totals: dict[tuple[int, int, int, int], int] = {}
                for row in rev_rows:
                    b = row.get("bucket")
                    if not b:
                        continue
                    dt_val = _parse_iso(b) if isinstance(b, str) else b
                    if dt_val.tzinfo is not None:
                        dt_val = dt_val.astimezone(target_tz)
                    key = (dt_val.year, dt_val.month, dt_val.day, dt_val.hour)
                    bucket_totals[key] = bucket_totals.get(key, 0) + int(row.get("revenue") or 0)

                buckets: list[datetime] = []
                current = start_dt.replace(minute=0, second=0, microsecond=0)
                end_hour = end_dt.replace(minute=0, second=0, microsecond=0)
                while current <= end_hour:
                    buckets.append(current)
                    current += timedelta(hours=1)

                spans_days = start_dt.date() != end_dt.date()
                fmt = "%d.%m %H:00" if spans_days else "%H:00"
                chart_revenue = {
                    "labels": [h.strftime(fmt) for h in buckets],
                    "data": [bucket_totals.get((h.year, h.month, h.day, h.hour), 0) for h in buckets],
                }
            else:
                day_totals = {str(r["day_key"]): int(r.get("revenue") or 0) for r in rev_rows}
                labels: list[str] = []
                values: list[int] = []
                cur_day = start_dt.date()
                end_day = end_dt.date()
                if (end_day - cur_day).days <= 93:
                    while cur_day <= end_day:
                        dk = cur_day.strftime("%Y-%m-%d")
                        labels.append(dk)
                        values.append(day_totals.get(dk, 0))
                        cur_day += timedelta(days=1)
                else:
                    labels = [str(r["day_key"]) for r in rev_rows]
                    values = [int(r.get("revenue") or 0) for r in rev_rows]
                chart_revenue = {
                    "labels": labels,
                    "data": values,
                }

            chart_top_items = {
                "labels": [str(r["item_name"]) for r in top_rows],
                "data": [int(r.get("qty_sum") or 0) for r in top_rows],
            }

            total_users = int(users_all_res[0]["count"]) if users_all_res else 0
            returning_users = int(users_returning_res[0]["count"]) if users_returning_res else 0
            returning_percent = round((returning_users / total_users) * 100) if total_users > 0 else 0

            return {
                "revenue_chart": chart_revenue,
                "top_items_chart": chart_top_items,
                "returning_percent": returning_percent,
            }
        except Exception as e:
            logger.exception("Analytics Error: %s", e)
            raise

    async def update_order_status(self, order_id: str, status: str, *, penalize_cash: bool = False) -> bool:
        if status not in VALID_ORDER_STATUSES:
            logger.warning(f"Invalid order status rejected: {status!r}")
            return False
        try:
            order = await self.get_order_by_id(order_id)
            if not order:
                return False

            current_status = str(order.get("status") or "")
            if current_status in ("delivered", "cancelled"):
                return current_status == status

            if status == "cancelled":
                threshold = max(0, int(getattr(config, "CASH_CANCEL_BLOCK_THRESHOLD", 1) or 0))
                block_hours = max(0, int(getattr(config, "CASH_BLOCK_DURATION_HOURS", 0) or 0))
                try:
                    result = await self._query(
                        "SELECT cancel_order_admin(%s, %s, %s, %s) AS result",
                        (order["id"], bool(penalize_cash), threshold, block_hours),
                    )
                    outcome = result[0]["result"] if result and isinstance(result[0]["result"], dict) else {}
                    if outcome.get("success"):
                        return True
                    if outcome.get("error") in ("not_found", "already_delivered"):
                        return False
                except Exception as rpc_err:
                    err_str = str(rpc_err).lower()
                    if all(marker not in err_str for marker in ("could not find the function", "pgrst202", "42883")):
                        logger.warning(f"cancel_order_admin function failed ({order_id}): {rpc_err}")

            # Enforce strict forward-only transition atomically
            if current_status != status:
                curr_rank = ORDER_STATUS_RANK.get(current_status, 99)
                new_rank = ORDER_STATUS_RANK.get(status, 99)
                if status != "cancelled" and new_rank < curr_rank:
                    return False

            try:
                result = await self._query(
                    "SELECT transition_order_status_atomic(%s, %s, 'admin', 0) AS result",
                    (order["id"], status),
                )
                outcome = result[0]["result"] if result and isinstance(result[0]["result"], dict) else {}
                if outcome.get("success"):
                    return True
                if outcome.get("error") in ("not_found", "terminal_status", "backward_transition", "invalid_status"):
                    return False
            except Exception as rpc_err:
                err_str = str(rpc_err).lower()
                if all(marker not in err_str for marker in ("could not find the function", "pgrst202", "42883")):
                    logger.warning(f"transition_order_status_atomic failed ({order_id}): {rpc_err}")

            updates: dict = {"status": status}
            if (
                status == "delivered"
                and str(order.get("payment_method") or "cash").lower() == "cash"
                and order.get("payment_status") != "paid"
            ):
                updates["payment_status"] = "paid"
                updates["payment_confirmed_at"] = _utc_now_iso()

            return bool(await self._update_rows("orders", updates, {"id": order["id"], "status": current_status}))
        except Exception as e:
            logger.error(f"update_order_status({order_id}, {status}) failed: {e}")
            return False

    async def cancel_customer_order(self, order_id: str, user_id: int) -> dict:
        threshold = max(0, int(getattr(config, "CASH_CANCEL_BLOCK_THRESHOLD", 1) or 0))
        block_hours = max(0, int(getattr(config, "CASH_BLOCK_DURATION_HOURS", 0) or 0))
        try:
            result = await self._query(
                "SELECT cancel_customer_order(%s, %s, %s, %s) AS result",
                (order_id, int(user_id), threshold, block_hours),
            )
            outcome = result[0]["result"] if result and isinstance(result[0]["result"], dict) else {}
            if outcome:
                return outcome
        except Exception as rpc_err:
            err_str = str(rpc_err).lower()
            if any(marker in err_str for marker in ("could not find the function", "pgrst202", "42883")):
                fallback = await self._query(
                    "SELECT cancel_customer_order(%s, %s) AS result",
                    (order_id, int(user_id)),
                )
                return fallback[0]["result"] if fallback and isinstance(fallback[0]["result"], dict) else {}
            raise
        return {}

    async def update_order_rating_detailed(self, order_id: str, user_id: int, rating: int) -> tuple[bool, str]:
        if rating < 1 or rating > 5:
            return False, "invalid_rating"
        clean_id = str(order_id or "").replace("%23", "").lstrip("#")
        if not clean_id:
            return False, "not_found"
        candidates = [clean_id, f"#{clean_id}"]
        try:
            updated = await self._query(
                """
                UPDATE orders
                SET rating = %s, updated_at = %s
                WHERE id = ANY(%s)
                  AND user_id = %s
                  AND status = 'delivered'
                  AND rating IS NULL
                RETURNING id
                """,
                (int(rating), _utc_now_iso(), candidates, int(user_id)),
            )
            if updated:
                return True, ""

            rows = await self._query(
                "SELECT id, status, rating FROM orders WHERE id = ANY(%s) AND user_id = %s LIMIT 1",
                (candidates, int(user_id)),
            )
            if not rows:
                return False, "not_found"
            if rows[0].get("rating") is not None:
                return False, "already_rated"
            if rows[0].get("status") != "delivered":
                return False, "not_delivered"
            return False, "not_found"
        except Exception as e:
            logger.error(f"update_order_rating_detailed({order_id}, {user_id}) failed: {e}")
            return False, "error"

    async def update_order_rating(self, order_id: str, user_id: int, rating: int) -> bool:
        ok, _ = await self.update_order_rating_detailed(order_id, user_id, rating)
        return ok

    # ADMIN: MENU
    async def get_all_menu(self, *, raise_on_error: bool = False):
        try:
            return await self._query(
                "SELECT * FROM menu_items WHERE is_deleted = FALSE ORDER BY sort_order"
            )
        except Exception as e:
            logger.error(f"get_all_menu() failed: {e}")
            if raise_on_error:
                raise
            return []

    def _build_menu_item_row(self, data: dict, created_by: int = 0, item_id: str | None = None) -> dict:
        name_uz = data.get("name_uz") or data.get("name", "")
        return {
            "id": item_id or data.get("id") or str(uuid.uuid4()),
            "category_id": data.get("category_id"),
            "name_uz": name_uz,
            "name_ru": data.get("name_ru") or name_uz,
            "name_en": data.get("name_en") or name_uz,
            "description_uz": data.get("description_uz") or data.get("description", ""),
            "description_ru": data.get("description_ru") or data.get("description", ""),
            "description_en": data.get("description_en") or data.get("description", ""),
            "price": int(data.get("price", 0)),
            "image_url": data.get("image_url"),
            "image_thumb_url": data.get("image_thumb_url") or data.get("image_url"),
            "emoji": data.get("emoji", "🍽"),
            "badge": data.get("badge", ""),
            "is_available": data.get("is_available", True),
            "sort_order": int(data.get("sort_order", 99)),
            "created_by": created_by,
        }

    async def add_menu_item_detailed(self, data: dict, created_by: int = 0) -> tuple[dict | None, str | None, int]:
        try:
            row = self._build_menu_item_row(data, created_by=created_by)
            category_id = str(row.get("category_id") or "").strip()
            if not category_id:
                return None, "Kategoriya tanlanishi shart", 400
            try:
                uuid.UUID(category_id)
            except (ValueError, TypeError):
                return None, "Kategoriya ID formati noto'g'ri", 400
            category = await self.get_category(category_id)
            if not category:
                return None, "Kategoriya topilmadi", 404
            if not row.get("product_code"):
                cat_code = category.get("category_code", "GEN")
                row["product_code"] = await self.generate_product_code(cat_code)
            inserted = await self._insert_row("menu_items", row)
            self.invalidate_menu_cache()
            if not inserted:
                return None, "Mahsulotni yaratib bo'lmadi", 500
            return inserted, None, 200
        except Exception as e:
            err_s = str(e).lower()
            if "22p02" in err_s or "invalid input syntax" in err_s:
                return None, "Noto'g'ri maydon formati", 400
            if "23503" in err_s or "foreign key" in err_s:
                return None, "Bog'liq kategoriya topilmadi", 404
            logger.error(f"Error add_menu_item: {e}")
            return None, "Failed to create item", 500

    async def add_menu_item(self, data: dict, created_by: int = 0):
        item, _, _ = await self.add_menu_item_detailed(data, created_by=created_by)
        return item

    async def create_menu_item(self, data: dict, created_by: int = 0):
        return await self.add_menu_item(data, created_by=created_by)

    async def update_menu_item(self, item_id: str, data: dict):
        try:
            allowed_keys = {
                "category_id", "name_uz", "name_ru", "name_en",
                "description_uz", "description_ru", "description_en",
                "price", "image_url", "image_thumb_url", "emoji",
                "badge", "is_available", "sort_order",
            }
            safe_data = {k: v for k, v in data.items() if k in allowed_keys}
            if "image_url" in safe_data and "image_thumb_url" not in safe_data:
                safe_data["image_thumb_url"] = safe_data["image_url"]
            if not safe_data:
                return None
            existing = await self.get_menu_item(item_id)
            if not existing:
                return None
            rows = await self._update_rows(
                "menu_items", safe_data, {"id": item_id, "is_deleted": False}
            )
            if rows and "image_url" in safe_data and safe_data["image_url"] != existing.get("image_url"):
                await self.archive_active_images(item_id)
            self.invalidate_menu_cache()
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"Error update_menu_item: {e}")
            return None

    async def delete_menu_item(self, item_id: str):
        try:
            active_imgs = await self._query(
                "SELECT id, storage_path, thumb_path, image_url, thumb_url FROM menu_item_images WHERE menu_item_id = %s AND is_deleted = FALSE",
                (item_id,),
            )
            rows = await self._update_rows(
                "menu_items",
                {"is_deleted": True, "deleted_at": _utc_now_iso(), "is_available": False},
                {"id": item_id, "is_deleted": False},
            )
            if not rows:
                return False
            await self._query(
                "UPDATE menu_item_images SET is_active = FALSE, is_deleted = TRUE, is_archived = TRUE, archived_at = %s WHERE menu_item_id = %s AND is_deleted = FALSE",
                (_utc_now_iso(), item_id),
            )
            self.invalidate_menu_cache()
            try:
                from bot.services.image_service import ImageService
                await ImageService.cleanup_menu_item_storage(active_imgs)
            except Exception as exc:
                logger.warning("Storage cleanup failed during delete_menu_item(%s): %s", item_id, exc)
            return True
        except Exception as e:
            logger.error(f"Error delete_menu_item: {e}")
            return False

    # PAYMENTS
    async def get_payment_settings(self) -> dict:
        settings = await self.get_system_settings()
        return {
            "payment_card_number": settings.get("payment_card_number"),
            "payment_card_holder": settings.get("payment_card_holder"),
        }

    async def update_payment_settings(self, card_number: str, card_holder: str) -> bool:
        try:
            await self._update_rows(
                "system_settings",
                {"payment_card_number": card_number, "payment_card_holder": card_holder},
                {"id": "foodcity_bot"},
            )
            self.invalidate_settings_cache()
            return True
        except Exception as e:
            logger.error(f"update_payment_settings() failed: {e}")
            return False

    async def get_click_and_payme_settings(self) -> dict:
        """Kafolatli: avval system_settings (cached) dan, bo'sh bo'lsa config (.env) dan oladi."""
        db_settings = await self.get_system_settings()

        return {
            "click_service_id": str(db_settings.get("click_service_id") or config.CLICK_SERVICE_ID or "").strip(),
            "click_merchant_id": str(db_settings.get("click_merchant_id") or config.CLICK_MERCHANT_ID or "").strip(),
            "click_secret_key": str(db_settings.get("click_secret_key") or config.CLICK_SECRET_KEY or "").strip(),
            "click_merchant_user_id": str(db_settings.get("click_merchant_user_id") or config.CLICK_MERCHANT_USER_ID or "").strip(),
            "payme_merchant_id": str(db_settings.get("payme_merchant_id") or config.PAYME_MERCHANT_ID or "").strip(),
            "payme_secret_key": str(db_settings.get("payme_secret_key") or config.PAYME_SECRET_KEY or "").strip(),
            "payme_test_mode": bool(
                db_settings.get("payme_test_mode")
                if db_settings.get("payme_test_mode") is not None
                else config.PAYME_TEST_MODE
            ),
        }

    async def get_order_by_id(self, order_id: str) -> dict | None:
        clean_id = str(order_id or "").replace("%23", "").strip()
        if not clean_id:
            return None
        try:
            rows = await self._query("SELECT * FROM orders WHERE id = %s LIMIT 1", (clean_id,))
            if rows:
                return rows[0]
            # Fallback if stored with/without '#'
            alt_id = clean_id.lstrip("#") if clean_id.startswith("#") else f"#{clean_id}"
            rows = await self._query("SELECT * FROM orders WHERE id = %s LIMIT 1", (alt_id,))
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_order_by_id({order_id}) failed: {e}")
            return None

    async def get_payment_transaction(self, provider: str, transaction_id: str) -> dict | None:
        try:
            rows = await self._query(
                "SELECT * FROM payment_transactions WHERE provider = %s AND transaction_id = %s LIMIT 1",
                (provider, str(transaction_id)),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_payment_transaction({provider}, {transaction_id}) failed: {e}")
            return None

    async def get_active_order_transaction(self, order_id: str, provider: str) -> dict | None:
        try:
            rows = await self._query(
                """
                SELECT * FROM payment_transactions
                WHERE order_id = %s AND provider = %s
                  AND status = ANY(%s)
                LIMIT 1
                """,
                (order_id, provider, ["created", "prepared", "paid"]),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_active_order_transaction({order_id}, {provider}) failed: {e}")
            return None

    async def get_active_order_transaction_any_provider(self, order_id: str, exclude_provider: str | None = None) -> dict | None:
        try:
            if exclude_provider:
                rows = await self._query(
                    """
                    SELECT * FROM payment_transactions
                    WHERE order_id = %s AND provider <> %s
                      AND status = ANY(%s)
                    LIMIT 1
                    """,
                    (order_id, exclude_provider, ["created", "prepared", "paid"]),
                )
            else:
                rows = await self._query(
                    """
                    SELECT * FROM payment_transactions
                    WHERE order_id = %s AND status = ANY(%s)
                    LIMIT 1
                    """,
                    (order_id, ["created", "prepared", "paid"]),
                )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_active_order_transaction_any_provider({order_id}) failed: {e}")
            return None

    async def prepare_click_transaction_atomic(
        self,
        order_id: str,
        click_trans_id: str,
        amount: int,
        merchant_prepare_id: str,
        raw_payload: dict | None = None,
    ) -> dict:
        rows = await self._query(
            "SELECT prepare_click_transaction_atomic(%s, %s, %s, %s, %s) AS result",
            (order_id, str(click_trans_id), int(amount), str(merchant_prepare_id), Jsonb(raw_payload or {})),
        )
        return rows[0]["result"] if rows and isinstance(rows[0]["result"], dict) else {}

    async def cancel_click_transaction_atomic(
        self,
        click_trans_id: str,
        cancel_reason: int,
        raw_payload: dict | None = None,
    ) -> dict:
        rows = await self._query(
            "SELECT cancel_click_transaction_atomic(%s, %s, %s) AS result",
            (str(click_trans_id), int(cancel_reason), Jsonb(raw_payload or {})),
        )
        return rows[0]["result"] if rows and isinstance(rows[0]["result"], dict) else {}

    async def create_payme_transaction_atomic(
        self,
        order_id: str,
        trans_id: str,
        amount_tiyin: int,
        time_ms: int,
        raw_payload: dict | None = None,
    ) -> dict:
        rows = await self._query(
            "SELECT create_payme_transaction_atomic(%s, %s, %s, %s, %s) AS result",
            (order_id, str(trans_id), int(amount_tiyin), int(time_ms), Jsonb(raw_payload or {})),
        )
        return rows[0]["result"] if rows and isinstance(rows[0]["result"], dict) else {}

    async def complete_payment_atomic(
        self,
        provider: str,
        transaction_id: str,
        *,
        expected_order_id: str | None = None,
        merchant_prepare_id: str | None = None,
        expected_amount: int | None = None,
        now_ms: int | None = None,
        raw_payload: dict | None = None,
    ) -> dict:
        rows = await self._query(
            "SELECT complete_payment_atomic(%s, %s, %s, %s, %s, %s, %s) AS result",
            (
                provider,
                str(transaction_id),
                expected_order_id,
                merchant_prepare_id,
                expected_amount,
                now_ms,
                Jsonb(raw_payload) if raw_payload is not None else None,
            ),
        )
        return rows[0]["result"] if rows and isinstance(rows[0]["result"], dict) else {}

    async def cancel_payme_transaction_atomic(
        self,
        trans_id: str,
        reason: int,
        now_ms: int | None = None,
    ) -> dict:
        rows = await self._query(
            "SELECT cancel_payme_transaction_atomic(%s, %s, %s) AS result",
            (str(trans_id), int(reason), now_ms),
        )
        return rows[0]["result"] if rows and isinstance(rows[0]["result"], dict) else {}

    async def expire_stale_pending_orders(self, ttl_minutes: int = 30) -> int:
        try:
            rows = await self._query(
                "SELECT expire_stale_pending_orders(%s) AS expired",
                (max(5, int(ttl_minutes or 30)),),
            )
            return int(rows[0]["expired"] or 0) if rows else 0
        except Exception as e:
            logger.debug(f"expire_stale_pending_orders skipped: {e}")
            return 0

    async def set_user_cash_restriction(
        self,
        user_id: int,
        restricted: bool,
        *,
        admin_id: int = 0,
        admin_role: str = "admin",
        reason: str | None = None,
        block_hours: int = 0,
    ) -> dict:
        rows = await self._query(
            "SELECT set_user_cash_restriction_atomic(%s, %s, %s, %s, %s, %s) AS result",
            (int(user_id), bool(restricted), int(admin_id or 0), str(admin_role or "admin"), reason, int(block_hours or 0)),
        )
        return rows[0]["result"] if rows and isinstance(rows[0]["result"], dict) else {}

    async def log_admin_audit(
        self,
        actor_id: int,
        actor_role: str,
        action: str,
        target_type: str | None = None,
        target_id: str | None = None,
        details: dict | None = None,
    ) -> None:
        try:
            await self._insert_row(
                "admin_audit_logs",
                {
                    "actor_id": int(actor_id or 0),
                    "actor_role": str(actor_role or "unknown"),
                    "action": str(action),
                    "target_type": target_type,
                    "target_id": str(target_id) if target_id is not None else None,
                    "details": details or {},
                },
            )
        except Exception as e:
            logger.debug("admin_audit_logs insert skipped: %s", e)

    async def create_payment_transaction(self, data: dict) -> dict | None:
        try:
            return await self._insert_row("payment_transactions", data)
        except Exception as e:
            logger.error(f"create_payment_transaction failed: {e}")
            return None

    async def update_payment_transaction(self, provider: str, transaction_id: str, updates: dict) -> bool:
        try:
            payload = {**updates, "updated_at": _utc_now_iso()}
            rows = await self._update_rows(
                "payment_transactions",
                payload,
                {"provider": provider, "transaction_id": str(transaction_id)},
            )
            return bool(rows)
        except Exception as e:
            logger.error(f"update_payment_transaction failed: {e}")
            return False

    async def mark_order_paid(self, order_id: str, provider: str, transaction_id: str) -> bool:
        try:
            now_str = _utc_now_iso()
            rows = await self._update_rows(
                "orders",
                {
                    "payment_status": "paid",
                    "payment_method": provider,
                    "payment_confirmed_at": now_str,
                },
                {"id": order_id},
            )
            return bool(rows)
        except Exception as e:
            logger.error(f"mark_order_paid({order_id}) failed: {e}")
            return False

    async def mark_order_payment_cancelled(self, order_id: str) -> bool:
        try:
            return bool(await self._update_rows("orders", {"payment_status": "cancelled"}, {"id": order_id}))
        except Exception as e:
            logger.error(f"mark_order_payment_cancelled({order_id}) failed: {e}")
            return False

    async def _set_order_payment_status(self, order_id: str, admin_id: int, payment_status: str, op_name: str) -> tuple[bool, str | None]:
        try:
            result = await self._query(
                "SELECT set_cash_payment_status_atomic(%s, %s, %s) AS result",
                (order_id, int(admin_id or 0), payment_status),
            )
            outcome = result[0]["result"] if result and isinstance(result[0]["result"], dict) else {}
            if outcome.get("success"):
                return True, None
            return False, str(outcome.get("error") or "failed")
        except Exception as rpc_err:
            err_str = str(rpc_err).lower()
            if all(marker not in err_str for marker in ("could not find the function", "pgrst202", "42883")):
                logger.exception("%s(%s) failed", op_name, order_id)
                raise

        try:
            order = await self.get_order_by_id(order_id)
            if not order:
                return False, "not_found"
            if order.get("status") == "cancelled":
                return False, "order_cancelled"
            if str(order.get("payment_method") or "cash").lower() != "cash":
                return False, "online_payment_managed_by_gateway"
            if order.get("payment_status") == "paid" and payment_status == "rejected":
                return False, "already_paid"

            confirmed_by = None
            if admin_id > 0:
                admin_rows = await self._query("SELECT id FROM users WHERE id = %s LIMIT 1", (admin_id,))
                if admin_rows:
                    confirmed_by = admin_id

            rows = await self._update_rows(
                "orders",
                {
                    "payment_status": payment_status,
                    "payment_confirmed_by": confirmed_by,
                    "payment_confirmed_at": _utc_now_iso(),
                },
                {"id": order["id"]},
            )
            return bool(rows), None
        except Exception:
            logger.exception("%s(%s) failed", op_name, order_id)
            raise

    async def confirm_payment(self, order_id: str, admin_id: int) -> bool:
        ok, _ = await self._set_order_payment_status(order_id, admin_id, "paid", "confirm_payment")
        return ok

    async def confirm_payment_detailed(self, order_id: str, admin_id: int) -> tuple[bool, str | None]:
        return await self._set_order_payment_status(order_id, admin_id, "paid", "confirm_payment")

    async def reject_payment(self, order_id: str, admin_id: int) -> bool:
        ok, _ = await self._set_order_payment_status(order_id, admin_id, "rejected", "reject_payment")
        return ok

    async def reject_payment_detailed(self, order_id: str, admin_id: int) -> tuple[bool, str | None]:
        return await self._set_order_payment_status(order_id, admin_id, "rejected", "reject_payment")

    # ADMIN: COURIERS
    async def get_couriers(self):
        try:
            return await self._query(
                """
                SELECT a.user_id, a.added_at,
                       jsonb_build_object('full_name', u.full_name, 'username', u.username) AS users
                FROM admins AS a JOIN users AS u ON u.id = a.user_id
                WHERE a.role = 'courier'
                ORDER BY a.added_at DESC
                """
            )
        except Exception:
            logger.exception("get_couriers() failed")
            raise

    async def add_courier(self, user_id: int, added_by: int) -> tuple[bool, str | None]:
        try:
            user = await self.get_user(user_id)
            if not user:
                return False, "Bu foydalanuvchi hali botga /start bosmagan — avval botni ishga tushirsin"
            existing_role = await self.get_admin_role(user_id)
            if existing_role in ("superadmin", "admin", "staff"):
                return False, "Bu foydalanuvchi allaqachon admin roliga ega"
            await self._query(
                """
                INSERT INTO admins (user_id, role, added_by)
                VALUES (%s, 'courier', %s)
                ON CONFLICT (user_id) DO UPDATE
                SET role = EXCLUDED.role, added_by = EXCLUDED.added_by
                """,
                (user_id, added_by),
            )
            return True, None
        except Exception as e:
            logger.error(f"add_courier({user_id}) failed: {e}")
            return False, "Server xatosi"

    async def remove_courier(self, user_id: int) -> bool:
        try:
            rows = await self._query(
                "DELETE FROM admins WHERE user_id = %s AND role = 'courier' RETURNING user_id",
                (user_id,),
            )
            return bool(rows)
        except Exception as e:
            logger.error(f"remove_courier({user_id}) failed: {e}")
            return False

    async def assign_courier(self, order_id: str, courier_id: int) -> bool:
        try:
            order_rows = await self._query("SELECT id, status FROM orders WHERE id = %s LIMIT 1", (order_id,))
            if not order_rows:
                return False
            if order_rows[0].get("status") in ("delivered", "cancelled"):
                return False

            rows = await self._query(
                """
                UPDATE orders SET courier_id = %s, courier_assigned_at = %s
                WHERE id = %s AND status NOT IN ('delivered', 'cancelled')
                RETURNING id
                """,
                (courier_id, _utc_now_iso(), order_id),
            )
            return bool(rows)
        except Exception:
            logger.exception(f"assign_courier({order_id}, {courier_id}) failed")
            raise

    async def unassign_courier(self, order_id: str, courier_id: int) -> bool:
        try:
            return bool(await self._update_rows(
                "orders",
                {"courier_id": None, "courier_assigned_at": None},
                {"id": order_id, "courier_id": courier_id},
            ))
        except Exception as e:
            logger.error(f"unassign_courier({order_id}, {courier_id}) failed: {e}")
            return False

    async def get_order_for_courier_notification(self, order_id: str):
        try:
            rows = await self._query(
                """
                SELECT o.*,
                       CASE WHEN u.id IS NULL THEN NULL ELSE jsonb_build_object(
                           'full_name', u.full_name, 'username', u.username, 'phone', u.phone
                       ) END AS users
                FROM orders AS o
                LEFT JOIN users AS u ON u.id = o.user_id
                WHERE o.id = %s
                LIMIT 1
                """,
                (order_id,),
            )
            return rows[0] if rows else None
        except Exception:
            logger.exception("get_order_for_courier_notification(%s) failed", order_id)
            raise

    async def get_courier_daily_stats(self, courier_id: int):
        try:
            today_start = datetime.now(TASHKENT_TZ).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
            orders = await self._query(
                """
                SELECT id, total, delivery_fee, payment_method, payment_status, status, created_at, updated_at
                FROM orders WHERE courier_id = %s AND COALESCE(updated_at, created_at) >= %s
                """,
                (courier_id, today_start),
            )
            delivered = [o for o in orders if o.get("status") == "delivered"]
            cash_orders = [o for o in delivered if str(o.get("payment_method") or "").lower() == "cash"]
            total_cash = sum(int(float(o.get("total") or 0)) for o in cash_orders)
            total_delivery_fees = sum(int(float(o.get("delivery_fee") or 0)) for o in delivered)
            return {
                "delivered_count": len(delivered),
                "total_orders_today": len(orders),
                "total_cash_to_deposit": total_cash,
                "total_delivery_fees": total_delivery_fees,
            }
        except Exception as e:
            logger.error(f"get_courier_daily_stats({courier_id}) failed: {e}")
            return {
                "delivered_count": 0,
                "total_orders_today": 0,
                "total_cash_to_deposit": 0,
                "total_delivery_fees": 0,
            }

    async def get_courier_orders(self, courier_id: int):
        try:
            return await self._query(
                """
                SELECT o.*,
                       CASE WHEN u.id IS NULL THEN NULL ELSE jsonb_build_object(
                           'full_name', u.full_name, 'username', u.username, 'phone', u.phone
                       ) END AS users
                FROM orders AS o
                LEFT JOIN users AS u ON u.id = o.user_id
                WHERE o.courier_id = %s AND o.status = ANY(%s)
                ORDER BY o.created_at DESC
                """,
                (courier_id, ["confirmed", "cooking", "delivering"]),
            )
        except Exception:
            logger.exception(f"get_courier_orders({courier_id}) failed")
            raise

    async def update_order_status_as_courier(self, order_id: str, courier_id: int, status: str) -> bool:
        if status not in ("delivering", "delivered"):
            return False
        try:
            try:
                result = await self._query(
                    "SELECT transition_order_status_atomic(%s, %s, 'courier', %s) AS result",
                    (order_id, status, int(courier_id)),
                )
                outcome = result[0]["result"] if result and isinstance(result[0]["result"], dict) else {}
                if outcome.get("success"):
                    return True
                if outcome.get("error") in ("not_found", "not_assigned", "terminal_status", "backward_transition", "forbidden_transition"):
                    return False
            except Exception as rpc_err:
                err_str = str(rpc_err).lower()
                if all(marker not in err_str for marker in ("could not find the function", "pgrst202", "42883")):
                    logger.warning(f"transition_order_status_atomic (courier) failed ({order_id}): {rpc_err}")

            order = await self.get_order_by_id(order_id)
            if not order or int(order.get("courier_id") or 0) != int(courier_id):
                return False
            current_status = str(order.get("status") or "")
            if current_status in ("delivered", "cancelled"):
                return False
            if ORDER_STATUS_RANK.get(status, 99) < ORDER_STATUS_RANK.get(current_status, 99):
                return False

            updates: dict = {"status": status}
            if (
                status == "delivered"
                and str(order.get("payment_method") or "cash").lower() == "cash"
                and order.get("payment_status") != "paid"
            ):
                updates["payment_status"] = "paid"
                updates["payment_confirmed_at"] = _utc_now_iso()

            rows = await self._query(
                """
                UPDATE orders SET status = %s, payment_status = %s, payment_confirmed_at = %s
                WHERE id = %s AND courier_id = %s AND status = %s AND status NOT IN ('delivered', 'cancelled')
                RETURNING id
                """,
                (
                    updates.get("status"),
                    updates.get("payment_status", order.get("payment_status")),
                    updates.get("payment_confirmed_at", order.get("payment_confirmed_at")),
                    order["id"],
                    courier_id,
                    current_status,
                ),
            )
            return bool(rows)
        except Exception as e:
            logger.error(f"update_order_status_as_courier({order_id}, {courier_id}, {status}) failed: {e}")
            return False

    # ADMIN: USERS
    async def get_all_users(self, search=None, limit: int = 50, offset: int = 0, *, raise_on_error: bool = False):
        try:
            limit = max(1, min(int(limit), 500))
            offset = max(0, int(offset))
            params: list = []
            where_clause = ""
            if search:
                raw_search = str(search).strip()
                safe_search = _sanitize_search(raw_search)
                digits_only = "".join(ch for ch in raw_search if ch.isdigit())
                clauses: list[str] = []
                if safe_search:
                    clauses.extend([
                        "full_name ILIKE %s",
                        "username ILIKE %s",
                        "phone ILIKE %s",
                        "id::TEXT ILIKE %s",
                    ])
                    params.extend([f"%{safe_search}%"] * 4)
                if len(digits_only) >= 3:
                    clauses.append("regexp_replace(COALESCE(phone, ''), '[^0-9]', '', 'g') ILIKE %s")
                    params.append(f"%{digits_only}%")
                if clauses:
                    where_clause = "WHERE " + " OR ".join(clauses)
            params.extend((limit, offset))
            return await self._query(
                f"SELECT * FROM users {where_clause} ORDER BY created_at DESC LIMIT %s OFFSET %s",
                params,
            )
        except Exception as e:
            logger.error(f"get_all_users(search={search!r}) failed: {e}")
            if raise_on_error:
                raise
            return []

    async def get_all_active_user_ids(self) -> list[int]:
        """Fetches ALL unblocked, reachable Telegram user IDs (> 0) for broadcasts."""
        try:
            rows = await self._query(
                "SELECT id FROM users WHERE id > 0 AND is_blocked = FALSE AND COALESCE(bot_blocked, FALSE) = FALSE ORDER BY id"
            )
            return [int(r["id"]) for r in rows if r.get("id") is not None and int(r["id"]) > 0]
        except Exception as e:
            logger.error(f"get_all_active_user_ids failed: {e}")
            return []

    async def mark_user_bot_blocked(self, user_id: int, blocked: bool = True) -> bool:
        try:
            rows = await self._update_rows("users", {"bot_blocked": bool(blocked)}, {"id": int(user_id)})
            return bool(rows)
        except Exception as e:
            logger.debug("mark_user_bot_blocked(%s) skipped: %s", user_id, e)
            return False

    async def create_broadcast_job(self, message: str, created_by: int, total_users: int) -> dict | None:
        try:
            return await self._insert_row(
                "broadcast_jobs",
                {
                    "id": str(uuid.uuid4()),
                    "created_by": int(created_by or 0),
                    "message": str(message),
                    "total_users": int(total_users or 0),
                    "sent_count": 0,
                    "failed_count": 0,
                    "blocked_count": 0,
                    "last_user_id": 0,
                    "status": "running",
                },
            )
        except Exception as e:
            logger.warning("create_broadcast_job skipped: %s", e)
            return None

    async def update_broadcast_job(self, job_id: str, updates: dict) -> bool:
        if not job_id:
            return False
        try:
            payload = {**updates, "updated_at": _utc_now_iso()}
            rows = await self._update_rows("broadcast_jobs", payload, {"id": str(job_id)})
            return bool(rows)
        except Exception as e:
            logger.debug("update_broadcast_job(%s) skipped: %s", job_id, e)
            return False

    async def get_recent_broadcast_jobs(self, limit: int = 5) -> list[dict]:
        try:
            return await self._query(
                "SELECT * FROM broadcast_jobs ORDER BY created_at DESC LIMIT %s",
                (max(1, min(int(limit), 20)),),
            )
        except Exception as e:
            logger.debug("get_recent_broadcast_jobs skipped: %s", e)
            return []

    async def get_stale_new_orders(self, threshold_minutes: int = 10) -> list[dict]:
        try:
            cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max(1, int(threshold_minutes)))).isoformat()
            return await self._query(
                """
                SELECT id, user_id, total, customer_name, customer_phone, delivery_address, created_at
                FROM orders
                WHERE status = 'new' AND sla_alerted_at IS NULL AND created_at <= %s
                ORDER BY created_at ASC
                LIMIT 20
                """,
                (cutoff,),
            )
        except Exception as e:
            logger.debug("get_stale_new_orders skipped: %s", e)
            return []

    async def mark_order_sla_alerted(self, order_id: str) -> None:
        try:
            await self._update_rows("orders", {"sla_alerted_at": _utc_now_iso()}, {"id": order_id})
        except Exception as e:
            logger.debug("mark_order_sla_alerted(%s) skipped: %s", order_id, e)

    # WEB AUTH NONCES (Stage 1 Telegram deep-link phone verification)
    async def create_web_auth_nonce(self, row: dict) -> dict | None:
        try:
            return await self._insert_row("web_auth_nonces", row)
        except Exception as e:
            logger.error(f"create_web_auth_nonce failed: {e}")
            return None

    async def get_web_auth_nonce(self, nonce: str) -> dict | None:
        try:
            rows = await self._query("SELECT * FROM web_auth_nonces WHERE nonce = %s LIMIT 1", (nonce,))
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_web_auth_nonce failed: {e}")
            return None

    async def mark_web_nonce_bot_started(self, nonce: str, telegram_user_id: int) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            rows = await self._query(
                """
                UPDATE web_auth_nonces SET telegram_user_id = %s, status = 'bot_started'
                WHERE nonce = %s AND status = ANY(%s) AND expires_at > %s
                RETURNING *
                """,
                (int(telegram_user_id), nonce, ["pending", "bot_started"], now_iso),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"mark_web_nonce_bot_started failed: {e}")
            return None

    async def get_latest_started_web_nonce_for_user(self, telegram_user_id: int) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            rows = await self._query(
                """
                SELECT * FROM web_auth_nonces
                WHERE telegram_user_id = %s AND status = 'bot_started' AND expires_at > %s
                ORDER BY created_at DESC LIMIT 1
                """,
                (int(telegram_user_id), now_iso),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"get_latest_started_web_nonce_for_user failed: {e}")
            return None

    async def verify_web_auth_nonce(self, nonce: str, telegram_user_id: int, verified_phone: str) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            rows = await self._query(
                """
                UPDATE web_auth_nonces
                SET status = 'verified', verified_phone = %s, verified_at = %s
                WHERE nonce = %s AND telegram_user_id = %s
                  AND status = 'bot_started' AND expires_at > %s
                RETURNING *
                """,
                (verified_phone, now_iso, nonce, int(telegram_user_id), now_iso),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"verify_web_auth_nonce failed: {e}")
            return None

    async def claim_web_auth_nonce(self, nonce: str) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            rows = await self._query(
                """
                UPDATE web_auth_nonces SET status = 'claimed', claimed_at = %s
                WHERE nonce = %s AND status = 'verified' AND expires_at > %s
                RETURNING *
                """,
                (now_iso, nonce, now_iso),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"claim_web_auth_nonce failed: {e}")
            return None

    async def count_web_nonces_since(
        self,
        *,
        since_iso: str,
        phone: str | None = None,
        client_ip: str | None = None,
    ) -> int:
        try:
            conditions = ["created_at >= %s"]
            params: list = [since_iso]
            if phone:
                conditions.append("expected_phone = %s")
                params.append(phone)
            if client_ip:
                conditions.append("client_ip = %s")
                params.append(client_ip)
            rows = await self._query(
                f"SELECT COUNT(*) AS count FROM web_auth_nonces WHERE {' AND '.join(conditions)}",
                params,
            )
            return int(rows[0]["count"]) if rows else 0
        except Exception as e:
            logger.warning(f"count_web_nonces_since failed: {e}")
            return 0

    async def update_user_block(self, user_id: int, is_blocked: bool):
        try:
            return bool(await self._update_rows("users", {"is_blocked": is_blocked}, {"id": user_id}))
        except Exception as e:
            logger.error(f"update_user_block({user_id}, {is_blocked}) failed: {e}")
            return False

    async def update_user_block_detailed(self, user_id: int, is_blocked: bool) -> tuple[bool, str]:
        try:
            rows = await self._update_rows("users", {"is_blocked": bool(is_blocked)}, {"id": int(user_id)})
            if not rows:
                return False, "not_found"
            return True, "ok"
        except Exception as e:
            logger.error(f"update_user_block_detailed({user_id}, {is_blocked}) failed: {e}")
            return False, "error"

    # ADMIN: COUPONS
    async def get_all_coupons(self, *, raise_on_error: bool = False):
        try:
            return await self._query("SELECT * FROM coupons ORDER BY created_at DESC")
        except Exception as e:
            logger.error(f"get_all_coupons() failed: {e}")
            if raise_on_error:
                raise
            return []

    async def create_coupon(self, data: dict):
        try:
            return await self._insert_row("coupons", data)
        except Exception as e:
            logger.error(f"create_coupon({data!r}) failed: {e}")
            return None

    async def update_coupon(self, coupon_id: str, updates: dict) -> dict | None:
        try:
            allowed = {"is_active", "max_uses", "min_order_amount", "discount_value", "discount_type", "valid_from", "valid_until"}
            clean = {k: v for k, v in updates.items() if k in allowed}
            if not clean:
                return None
            rows = await self._update_rows("coupons", clean, {"id": coupon_id})
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"update_coupon({coupon_id}) failed: {e}")
            return None

    async def delete_coupon_detailed(self, coupon_id: str) -> tuple[bool, str | None]:
        try:
            rows = await self._query("DELETE FROM coupons WHERE id = %s RETURNING id", (coupon_id,))
            if rows:
                return True, None
            return False, "not_found"
        except Exception as e:
            err_s = str(e).lower()
            if "23503" in err_s or "foreign key" in err_s or "coupon_usage" in err_s:
                return False, "in_use"
            logger.error(f"delete_coupon({coupon_id}) failed: {e}")
            return False, "error"

    async def delete_coupon(self, coupon_id: str):
        ok, _ = await self.delete_coupon_detailed(coupon_id)
        return ok

    # CATEGORY FOUNDATION API
    async def get_categories(self, active_only: bool = False):
        cache_key = f"cats:{active_only}"
        cached = self._categories_cache.get(cache_key)
        if cached is not None:
            return cached

        async with self._categories_lock:
            cached = self._categories_cache.get(cache_key)
            if cached is not None:
                return cached
            try:
                where_clause = " AND is_active = TRUE" if active_only else ""
                data = await self._query(
                    f"SELECT * FROM categories WHERE is_deleted = FALSE{where_clause} ORDER BY sort_order"
                )
                self._categories_cache[cache_key] = data
                return data
            except Exception as e:
                logger.error(f"Error get_categories: {e}")
                raise

    async def get_category(self, category_id: str):
        try:
            rows = await self._query(
                "SELECT * FROM categories WHERE id = %s AND is_deleted = FALSE",
                (category_id,),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"Error get_category: {e}")
            return None

    # CODE SYSTEM
    async def generate_product_code(self, category_code: str) -> str | None:
        try:
            rows = await self._query("SELECT generate_product_code(%s) AS product_code", (category_code.upper(),))
            return rows[0]["product_code"] if rows else None
        except Exception as e:
            logger.error(f"Error generate_product_code: {e}")
            return None

    # RELATIONAL IMAGE ARCHITECTURE HELPERS
    async def get_menu_item_by_short_id(self, short_id: str) -> dict | None:
        try:
            rows = await self._query(
                "SELECT * FROM menu_items WHERE is_deleted = FALSE AND id::text LIKE %s LIMIT 1",
                (f"{short_id}%",),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"Error get_menu_item_by_short_id: {e}")
            return None

    async def get_menu_item_by_product_code(self, product_code: str) -> dict | None:
        try:
            rows = await self._query(
                "SELECT * FROM menu_items WHERE product_code = %s AND is_deleted = FALSE",
                (product_code,),
            )
            return rows[0] if rows else None
        except Exception as e:
            logger.error(f"Error get_menu_item_by_product_code: {e}")
            return None

    async def insert_image_record(self, record: dict) -> dict | None:
        try:
            return await self._insert_row("menu_item_images", record)
        except Exception as e:
            logger.error(f"Error insert_image_record: {e}")
            return None

    async def archive_active_images(self, menu_item_id: str) -> list[dict]:
        try:
            rows = await self._query(
                """
                UPDATE menu_item_images SET is_active = FALSE, is_archived = TRUE, archived_at = %s
                WHERE menu_item_id = %s AND is_active = TRUE AND is_deleted = FALSE
                RETURNING *
                """,
                (_utc_now_iso(), menu_item_id),
            )
            return rows
        except Exception as e:
            logger.error(f"Error archive_active_images: {e}")
            return []

    async def update_menu_item_image_urls(self, item_id: str, image_url: str, thumb_url: str) -> bool:
        try:
            rows = await self._update_rows(
                "menu_items",
                {"image_url": image_url, "image_thumb_url": thumb_url, "image_updated_at": _utc_now_iso()},
                {"id": item_id},
            )
            self.invalidate_menu_cache()
            return bool(rows)
        except Exception as e:
            logger.error(f"Error update_menu_item_image_urls: {e}")
            return False


db = DatabaseManager()
