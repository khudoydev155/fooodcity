import asyncio
import logging
import random
import re
import socket
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from cachetools import TTLCache
from supabase import Client, create_client
from bot.config import config

logger = logging.getLogger(__name__)

TASHKENT_TZ = timezone(timedelta(hours=5))
VALID_ORDER_STATUSES = {"new", "confirmed", "cooking", "delivering", "delivered", "cancelled"}
VALID_PAYMENT_METHODS = {"cash", "click", "payme"}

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


def _sanitize_postgrest_search(raw: str) -> str:
    """Strip characters with special meaning in PostgREST filter grammar."""
    cleaned = re.sub(r"[,%*()\"'\\.;]+", " ", str(raw or ""))
    return " ".join(cleaned.split())[:80]


class DatabaseManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(DatabaseManager, cls).__new__(cls)
            cls._instance._init_db()
        return cls._instance

    def _init_db(self):
        workers = max(8, int(getattr(config, "DB_THREAD_WORKERS", 32) or 32))
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="supabase-db")
        self._menu_cache: TTLCache = TTLCache(maxsize=2, ttl=30)
        self._categories_cache: TTLCache = TTLCache(maxsize=4, ttl=60)
        self._settings_cache: TTLCache = TTLCache(maxsize=2, ttl=30)
        self._promo_cache: TTLCache = TTLCache(maxsize=2, ttl=30)
        self._menu_lock = asyncio.Lock()
        self._categories_lock = asyncio.Lock()
        self._settings_lock = asyncio.Lock()
        self._promo_lock = asyncio.Lock()
        self._has_order_seq_rpc: bool | None = None

        if config.SUPABASE_URL and config.SUPABASE_SERVICE_KEY:
            self.client: Client = create_client(config.SUPABASE_URL, config.SUPABASE_SERVICE_KEY)
        else:
            self.client = None
            logger.error("Supabase credentials missing!")

    def shutdown(self) -> None:
        if getattr(self, "_executor", None) is not None:
            self._executor.shutdown(wait=False)

    def invalidate_menu_cache(self) -> None:
        self._menu_cache.clear()
        self._categories_cache.clear()

    def invalidate_promo_cache(self) -> None:
        self._promo_cache.clear()

    def invalidate_settings_cache(self) -> None:
        self._settings_cache.clear()

    async def _run_sync(self, func, *args, **kwargs):
        """Runs synchronous Supabase calls in a dedicated thread pool with async backoff."""
        loop = asyncio.get_running_loop()
        max_retries = 3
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
                if is_transient and attempt < max_retries - 1:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                raise

    async def _fetch_all(self, query_factory, page_size=1000):
        """Fetch every matching row in bounded pages, avoiding PostgREST's row cap."""
        rows = []
        offset = 0
        while True:
            result = await self._run_sync(
                query_factory().range(offset, offset + page_size - 1).execute
            )
            batch = result.data or []
            rows.extend(batch)
            if len(batch) < page_size:
                return rows
            offset += page_size

    # USERS
    async def get_or_create_user(self, tg_user):
        try:
            user_data = {
                "id": tg_user.id,
                "username": tg_user.username,
                "full_name": tg_user.full_name,
                "last_active": _utc_now_iso(),
            }
            res = await self._run_sync(self.client.table("users").upsert(user_data, on_conflict="id").execute)
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"DB Error upsert_user: {e}")
            return None

    async def get_user(self, user_id: int):
        try:
            res = await self._run_sync(self.client.table("users").select("*").eq("id", user_id).execute)
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"get_user({user_id}) failed: {e}")
            return None

    async def update_user_language(self, user_id: int, language: str) -> bool:
        if language not in ("uz", "ru", "en"):
            return False
        try:
            res = await self._run_sync(
                self.client.table("users")
                .update({"language": language, "last_active": _utc_now_iso()})
                .eq("id", user_id)
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"update_user_language({user_id}, {language}) failed: {e}")
            return False

    async def verify_user_phone(self, user_id: int, phone: str) -> bool:
        try:
            now = _utc_now_iso()
            res = await self._run_sync(
                self.client.table("users")
                .update({"phone": phone, "phone_verified_at": now})
                .eq("id", user_id)
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error("Phone verification save failed for user %s: %s", user_id, e)
            return False

    async def update_user_location(self, user_id: int, lat: float, lon: float, address: str):
        try:
            data = {
                "last_lat": lat,
                "last_lon": lon,
                "cached_address": address,
                "last_active": _utc_now_iso(),
            }
            await self._run_sync(self.client.table("users").update(data).eq("id", user_id).execute)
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
                res = await self._run_sync(
                    self.client.table("menu_items")
                    .select("*, categories(*)")
                    .eq("is_available", True)
                    .eq("is_deleted", False)
                    .order("sort_order")
                    .execute
                )
                filtered = []
                for item in (res.data if res.data else []):
                    cat = item.get("categories")
                    if cat and not cat.get("is_deleted") and cat.get("is_active"):
                        filtered.append(item)
                self._menu_cache["public_menu"] = filtered
                return filtered
            except Exception as e:
                logger.error(f"Error get_public_menu: {e}")
                return []

    async def get_menu_item(self, item_id: str):
        try:
            res = await self._run_sync(
                self.client.table("menu_items")
                .select("*")
                .eq("id", item_id)
                .eq("is_deleted", False)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error get_menu_item: {e}")
            return None

    async def get_menu_items_by_ids(self, item_ids: list[str], available_only: bool = True) -> dict[str, dict]:
        """Batch-fetches menu items in a single query to avoid N+1 checkout lookups."""
        unique_ids = list(dict.fromkeys(str(i) for i in item_ids if i))
        if not unique_ids:
            return {}
        try:
            query = (
                self.client.table("menu_items")
                .select("*")
                .in_("id", unique_ids)
                .eq("is_deleted", False)
            )
            if available_only:
                query = query.eq("is_available", True)
            res = await self._run_sync(query.execute)
            return {row["id"]: row for row in (res.data or []) if row.get("id")}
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
            res = await self._run_sync(
                self.client.table("promotional_content")
                .select(fields)
                .eq("is_active", True)
                .order("sort_order")
                .execute
            )
            data = res.data or []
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
                res = await self._run_sync(
                    self.client.table("system_settings")
                    .select("*")
                    .eq("id", "foodcity_bot")
                    .single()
                    .execute
                )
                data = res.data or {}
                self._settings_cache["system_settings"] = data
                return data
            except Exception as e:
                logger.warning(f"get_system_settings failed: {e}")
                return {}

    async def _next_daily_order_id_from_rpc(self, day_key: str) -> str | None:
        if self._has_order_seq_rpc is False:
            return None
        try:
            res = await self._run_sync(
                self.client.rpc("generate_daily_order_id", {"p_day_key": day_key}).execute
            )
            if isinstance(res.data, str) and res.data:
                self._has_order_seq_rpc = True
                return res.data
        except Exception as e:
            err_str = str(e).lower()
            if "could not find the function" in err_str or "pgrst202" in err_str or "42883" in err_str:
                self._has_order_seq_rpc = False
                logger.info("generate_daily_order_id RPC not found; using fallback sequential generator")
            else:
                logger.warning(f"generate_daily_order_id RPC failed: {e}")
        return None

    async def _next_daily_order_id_fallback(self, day_key: str, bump: int = 0) -> str:
        res = await self._run_sync(
            self.client.table("orders")
            .select("id")
            .like("id", f"{day_key}-%")
            .order("id", desc=True)
            .limit(1)
            .execute
        )
        max_num = 0
        if res.data:
            top_id = str(res.data[0].get("id") or "")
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
        Creates an order using the Atomic RPC Transaction 'create_order_atomic'.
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
            point_value = max(1, int(config.LOYALTY_POINTS_VALUE or 10))
            max_points_uzs = int(calculated_subtotal * 0.30)
            capped_points_uzs = min(raw_points_used, max_points_uzs)
            # Align UZS deducted with exact integer loyalty points deducted in SQL
            points_to_deduct = capped_points_uzs // point_value
            points_used_uzs = points_to_deduct * point_value

            remaining_after_discount = max(0, calculated_subtotal - discount)
            if points_used_uzs > remaining_after_discount:
                points_to_deduct = remaining_after_discount // point_value
                points_used_uzs = points_to_deduct * point_value

            final_total = max(0, calculated_subtotal + delivery_fee - discount - points_used_uzs)
            points_earned = calculated_subtotal // 1000  # 1 point per 1000 UZS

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

            # 3. Atomic Transaction via RPC
            max_attempts = 10
            last_error = None
            for attempt in range(max_attempts):
                if self._has_order_seq_rpc is True:
                    # Migration 009 confirmed active: generate ID inside create_order_atomic (saves 1 RPC RTT)
                    order_id = f"AUTO:{today_str}"
                else:
                    order_id = await self._next_daily_order_id_from_rpc(today_str)
                    if not order_id:
                        order_id = await self._next_daily_order_id_fallback(
                            today_str,
                            bump=(attempt + random.randint(0, attempt)) if attempt > 0 else 0,
                        )

                rpc_params = {
                    "p_order_id": str(order_id),
                    "p_user_id": int(user_id),
                    "p_items": validated_items,
                    "p_subtotal": calculated_subtotal,
                    "p_delivery_fee": delivery_fee,
                    "p_discount": discount,
                    "p_total": int(final_total),
                    "p_delivery_address": str(payload.get("delivery_address", "") or "")[:300],
                    "p_location": clean_location,
                    "p_note": str(payload.get("note", "") or "")[:500],
                    "p_coupon_code": str(payload.get("coupon_code", "") or "")[:64],
                    "p_points_used": points_used_uzs,
                    "p_points_earned": points_earned,
                    "p_language": str(payload.get("language", "uz") or "uz")[:5],
                    "p_payment_method": payment_method,
                }
                if order_source != "telegram" or customer_name is not None or customer_phone is not None:
                    rpc_params["p_order_source"] = "web" if order_source == "web" else "telegram"
                    rpc_params["p_customer_name"] = str(customer_name or "").strip()[:120] or None
                    rpc_params["p_customer_phone"] = str(customer_phone or "").strip()[:32] or None

                try:
                    res = await self._run_sync(self.client.rpc("create_order_atomic", rpc_params).execute)
                except Exception as e:
                    err_str = str(e).lower()
                    is_id_collision = "duplicate" in err_str or "23505" in err_str or "already exists" in err_str
                    if is_id_collision and attempt < max_attempts - 1:
                        last_error = str(e)
                        await asyncio.sleep(0.02 * (attempt + 1))
                        continue
                    raise

                if res.data and res.data.get("success"):
                    final_id = res.data.get("order_id") or order_id
                    return {
                        "id": final_id,
                        "total": final_total,
                        "subtotal": calculated_subtotal,
                        "discount": discount,
                        "delivery_fee": delivery_fee,
                        "points_earned": points_earned,
                        "payment_method": payment_method,
                        **res.data,
                    }

                err_msg = (res.data or {}).get("error", "") if res.data else "noma'lum xato"
                is_id_collision = any(s in err_msg.lower() for s in ("duplicate", "unique constraint", "orders_pkey"))
                if is_id_collision and attempt < max_attempts - 1:
                    last_error = err_msg
                    await asyncio.sleep(0.02 * (attempt + 1))
                    continue

                if err_msg:
                    logger.warning(f"create_order: RPC muvaffaqiyatsiz yakunlandi: {err_msg}")
                return {"_error": err_msg or "Buyurtmani saqlab bo'lmadi"}

            logger.error(f"create_order: {max_attempts} urinishdan keyin ham ID to'qnashuvi hal bo'lmadi: {last_error}")
            return {"_error": "Server band, iltimos qayta urinib ko'ring"}

        except Exception as e:
            logger.error(f"Atomic Transaction Error: {e}")
            return None

    async def get_admin_stats(self, start_date=None, end_date=None):
        try:
            now = datetime.now(TASHKENT_TZ)
            try:
                start_dt = _parse_iso(start_date) if start_date else now.replace(hour=0, minute=0, second=0, microsecond=0)
            except Exception:
                logger.debug(f"get_admin_stats: invalid start_date={start_date!r}, using today")
                start_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                end_dt = _parse_iso(end_date) if end_date else now
            except Exception:
                logger.debug(f"get_admin_stats: invalid end_date={end_date!r}, using now")
                end_dt = now

            diff = end_dt - start_dt
            prior_start_dt = start_dt - diff
            prior_end_dt = start_dt

            orders, users, prior_orders = await asyncio.gather(
                self._fetch_all(
                    lambda: self.client.table("orders").select(
                        "total,status,payment_status,user_id"
                    )
                    .gte("created_at", start_dt.isoformat())
                    .lte("created_at", end_dt.isoformat())
                ),
                self._run_sync(
                    self.client.table("users").select("id", count="exact").limit(1).execute
                ),
                self._fetch_all(
                    lambda: self.client.table("orders").select("total,status,payment_status")
                    .gte("created_at", prior_start_dt.isoformat())
                    .lt("created_at", prior_end_dt.isoformat())
                ),
            )

            curr_count = len(orders)
            status_counts = {}
            for order in orders:
                status = order.get("status") or "unknown"
                status_counts[status] = status_counts.get(status, 0) + 1
            valid_orders = [o for o in orders if o.get("status") != "cancelled"]
            paid_orders = [o for o in valid_orders if o.get("payment_status") == "paid"]
            pending_orders = [o for o in valid_orders if o.get("payment_status") != "paid"]
            curr_rev = sum(o.get("total") or 0 for o in paid_orders)
            pending_amount = sum(o.get("total") or 0 for o in pending_orders)
            paid_order_count = len(paid_orders)
            unique_customers = len({o.get("user_id") for o in valid_orders if o.get("user_id") is not None})

            prior_count = len(prior_orders)
            prior_rev = sum(
                o.get("total") or 0 for o in prior_orders
                if o.get("status") != "cancelled" and o.get("payment_status") == "paid"
            )

            def calc_diff(curr, prior):
                if prior == 0:
                    return 100 if curr > 0 else 0
                return round(((curr - prior) / prior) * 100)

            today = {
                "orders": curr_count,
                "orders_diff": calc_diff(curr_count, prior_count),
                "revenue": curr_rev,
                "revenue_diff": calc_diff(curr_rev, prior_rev),
                "average_order_value": round(curr_rev / paid_order_count) if paid_order_count else 0,
                "active_orders": sum(status_counts.get(status, 0) for status in ("new", "confirmed", "cooking", "delivering")),
                "delivered_orders": status_counts.get("delivered", 0),
                "cancelled_orders": status_counts.get("cancelled", 0),
                "paid_orders": paid_order_count,
                "pending_payment_orders": len(pending_orders),
                "pending_payment_amount": pending_amount,
                "unique_customers": unique_customers,
                "cancellation_rate": round(status_counts.get("cancelled", 0) / curr_count * 100) if curr_count else 0,
                "delivery_rate": round(status_counts.get("delivered", 0) / curr_count * 100) if curr_count else 0,
            }
            return {
                "today": today,
                "total_users": users.count if users.count is not None else 0,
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
            res = await self._run_sync(self.client.table("admins").select("role").eq("user_id", user_id).execute)
            return res.data[0]["role"] if res.data else None
        except Exception as e:
            logger.error(f"get_admin_role({user_id}) failed: {e}")
            return None

    async def get_user_orders(self, user_id: int, limit: int = 10) -> list:
        try:
            res = await self._run_sync(
                self.client.table("orders")
                .select("*")
                .eq("user_id", user_id)
                .order("created_at", desc=True)
                .limit(limit)
                .execute
            )
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"get_user_orders({user_id}) failed: {e}")
            return []

    # ADMIN: ORDERS
    async def get_admin_orders(self, status=None, search=None, limit=20, offset=0, start_date=None, end_date=None):
        def build_base():
            q = self.client.table("orders").select(
                "*, users!orders_user_id_fkey(full_name, username, phone)"
            ).order("created_at", desc=True)
            if status:
                if isinstance(status, list):
                    q = q.in_("status", status)
                else:
                    q = q.eq("status", status)
            if start_date:
                q = q.gte("created_at", start_date)
            if end_date:
                q = q.lte("created_at", end_date)
            return q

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
                courier_res = await self._run_sync(
                    self.client.table("users")
                    .select("id,full_name,username")
                    .in_("id", list(courier_ids))
                    .execute
                )
                couriers = {user["id"]: user for user in (courier_res.data or [])}
                for order in orders:
                    order["courier"] = couriers.get(order.get("courier_id"))
                return orders

            if search:
                safe_search = _sanitize_postgrest_search(search)
                if not safe_search:
                    res = await self._run_sync(build_base().range(offset, offset + limit - 1).execute)
                    return await enrich_orders(res.data or [])

                window_end = offset + limit - 1
                id_res, user_res = await asyncio.gather(
                    self._run_sync(
                        build_base().ilike("id", f"%{safe_search}%").range(0, window_end).execute
                    ),
                    self._run_sync(
                        self.client.table("users").select("id")
                        .or_(
                            f"full_name.ilike.%{safe_search}%,"
                            f"username.ilike.%{safe_search}%,"
                            f"phone.ilike.%{safe_search}%"
                        )
                        .limit(100)
                        .execute
                    ),
                )
                orders_by_id = id_res.data or []
                matched_user_ids = [u["id"] for u in (user_res.data or [])]

                orders_by_user = []
                if matched_user_ids:
                    user_orders_res = await self._run_sync(
                        build_base().in_("user_id", matched_user_ids).range(0, window_end).execute
                    )
                    orders_by_user = user_orders_res.data or []

                seen = set()
                merged = []
                for o in orders_by_id + orders_by_user:
                    if o["id"] not in seen:
                        seen.add(o["id"])
                        merged.append(o)
                merged.sort(key=lambda o: o.get("created_at") or "", reverse=True)
                return await enrich_orders(merged[offset : offset + limit])

            res = await self._run_sync(build_base().range(offset, offset + limit - 1).execute)
            return await enrich_orders(res.data or [])
        except Exception as e:
            logger.exception("Error get_admin_orders: %s", e)
            raise

    async def get_admin_analytics(self, start_date=None, end_date=None):
        """Returns aggregated analytics for Chart.js with consistent local timezone alignment."""
        try:
            now = datetime.now(TASHKENT_TZ)
            try:
                start_dt = _parse_iso(start_date) if start_date else now.replace(hour=0, minute=0, second=0, microsecond=0)
            except Exception:
                start_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                end_dt = _parse_iso(end_date) if end_date else now
            except Exception:
                end_dt = now

            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=TASHKENT_TZ)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=TASHKENT_TZ)
            target_tz = start_dt.tzinfo

            if end_dt < start_dt:
                start_dt, end_dt = end_dt, start_dt

            orders, users_all_res, users_returning_res = await asyncio.gather(
                self._fetch_all(
                    lambda: self.client.table("orders")
                    .select("created_at,total,items,status,payment_status")
                    .gte("created_at", start_dt.isoformat())
                    .lte("created_at", end_dt.isoformat())
                ),
                self._run_sync(self.client.table("users").select("id", count="exact").limit(1).execute),
                self._run_sync(self.client.table("users").select("id", count="exact").gt("total_orders", 1).limit(1).execute),
            )

            diff_seconds = (end_dt - start_dt).total_seconds()
            hourly = diff_seconds <= 24 * 60 * 60

            if hourly:
                buckets: dict[datetime, int] = {}
                current = start_dt.replace(minute=0, second=0, microsecond=0)
                end_hour = end_dt.replace(minute=0, second=0, microsecond=0)
                while current <= end_hour:
                    buckets[current] = 0
                    current += timedelta(hours=1)

                spans_days = start_dt.date() != end_dt.date()
                for o in orders:
                    if o.get("status") == "cancelled" or o.get("payment_status") != "paid":
                        continue
                    dt = _parse_iso(o["created_at"])
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    dt_local = dt.astimezone(target_tz).replace(minute=0, second=0, microsecond=0)
                    buckets[dt_local] = buckets.get(dt_local, 0) + (o.get("total") or 0)

                sorted_hours = sorted(buckets.keys())
                fmt = "%d.%m %H:00" if spans_days else "%H:00"
                chart_revenue = {
                    "labels": [h.strftime(fmt) for h in sorted_hours],
                    "data": [buckets[h] for h in sorted_hours],
                }
            else:
                revenue_by_day: dict[str, int] = {}
                for o in orders:
                    if o.get("status") == "cancelled" or o.get("payment_status") != "paid":
                        continue
                    dt = _parse_iso(o["created_at"])
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    day_key = dt.astimezone(target_tz).strftime("%Y-%m-%d")
                    revenue_by_day[day_key] = revenue_by_day.get(day_key, 0) + (o.get("total") or 0)
                sorted_dates = sorted(revenue_by_day.keys())
                chart_revenue = {
                    "labels": sorted_dates,
                    "data": [revenue_by_day[d] for d in sorted_dates],
                }

            item_counts: dict[str, int] = {}
            for o in orders:
                if o.get("status") == "cancelled":
                    continue
                for item in (o.get("items") or []):
                    name = item.get("name_uz") or item.get("name_ru") or item.get("name_en") or item.get("id")
                    qty = int(item.get("qty", 1))
                    item_counts[name] = item_counts.get(name, 0) + qty
            top_items = sorted(item_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]
            chart_top_items = {
                "labels": [i[0] for i in top_items],
                "data": [i[1] for i in top_items],
            }

            total_users = users_all_res.count if users_all_res.count else 0
            returning_users = users_returning_res.count if users_returning_res.count else 0
            returning_percent = round((returning_users / total_users) * 100) if total_users > 0 else 0

            return {
                "revenue_chart": chart_revenue,
                "top_items_chart": chart_top_items,
                "returning_percent": returning_percent,
            }
        except Exception as e:
            logger.exception("Analytics Error: %s", e)
            raise

    async def update_order_status(self, order_id: str, status: str) -> bool:
        if status not in VALID_ORDER_STATUSES:
            logger.warning(f"Invalid order status rejected: {status!r}")
            return False
        try:
            order = await self.get_order_by_id(order_id)
            if not order:
                return False

            current_status = order.get("status")
            if current_status == "cancelled" and status != "cancelled":
                return False
            if current_status == "delivered" and status == "cancelled":
                return False

            if status == "cancelled":
                # Try atomic admin cancellation RPC first to revert loyalty points & coupon usage
                try:
                    res = await self._run_sync(
                        self.client.rpc("cancel_order_admin", {"p_order_id": order_id}).execute
                    )
                    outcome = res.data if isinstance(res.data, dict) else {}
                    if outcome.get("success"):
                        return True
                    if outcome.get("error") in ("not_found", "already_delivered"):
                        return False
                except Exception as rpc_err:
                    err_str = str(rpc_err).lower()
                    if "could not find the function" not in err_str and "pgrst202" not in err_str:
                        logger.warning(f"cancel_order_admin RPC failed ({order_id}): {rpc_err}")

            updates: dict = {"status": status}
            if (
                status == "delivered"
                and str(order.get("payment_method") or "cash").lower() == "cash"
                and order.get("payment_status") != "paid"
            ):
                updates["payment_status"] = "paid"
                updates["payment_confirmed_at"] = _utc_now_iso()

            res = await self._run_sync(
                self.client.table("orders").update(updates).eq("id", order_id).execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"update_order_status({order_id}, {status}) failed: {e}")
            return False

    async def update_order_rating(self, order_id: str, user_id: int, rating: int) -> bool:
        if rating < 1 or rating > 5:
            return False
        clean_id = str(order_id or "").replace("%23", "").lstrip("#")
        if not clean_id:
            return False
        try:
            for candidate in (clean_id, f"#{clean_id}"):
                res = await self._run_sync(
                    lambda cid=candidate: self.client.table("orders")
                    .update({"rating": rating})
                    .eq("id", cid)
                    .eq("user_id", user_id)
                    .execute()
                )
                if res.data:
                    return True
            return False
        except Exception as e:
            logger.error(f"update_order_rating({order_id}, {user_id}) failed: {e}")
            return False

    # ADMIN: MENU
    async def get_all_menu(self):
        try:
            res = await self._run_sync(
                self.client.table("menu_items")
                .select("*")
                .eq("is_deleted", False)
                .order("sort_order")
                .execute
            )
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"get_all_menu() failed: {e}")
            return []

    async def get_menu_items(self, available_only: bool = False):
        try:
            query = self.client.table("menu_items").select("*").eq("is_deleted", False)
            if available_only:
                query = query.eq("is_available", True)
            res = await self._run_sync(query.order("sort_order").execute)
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"Error get_menu_items: {e}")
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

    async def add_menu_item(self, data: dict, created_by: int = 0):
        try:
            row = self._build_menu_item_row(data, created_by=created_by)
            if not row.get("product_code"):
                category = await self.get_category(row.get("category_id"))
                cat_code = category.get("category_code", "GEN") if category else "GEN"
                row["product_code"] = await self.generate_product_code(cat_code)
            res = await self._run_sync(self.client.table("menu_items").insert(row).execute)
            self.invalidate_menu_cache()
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error add_menu_item: {e}")
            return None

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
            if not safe_data:
                return None
            res = await self._run_sync(
                self.client.table("menu_items")
                .update(safe_data)
                .eq("id", item_id)
                .eq("is_deleted", False)
                .execute
            )
            self.invalidate_menu_cache()
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error update_menu_item: {e}")
            return None

    async def delete_menu_item(self, item_id: str):
        try:
            res = await self._run_sync(
                self.client.table("menu_items")
                .update({
                    "is_deleted": True,
                    "deleted_at": _utc_now_iso(),
                    "is_available": False,
                })
                .eq("id", item_id)
                .eq("is_deleted", False)
                .execute
            )
            self.invalidate_menu_cache()
            return bool(res.data)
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
            await self._run_sync(
                self.client.table("system_settings")
                .update({"payment_card_number": card_number, "payment_card_holder": card_holder})
                .eq("id", "foodcity_bot")
                .execute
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
            res = await self._run_sync(
                self.client.table("orders").select("*").eq("id", clean_id).limit(1).execute
            )
            if res.data:
                return res.data[0]
            # Fallback if stored with/without '#'
            alt_id = clean_id.lstrip("#") if clean_id.startswith("#") else f"#{clean_id}"
            res2 = await self._run_sync(
                self.client.table("orders").select("*").eq("id", alt_id).limit(1).execute
            )
            return res2.data[0] if res2.data else None
        except Exception as e:
            logger.error(f"get_order_by_id({order_id}) failed: {e}")
            return None

    async def get_payment_transaction(self, provider: str, transaction_id: str) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("payment_transactions")
                .select("*")
                .eq("provider", provider)
                .eq("transaction_id", str(transaction_id))
                .limit(1)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"get_payment_transaction({provider}, {transaction_id}) failed: {e}")
            return None

    async def get_active_order_transaction(self, order_id: str, provider: str) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("payment_transactions")
                .select("*")
                .eq("order_id", order_id)
                .eq("provider", provider)
                .in_("status", ["created", "prepared", "paid"])
                .limit(1)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"get_active_order_transaction({order_id}, {provider}) failed: {e}")
            return None

    async def create_payment_transaction(self, data: dict) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("payment_transactions").insert(data).execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"create_payment_transaction failed: {e}")
            return None

    async def update_payment_transaction(self, provider: str, transaction_id: str, updates: dict) -> bool:
        try:
            payload = {**updates, "updated_at": _utc_now_iso()}
            res = await self._run_sync(
                self.client.table("payment_transactions")
                .update(payload)
                .eq("provider", provider)
                .eq("transaction_id", str(transaction_id))
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"update_payment_transaction failed: {e}")
            return False

    async def mark_order_paid(self, order_id: str, provider: str, transaction_id: str) -> bool:
        try:
            now_str = _utc_now_iso()
            res = await self._run_sync(
                self.client.table("orders")
                .update({
                    "payment_status": "paid",
                    "payment_method": provider,
                    "payment_confirmed_at": now_str,
                })
                .eq("id", order_id)
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"mark_order_paid({order_id}) failed: {e}")
            return False

    async def mark_order_payment_cancelled(self, order_id: str) -> bool:
        try:
            res = await self._run_sync(
                self.client.table("orders")
                .update({"payment_status": "cancelled"})
                .eq("id", order_id)
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"mark_order_payment_cancelled({order_id}) failed: {e}")
            return False

    async def get_order_owner(self, order_id: str) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("orders").select("user_id, payment_method, payment_status").eq("id", order_id).single().execute
            )
            return res.data
        except Exception as e:
            logger.error(f"get_order_owner({order_id}) failed: {e}")
            return None

    async def save_payment_receipt(self, order_id: str, receipt_url: str) -> bool:
        try:
            res = await self._run_sync(
                self.client.table("orders")
                .update({
                    "payment_receipt_url": receipt_url,
                    "payment_receipt_uploaded_at": _utc_now_iso(),
                    "payment_status": "pending",
                })
                .eq("id", order_id)
                .neq("payment_status", "paid")
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"save_payment_receipt({order_id}) failed: {e}")
            return False

    async def confirm_payment(self, order_id: str, admin_id: int) -> bool:
        try:
            confirmed_by = None
            if admin_id > 0:
                admin_res = await self._run_sync(
                    self.client.table("users").select("id").eq("id", admin_id).limit(1).execute
                )
                if admin_res.data:
                    confirmed_by = admin_id

            res = await self._run_sync(
                self.client.table("orders")
                .update({
                    "payment_status": "paid",
                    "payment_confirmed_by": confirmed_by,
                    "payment_confirmed_at": _utc_now_iso(),
                })
                .eq("id", order_id)
                .execute
            )
            return bool(res.data)
        except Exception:
            logger.exception("confirm_payment(%s) failed", order_id)
            raise

    async def reject_payment(self, order_id: str, admin_id: int) -> bool:
        try:
            confirmed_by = None
            if admin_id > 0:
                admin_res = await self._run_sync(
                    self.client.table("users").select("id").eq("id", admin_id).limit(1).execute
                )
                if admin_res.data:
                    confirmed_by = admin_id

            res = await self._run_sync(
                self.client.table("orders")
                .update({
                    "payment_status": "rejected",
                    "payment_confirmed_by": confirmed_by,
                    "payment_confirmed_at": _utc_now_iso(),
                })
                .eq("id", order_id)
                .execute
            )
            return bool(res.data)
        except Exception:
            logger.exception("reject_payment(%s) failed", order_id)
            raise

    # ADMIN: COURIERS
    async def get_couriers(self):
        try:
            res = await self._run_sync(
                self.client.table("admins")
                .select("user_id, added_at, users(full_name, username)")
                .eq("role", "courier")
                .order("added_at", desc=True)
                .execute
            )
            return res.data if res.data else []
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
            await self._run_sync(
                self.client.table("admins")
                .upsert({"user_id": user_id, "role": "courier", "added_by": added_by})
                .execute
            )
            return True, None
        except Exception as e:
            logger.error(f"add_courier({user_id}) failed: {e}")
            return False, "Server xatosi"

    async def remove_courier(self, user_id: int) -> bool:
        try:
            res = await self._run_sync(
                self.client.table("admins")
                .delete()
                .eq("user_id", user_id)
                .eq("role", "courier")
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"remove_courier({user_id}) failed: {e}")
            return False

    async def assign_courier(self, order_id: str, courier_id: int) -> bool:
        try:
            order_res = await self._run_sync(
                self.client.table("orders").select("id,status").eq("id", order_id).limit(1).execute
            )
            if not order_res.data:
                return False
            if order_res.data[0].get("status") in ("delivered", "cancelled"):
                return False

            res = await self._run_sync(
                self.client.table("orders")
                .update({
                    "courier_id": courier_id,
                    "courier_assigned_at": _utc_now_iso(),
                })
                .eq("id", order_id)
                .not_.in_("status", ["delivered", "cancelled"])
                .execute
            )
            return bool(res.data)
        except Exception:
            logger.exception(f"assign_courier({order_id}, {courier_id}) failed")
            raise

    async def unassign_courier(self, order_id: str, courier_id: int) -> bool:
        try:
            res = await self._run_sync(
                self.client.table("orders")
                .update({"courier_id": None, "courier_assigned_at": None})
                .eq("id", order_id)
                .eq("courier_id", courier_id)
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"unassign_courier({order_id}, {courier_id}) failed: {e}")
            return False

    async def get_order_for_courier_notification(self, order_id: str):
        try:
            res = await self._run_sync(
                self.client.table("orders")
                .select(
                    "id,user_id,status,courier_id,total,subtotal,delivery_fee,discount,items,delivery_address,location,note,"
                    "payment_method,payment_status,customer_name,customer_phone,order_source,"
                    "users!orders_user_id_fkey(full_name,username,phone)"
                )
                .eq("id", order_id)
                .limit(1)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception:
            logger.exception("get_order_for_courier_notification(%s) failed", order_id)
            raise

    async def get_courier_daily_stats(self, courier_id: int):
        try:
            today_start = datetime.now(TASHKENT_TZ).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
            res = await self._run_sync(
                self.client.table("orders")
                .select("id,total,delivery_fee,payment_method,payment_status,status,created_at")
                .eq("courier_id", courier_id)
                .gte("created_at", today_start)
                .execute
            )
            orders = res.data or []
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
            res = await self._run_sync(
                self.client.table("orders")
                .select("*, users!orders_user_id_fkey(full_name, username, phone)")
                .eq("courier_id", courier_id)
                .in_("status", ["confirmed", "cooking", "delivering"])
                .order("created_at", desc=True)
                .execute
            )
            return res.data if res.data else []
        except Exception:
            logger.exception(f"get_courier_orders({courier_id}) failed")
            raise

    async def update_order_status_as_courier(self, order_id: str, courier_id: int, status: str) -> bool:
        if status not in ("delivering", "delivered"):
            return False
        try:
            order = await self.get_order_by_id(order_id)
            if not order or int(order.get("courier_id") or 0) != int(courier_id):
                return False
            if order.get("status") in ("delivered", "cancelled"):
                return False

            updates: dict = {"status": status}
            if (
                status == "delivered"
                and str(order.get("payment_method") or "cash").lower() == "cash"
                and order.get("payment_status") != "paid"
            ):
                updates["payment_status"] = "paid"
                updates["payment_confirmed_at"] = _utc_now_iso()

            res = await self._run_sync(
                self.client.table("orders")
                .update(updates)
                .eq("id", order_id)
                .eq("courier_id", courier_id)
                .not_.in_("status", ["delivered", "cancelled"])
                .execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"update_order_status_as_courier({order_id}, {courier_id}, {status}) failed: {e}")
            return False

    # ADMIN: USERS
    async def get_all_users(self, search=None, limit: int = 50, offset: int = 0):
        try:
            limit = max(1, min(int(limit), 500))
            offset = max(0, int(offset))
            query = self.client.table("users").select("*").order("created_at", desc=True)
            if search:
                safe_search = _sanitize_postgrest_search(search)
                if safe_search:
                    query = query.or_(
                        f"full_name.ilike.%{safe_search}%,"
                        f"username.ilike.%{safe_search}%,"
                        f"phone.ilike.%{safe_search}%"
                    )
            res = await self._run_sync(query.range(offset, offset + limit - 1).execute)
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"get_all_users(search={search!r}) failed: {e}")
            return []

    async def get_all_active_user_ids(self) -> list[int]:
        """Fetches ALL unblocked Telegram user IDs (> 0) across all pages for full broadcast delivery."""
        try:
            rows = await self._fetch_all(
                lambda: self.client.table("users")
                .select("id")
                .gt("id", 0)
                .eq("is_blocked", False)
                .order("id")
            )
            return [int(r["id"]) for r in rows if r.get("id") is not None and int(r["id"]) > 0]
        except Exception as e:
            logger.error(f"get_all_active_user_ids failed: {e}")
            return []

    # WEB AUTH NONCES (Stage 1 Telegram deep-link phone verification)
    async def create_web_auth_nonce(self, row: dict) -> dict | None:
        try:
            res = await self._run_sync(self.client.table("web_auth_nonces").insert(row).execute)
            return res.data[0] if res.data else row
        except Exception as e:
            logger.error(f"create_web_auth_nonce failed: {e}")
            return None

    async def get_web_auth_nonce(self, nonce: str) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("web_auth_nonces").select("*").eq("nonce", nonce).limit(1).execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"get_web_auth_nonce failed: {e}")
            return None

    async def mark_web_nonce_bot_started(self, nonce: str, telegram_user_id: int) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            res = await self._run_sync(
                self.client.table("web_auth_nonces")
                .update({"telegram_user_id": int(telegram_user_id), "status": "bot_started"})
                .eq("nonce", nonce)
                .in_("status", ["pending", "bot_started"])
                .gt("expires_at", now_iso)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"mark_web_nonce_bot_started failed: {e}")
            return None

    async def get_latest_started_web_nonce_for_user(self, telegram_user_id: int) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            res = await self._run_sync(
                self.client.table("web_auth_nonces")
                .select("*")
                .eq("telegram_user_id", int(telegram_user_id))
                .eq("status", "bot_started")
                .gt("expires_at", now_iso)
                .order("created_at", desc=True)
                .limit(1)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"get_latest_started_web_nonce_for_user failed: {e}")
            return None

    async def verify_web_auth_nonce(self, nonce: str, telegram_user_id: int, verified_phone: str) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            res = await self._run_sync(
                self.client.table("web_auth_nonces")
                .update({
                    "status": "verified",
                    "verified_phone": verified_phone,
                    "verified_at": now_iso,
                })
                .eq("nonce", nonce)
                .eq("telegram_user_id", int(telegram_user_id))
                .eq("status", "bot_started")
                .gt("expires_at", now_iso)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"verify_web_auth_nonce failed: {e}")
            return None

    async def claim_web_auth_nonce(self, nonce: str) -> dict | None:
        try:
            now_iso = _utc_now_iso()
            res = await self._run_sync(
                self.client.table("web_auth_nonces")
                .update({"status": "claimed", "claimed_at": now_iso})
                .eq("nonce", nonce)
                .eq("status", "verified")
                .gt("expires_at", now_iso)
                .execute
            )
            return res.data[0] if res.data else None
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
            query = self.client.table("web_auth_nonces").select("nonce", count="exact").gte("created_at", since_iso)
            if phone:
                query = query.eq("expected_phone", phone)
            if client_ip:
                query = query.eq("client_ip", client_ip)
            res = await self._run_sync(query.limit(1).execute)
            return int(res.count or 0)
        except Exception as e:
            logger.warning(f"count_web_nonces_since failed: {e}")
            return 0

    async def update_user_block(self, user_id: int, is_blocked: bool):
        try:
            res = await self._run_sync(
                self.client.table("users").update({"is_blocked": is_blocked}).eq("id", user_id).execute
            )
            return bool(res.data)
        except Exception as e:
            logger.error(f"update_user_block({user_id}, {is_blocked}) failed: {e}")
            return False

    # ADMIN: COUPONS
    async def get_all_coupons(self):
        try:
            res = await self._run_sync(self.client.table("coupons").select("*").order("created_at", desc=True).execute)
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"get_all_coupons() failed: {e}")
            return []

    async def create_coupon(self, data: dict):
        try:
            res = await self._run_sync(self.client.table("coupons").insert(data).execute)
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"create_coupon({data!r}) failed: {e}")
            return None

    async def delete_coupon(self, coupon_id: str):
        try:
            res = await self._run_sync(self.client.table("coupons").delete().eq("id", coupon_id).execute)
            return bool(res.data)
        except Exception as e:
            logger.error(f"delete_coupon({coupon_id}) failed: {e}")
            return False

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
                query = self.client.table("categories").select("*").eq("is_deleted", False)
                if active_only:
                    query = query.eq("is_active", True)
                res = await self._run_sync(query.order("sort_order").execute)
                data = res.data if res.data else []
                self._categories_cache[cache_key] = data
                return data
            except Exception as e:
                logger.error(f"Error get_categories: {e}")
                return []

    async def get_category(self, category_id: str):
        try:
            res = await self._run_sync(
                self.client.table("categories")
                .select("*")
                .eq("id", category_id)
                .eq("is_deleted", False)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error get_category: {e}")
            return None

    # CODE SYSTEM
    async def generate_product_code(self, category_code: str) -> str | None:
        try:
            res = await self._run_sync(
                self.client.rpc("generate_product_code", {"p_category_code": category_code.upper()}).execute
            )
            return res.data if res.data else None
        except Exception as e:
            logger.error(f"Error generate_product_code: {e}")
            return None

    # RELATIONAL IMAGE ARCHITECTURE HELPERS
    async def get_menu_item_by_short_id(self, short_id: str) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("menu_items")
                .select("*")
                .eq("is_deleted", False)
                .like("id", f"{short_id}%")
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error get_menu_item_by_short_id: {e}")
            return None

    async def get_menu_item_by_product_code(self, product_code: str) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("menu_items")
                .select("*")
                .eq("product_code", product_code)
                .eq("is_deleted", False)
                .execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error get_menu_item_by_product_code: {e}")
            return None

    async def insert_image_record(self, record: dict) -> dict | None:
        try:
            res = await self._run_sync(
                self.client.table("menu_item_images").insert(record).execute
            )
            return res.data[0] if res.data else None
        except Exception as e:
            logger.error(f"Error insert_image_record: {e}")
            return None

    async def archive_active_images(self, menu_item_id: str) -> list[dict]:
        try:
            res = await self._run_sync(
                self.client.table("menu_item_images")
                .update({
                    "is_active": False,
                    "is_archived": True,
                    "archived_at": _utc_now_iso(),
                })
                .eq("menu_item_id", menu_item_id)
                .eq("is_active", True)
                .eq("is_deleted", False)
                .execute
            )
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"Error archive_active_images: {e}")
            return []

    async def update_menu_item_image_urls(self, item_id: str, image_url: str, thumb_url: str) -> bool:
        try:
            res = await self._run_sync(
                self.client.table("menu_items")
                .update({
                    "image_url": image_url,
                    "image_thumb_url": thumb_url,
                    "image_updated_at": _utc_now_iso(),
                })
                .eq("id", item_id)
                .execute
            )
            self.invalidate_menu_cache()
            return bool(res.data)
        except Exception as e:
            logger.error(f"Error update_menu_item_image_urls: {e}")
            return False

    async def get_archived_images_older_than(self, days: int) -> list[dict]:
        try:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            res = await self._run_sync(
                self.client.table("menu_item_images")
                .select("*")
                .eq("is_archived", True)
                .eq("is_deleted", False)
                .lt("archived_at", cutoff)
                .execute
            )
            return res.data if res.data else []
        except Exception as e:
            logger.error(f"Error get_archived_images_older_than: {e}")
            return []

    async def delete_image_records(self, image_ids: list[str]) -> bool:
        try:
            await self._run_sync(
                self.client.table("menu_item_images")
                .update({
                    "is_deleted": True,
                    "deleted_at": _utc_now_iso(),
                })
                .in_("id", image_ids)
                .execute
            )
            return True
        except Exception as e:
            logger.error(f"Error delete_image_records: {e}")
            return False

    # BACKWARD COMPATIBILITY ALIASES
    async def get_all_orders(self, status: str = None):
        return await self.get_admin_orders(status=status)

    async def block_user(self, user_id: int):
        return await self.update_user_block(user_id, True)

    async def unblock_user(self, user_id: int):
        return await self.update_user_block(user_id, False)


db = DatabaseManager()
