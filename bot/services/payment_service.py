import base64
import hashlib
import hmac
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Optional, Tuple
from urllib.parse import quote

from bot.config import config
from bot.database import db

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─── PAYME ERROR CODES ───────────────────────────────────────────────────────
class PaymeError:
    INVALID_AMOUNT = -31001
    TRANSACTION_NOT_FOUND = -31003
    UNABLE_TO_PERFORM = -31008
    ORDER_NOT_FOUND = -31050
    ALREADY_DONE = -31060
    PENDING = -31051
    AUTH_ERROR = -32504
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602


# ─── CLICK ERROR CODES ───────────────────────────────────────────────────────
class ClickError:
    SUCCESS = 0
    SIGN_CHECK_FAILED = -1
    INCORRECT_AMOUNT = -2
    ACTION_NOT_FOUND = -3
    ALREADY_PAID = -4
    ORDER_NOT_FOUND = -5
    TRANSACTION_NOT_FOUND = -6
    UPDATE_FAILED = -7
    REQUEST_ERROR = -8
    TRANSACTION_CANCELLED = -9


class PaymentService:
    """Click va Payme to'lov tizimlari uchun fail-closed biznes-mantiq va xavfsizlik servisi."""

    @staticmethod
    def get_provider_availability(settings: dict) -> dict[str, bool]:
        return {
            "cash": True,
            "click": bool(
                settings.get("click_service_id")
                and settings.get("click_merchant_id")
                and settings.get("click_secret_key")
            ),
            "payme": bool(
                settings.get("payme_merchant_id")
                and settings.get("payme_secret_key")
            ),
        }

    @classmethod
    def validate_method_enabled(cls, payment_method: str, settings: dict) -> str | None:
        availability = cls.get_provider_availability(settings)
        if payment_method not in availability:
            return "Noto'g'ri to'lov usuli"
        if payment_method == "click" and not availability["click"]:
            return "Click to'lovi hozircha ulanmagan"
        if payment_method == "payme" and not availability["payme"]:
            return "Payme to'lovi hozircha ulanmagan"
        return None

    # ── 1. To'lov havolalarini generatsiya qilish ───────────────────────────
    @staticmethod
    async def generate_payment_url(
        order_id: str,
        provider: str,
        total_sum: int,
        return_url: str = "",
        include_payme_callback: bool = False,
        lang: str = "uz",
    ) -> str:
        settings = await db.get_click_and_payme_settings()
        provider = provider.lower().strip()

        if provider == "click":
            service_id = settings.get("click_service_id")
            merchant_id = settings.get("click_merchant_id")
            if not service_id or not merchant_id:
                logger.warning("Click merchant sozlamalari (service_id / merchant_id) kiritilmagan")
                return ""

            ret_url = quote(return_url or config.MINI_APP_URL or "", safe="")
            tx_param = quote(str(order_id), safe="")
            return (
                f"https://my.click.uz/services/pay"
                f"?service_id={quote(str(service_id), safe='')}"
                f"&merchant_id={quote(str(merchant_id), safe='')}"
                f"&amount={int(total_sum)}"
                f"&transaction_param={tx_param}"
                f"&return_url={ret_url}"
            )

        elif provider == "payme":
            merchant_id = settings.get("payme_merchant_id")
            test_mode = settings.get("payme_test_mode", True)
            if not merchant_id:
                logger.warning("Payme merchant sozlamasi (payme_merchant_id) kiritilmagan")
                return ""

            amount_tiyin = int(total_sum) * 100
            raw_param = f"m={merchant_id};ac.order_id={order_id};a={amount_tiyin}"
            if include_payme_callback and return_url:
                clean_lang = lang if lang in ("uz", "ru", "en") else "uz"
                raw_param += f";l={clean_lang};c={return_url}"
            encoded_param = base64.b64encode(raw_param.encode("utf-8")).decode("utf-8")

            base_domain = "https://test.paycom.uz" if test_mode else "https://checkout.paycom.uz"
            return f"{base_domain}/{encoded_param}"

        return ""

    # ── 2. CLICK METODLARI ───────────────────────────────────────────────────
    @staticmethod
    def _verify_click_signature(data: dict, secret_key: str, is_complete: bool = False) -> bool:
        """Click so'rovining MD5 imzosini fail-closed tarzda tekshiradi."""
        if not secret_key:
            return False

        click_trans_id = str(data.get("click_trans_id", ""))
        service_id = str(data.get("service_id", ""))
        merchant_trans_id = str(data.get("merchant_trans_id", ""))
        amount = str(data.get("amount", ""))
        action = str(data.get("action", ""))
        sign_time = str(data.get("sign_time", ""))
        sign_string = str(data.get("sign_string", ""))

        if not (click_trans_id and service_id and merchant_trans_id and sign_time and sign_string):
            return False

        if is_complete:
            merchant_prepare_id = str(data.get("merchant_prepare_id", ""))
            raw = f"{click_trans_id}{service_id}{secret_key}{merchant_trans_id}{merchant_prepare_id}{amount}{action}{sign_time}"
        else:
            raw = f"{click_trans_id}{service_id}{secret_key}{merchant_trans_id}{amount}{action}{sign_time}"

        digest = hashlib.md5(raw.encode("utf-8")).hexdigest()
        return hmac.compare_digest(digest.lower(), sign_string.lower())

    @classmethod
    async def process_click_prepare(cls, data: dict) -> dict:
        click_trans_id = str(data.get("click_trans_id", ""))
        merchant_trans_id = str(data.get("merchant_trans_id", ""))
        amount_raw = data.get("amount")
        action = data.get("action")

        settings = await db.get_click_and_payme_settings()
        secret_key = settings.get("click_secret_key", "")
        expected_service_id = settings.get("click_service_id", "")

        # 1. Fail-closed imzo va service_id tekshiruvi
        if not secret_key or not cls._verify_click_signature(data, secret_key, is_complete=False):
            logger.warning(f"Click Prepare: Imzo mos kelmadi yoki kalit sozlanmagan (order: {merchant_trans_id})")
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.SIGN_CHECK_FAILED,
                "error_note": "SIGN CHECK FAILED",
            }

        if expected_service_id and str(data.get("service_id", "")) != str(expected_service_id):
            logger.warning(f"Click Prepare: service_id mos kelmadi ({data.get('service_id')})")
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.REQUEST_ERROR,
                "error_note": "Invalid service_id",
            }

        # 2. Action tekshirish (0 = Prepare)
        if str(action) != "0":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ACTION_NOT_FOUND,
                "error_note": "Action not found",
            }

        # 3. Buyurtmani topish
        order = await db.get_order_by_id(merchant_trans_id)
        if not order:
            logger.warning(f"Click Prepare: Buyurtma topilmadi ({merchant_trans_id})")
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ORDER_NOT_FOUND,
                "error_note": "Order not found",
            }

        # 4. Buyurtma holatini tekshirish
        if order.get("status") == "cancelled":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_CANCELLED,
                "error_note": "Order is cancelled",
            }

        if order.get("payment_status") == "paid":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ALREADY_PAID,
                "error_note": "Already paid",
            }

        # 5. Summani tekshirish
        try:
            req_amount_float = float(amount_raw)
            if not req_amount_float.is_integer():
                req_amount = -1
            else:
                req_amount = int(req_amount_float)
        except (ValueError, TypeError):
            req_amount = -1

        order_total = int(float(order.get("total", 0)))
        if req_amount <= 0 or req_amount != order_total:
            logger.warning(f"Click Prepare: Summa mos kelmadi ({req_amount} != {order_total})")
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.INCORRECT_AMOUNT,
                "error_note": "Incorrect parameter amount",
            }

        # 6. Tranzaksiyani yaratish yoki qaytarish
        existing_tx = await db.get_payment_transaction("click", click_trans_id)
        if existing_tx:
            if existing_tx.get("order_id") != order["id"]:
                return {
                    "click_trans_id": click_trans_id,
                    "merchant_trans_id": merchant_trans_id,
                    "error": ClickError.REQUEST_ERROR,
                    "error_note": "Transaction mismatch",
                }
            merchant_prepare_id = existing_tx.get("merchant_prepare_id") or str(existing_tx["id"])
        else:
            merchant_prepare_id = uuid.uuid4().hex[:16]
            created = await db.create_payment_transaction({
                "order_id": order["id"],
                "provider": "click",
                "transaction_id": click_trans_id,
                "merchant_prepare_id": merchant_prepare_id,
                "amount": order_total,
                "status": "prepared",
                "raw_payload": data,
            })
            if not created:
                return {
                    "click_trans_id": click_trans_id,
                    "merchant_trans_id": merchant_trans_id,
                    "error": ClickError.UPDATE_FAILED,
                    "error_note": "Could not store transaction",
                }

        return {
            "click_trans_id": click_trans_id,
            "merchant_trans_id": merchant_trans_id,
            "merchant_prepare_id": merchant_prepare_id,
            "error": ClickError.SUCCESS,
            "error_note": "Success",
        }

    @classmethod
    async def process_click_complete(cls, data: dict) -> Tuple[dict, Optional[dict]]:
        click_trans_id = str(data.get("click_trans_id", ""))
        merchant_trans_id = str(data.get("merchant_trans_id", ""))
        merchant_prepare_id = str(data.get("merchant_prepare_id", ""))
        error = data.get("error")

        settings = await db.get_click_and_payme_settings()
        secret_key = settings.get("click_secret_key", "")
        expected_service_id = settings.get("click_service_id", "")

        # 1. Fail-closed imzo va service_id tekshiruvi
        if not secret_key or not cls._verify_click_signature(data, secret_key, is_complete=True):
            logger.warning(f"Click Complete: Imzo xato yoki kalit sozlanmagan ({merchant_trans_id})")
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.SIGN_CHECK_FAILED,
                "error_note": "SIGN CHECK FAILED",
            }, None

        if expected_service_id and str(data.get("service_id", "")) != str(expected_service_id):
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.REQUEST_ERROR,
                "error_note": "Invalid service_id",
            }, None

        if str(data.get("action", "1")) != "1":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ACTION_NOT_FOUND,
                "error_note": "Action not found",
            }, None

        # 2. Tranzaksiyani topish va prepare parametrlari bilan solishtirish
        tx = await db.get_payment_transaction("click", click_trans_id)
        if not tx:
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_NOT_FOUND,
                "error_note": "Transaction not found",
            }, None

        if str(tx.get("order_id", "")).lstrip("#") != merchant_trans_id.lstrip("#"):
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ORDER_NOT_FOUND,
                "error_note": "Order mismatch",
            }, None

        expected_prepare_id = str(tx.get("merchant_prepare_id") or tx.get("id") or "")
        if not merchant_prepare_id or not hmac.compare_digest(merchant_prepare_id, expected_prepare_id):
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_NOT_FOUND,
                "error_note": "Invalid merchant_prepare_id",
            }, None

        if data.get("amount") is not None:
            try:
                if int(float(data.get("amount"))) != int(tx.get("amount", 0)):
                    return {
                        "click_trans_id": click_trans_id,
                        "merchant_trans_id": merchant_trans_id,
                        "error": ClickError.INCORRECT_AMOUNT,
                        "error_note": "Incorrect parameter amount",
                    }, None
            except (ValueError, TypeError):
                return {
                    "click_trans_id": click_trans_id,
                    "merchant_trans_id": merchant_trans_id,
                    "error": ClickError.INCORRECT_AMOUNT,
                    "error_note": "Incorrect parameter amount",
                }, None

        # 3. Click tomonda bekor qilingan bo'lsa
        try:
            err_code = int(error or 0)
        except (ValueError, TypeError):
            err_code = 0

        if err_code < 0:
            await db.update_payment_transaction("click", click_trans_id, {
                "status": "cancelled",
                "cancel_reason": err_code,
                "cancel_time": _utc_now_iso(),
            })
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_CANCELLED,
                "error_note": "Transaction cancelled",
            }, None

        if tx.get("status") == "cancelled":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_CANCELLED,
                "error_note": "Transaction cancelled",
            }, None

        # 4. Idempotency: allaqachon to'langan bo'lsa
        if tx.get("status") == "paid":
            order = await db.get_order_by_id(tx["order_id"])
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "merchant_confirm_id": merchant_prepare_id,
                "error": ClickError.SUCCESS,
                "error_note": "Success",
            }, None

        order = await db.get_order_by_id(tx["order_id"])
        if not order:
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ORDER_NOT_FOUND,
                "error_note": "Order not found",
            }, None
        if order.get("status") == "cancelled":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_CANCELLED,
                "error_note": "Order is cancelled",
            }, None

        # 5. Muvaffaqiyatli to'lovni saqlash
        now_iso = _utc_now_iso()
        await db.update_payment_transaction("click", click_trans_id, {
            "status": "paid",
            "perform_time": now_iso,
            "raw_payload": data,
        })
        await db.mark_order_paid(order["id"], "click", click_trans_id)

        order = await db.get_order_by_id(order["id"])
        logger.info(f"Click to'lov muvaffaqiyatli qabul qilindi: Order #{order['id']}, ClickTx #{click_trans_id}")

        return {
            "click_trans_id": click_trans_id,
            "merchant_trans_id": merchant_trans_id,
            "merchant_confirm_id": merchant_prepare_id,
            "error": ClickError.SUCCESS,
            "error_note": "Success",
        }, order

    # ── 3. PAYME METODLARI (JSON-RPC 2.0) ───────────────────────────────────
    @staticmethod
    def verify_payme_auth(auth_header: str, secret_key: str) -> bool:
        """Payme Basic Auth tekshiruvi (fail-closed)."""
        if not secret_key:
            return False
        if not auth_header or not auth_header.startswith("Basic "):
            return False
        try:
            encoded = auth_header[6:].strip()
            decoded = base64.b64decode(encoded).decode("utf-8")
            parts = decoded.split(":", 1)
            if len(parts) == 2 and parts[0] == "Paycom":
                return hmac.compare_digest(parts[1], secret_key)
            return False
        except Exception:
            return False

    @classmethod
    async def process_payme_rpc(cls, payload: dict, auth_header: str) -> Tuple[dict, Optional[dict]]:
        rpc_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}

        settings = await db.get_click_and_payme_settings()
        secret_key = settings.get("payme_secret_key", "")

        # 1. Fail-closed Auth tekshiruvi
        if not secret_key or not cls.verify_payme_auth(auth_header, secret_key):
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {
                    "code": PaymeError.AUTH_ERROR,
                    "message": "Insufficient privilege to perform this method",
                },
            }, None

        paid_order = None
        try:
            if method == "CheckPerformTransaction":
                result = await cls._payme_check_perform_transaction(params)
            elif method == "CreateTransaction":
                result = await cls._payme_create_transaction(params)
            elif method == "PerformTransaction":
                result, paid_order = await cls._payme_perform_transaction(params)
            elif method == "CancelTransaction":
                result = await cls._payme_cancel_transaction(params)
            elif method == "CheckTransaction":
                result = await cls._payme_check_transaction(params)
            elif method == "GetStatement":
                result = await cls._payme_get_statement(params)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {
                        "code": PaymeError.METHOD_NOT_FOUND,
                        "message": f"Method '{method}' not found",
                    },
                }, None

            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": result,
            }, paid_order

        except PaymeException as pe:
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {
                    "code": pe.code,
                    "message": pe.message,
                    "data": pe.data,
                },
            }, None
        except Exception as e:
            logger.exception(f"Payme RPC kutilmagan xatolik: {e}")
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {
                    "code": PaymeError.UNABLE_TO_PERFORM,
                    "message": "Internal server error",
                },
            }, None

    @classmethod
    async def _payme_check_perform_transaction(cls, params: dict) -> dict:
        account = params.get("account") or {}
        order_id = str(account.get("order_id", "")).strip()
        amount_tiyin = params.get("amount")

        order = await db.get_order_by_id(order_id)
        if not order:
            raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi", "order_id")

        if order.get("status") == "cancelled":
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Buyurtma bekor qilingan")

        if order.get("payment_status") == "paid":
            raise PaymeException(PaymeError.ALREADY_DONE, "Buyurtma allaqachon to'langan")

        order_total_tiyin = int(float(order.get("total", 0))) * 100
        if int(amount_tiyin or 0) <= 0 or int(amount_tiyin or 0) != order_total_tiyin:
            raise PaymeException(PaymeError.INVALID_AMOUNT, "Noto'g'ri to'lov summasi", "amount")

        return {"allow": True}

    @classmethod
    async def _payme_create_transaction(cls, params: dict) -> dict:
        trans_id = str(params.get("id", "")).strip()
        time_ms = int(params.get("time") or int(time.time() * 1000))
        amount_tiyin = int(params.get("amount") or 0)
        account = params.get("account") or {}
        order_id = str(account.get("order_id", "")).strip()

        if not trans_id:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Transaction id required", "id")

        tx = await db.get_payment_transaction("payme", trans_id)
        if tx:
            if str(tx.get("order_id", "")).lstrip("#") != order_id.lstrip("#"):
                raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma mos kelmadi", "order_id")
            if int(tx.get("amount", 0)) * 100 != amount_tiyin:
                raise PaymeException(PaymeError.INVALID_AMOUNT, "Noto'g'ri to'lov summasi", "amount")

            tx_status = tx.get("status")
            tx_created_ms = int(datetime.fromisoformat(tx["created_at"].replace("Z", "+00:00")).timestamp() * 1000)

            if tx_status == "created":
                if int(time.time() * 1000) - tx_created_ms > 43_200_000:
                    await db.update_payment_transaction("payme", trans_id, {
                        "status": "cancelled",
                        "cancel_reason": 4,
                        "cancel_time": _utc_now_iso(),
                    })
                    raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya vaqti tugagan")
                return {
                    "create_time": tx_created_ms,
                    "transaction": str(tx["id"]),
                    "state": 1,
                }
            elif tx_status == "paid":
                return {
                    "create_time": tx_created_ms,
                    "transaction": str(tx["id"]),
                    "state": 2,
                }
            else:
                raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya bekor qilingan")

        await cls._payme_check_perform_transaction(params)

        order = await db.get_order_by_id(order_id)
        if order:
            active_other = await db.get_active_order_transaction(order["id"], "payme")
            if active_other and active_other.get("transaction_id") != trans_id:
                raise PaymeException(PaymeError.PENDING, "Buyurtma uchun boshqa tranzaksiya kutilmoqda")

        created_tx = await db.create_payment_transaction({
            "order_id": order["id"] if order else order_id,
            "provider": "payme",
            "transaction_id": trans_id,
            "amount": amount_tiyin // 100,
            "status": "created",
            "raw_payload": params,
        })
        if not created_tx:
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya saqlab bo'lmadi")

        return {
            "create_time": time_ms,
            "transaction": str(created_tx["id"]),
            "state": 1,
        }

    @classmethod
    async def _payme_perform_transaction(cls, params: dict) -> Tuple[dict, Optional[dict]]:
        trans_id = str(params.get("id", ""))
        tx = await db.get_payment_transaction("payme", trans_id)
        if not tx:
            raise PaymeException(PaymeError.TRANSACTION_NOT_FOUND, "Tranzaksiya topilmadi")

        tx_status = tx.get("status")
        now_ms = int(time.time() * 1000)
        order_id = tx.get("order_id")

        if tx_status == "paid":
            perform_ms = (
                int(datetime.fromisoformat(tx["perform_time"].replace("Z", "+00:00")).timestamp() * 1000)
                if tx.get("perform_time")
                else now_ms
            )
            return {
                "transaction": str(tx["id"]),
                "perform_time": perform_ms,
                "state": 2,
            }, None  # Do not re-send duplicate Telegram notifications on Payme retries

        if tx_status != "created":
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya to'lovga tayyor emas")

        tx_created_ms = int(datetime.fromisoformat(tx["created_at"].replace("Z", "+00:00")).timestamp() * 1000)
        if now_ms - tx_created_ms > 43_200_000:
            await db.update_payment_transaction("payme", trans_id, {
                "status": "cancelled",
                "cancel_reason": 4,
                "cancel_time": _utc_now_iso(),
            })
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya vaqti tugagan")

        order = await db.get_order_by_id(order_id)
        if not order or order.get("status") == "cancelled":
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Buyurtma bekor qilingan")

        now_iso = _utc_now_iso()
        await db.update_payment_transaction("payme", trans_id, {
            "status": "paid",
            "perform_time": now_iso,
        })
        await db.mark_order_paid(order["id"], "payme", trans_id)

        order = await db.get_order_by_id(order["id"])
        logger.info(f"Payme to'lov muvaffaqiyatli qabul qilindi: Order #{order_id}, PaymeTx #{trans_id}")

        return {
            "transaction": str(tx["id"]),
            "perform_time": now_ms,
            "state": 2,
        }, order

    @classmethod
    async def _payme_cancel_transaction(cls, params: dict) -> dict:
        trans_id = str(params.get("id", ""))
        reason = int(params.get("reason") or 0)
        now_ms = int(time.time() * 1000)

        tx = await db.get_payment_transaction("payme", trans_id)
        if not tx:
            raise PaymeException(PaymeError.TRANSACTION_NOT_FOUND, "Tranzaksiya topilmadi")

        tx_status = tx.get("status")
        if tx_status == "cancelled":
            cancel_ms = (
                int(datetime.fromisoformat(tx["cancel_time"].replace("Z", "+00:00")).timestamp() * 1000)
                if tx.get("cancel_time")
                else now_ms
            )
            state = -2 if tx.get("perform_time") else -1
            return {
                "transaction": str(tx["id"]),
                "cancel_time": cancel_ms,
                "state": state,
            }

        was_paid = tx_status == "paid"
        state = -2 if was_paid else -1
        now_iso = _utc_now_iso()
        await db.update_payment_transaction("payme", trans_id, {
            "status": "cancelled",
            "cancel_reason": reason,
            "cancel_time": now_iso,
        })
        if was_paid and tx.get("order_id"):
            await db.mark_order_payment_cancelled(tx["order_id"])

        return {
            "transaction": str(tx["id"]),
            "cancel_time": now_ms,
            "state": state,
        }

    @classmethod
    async def _payme_check_transaction(cls, params: dict) -> dict:
        trans_id = str(params.get("id", ""))
        tx = await db.get_payment_transaction("payme", trans_id)
        if not tx:
            raise PaymeException(PaymeError.TRANSACTION_NOT_FOUND, "Tranzaksiya topilmadi")

        create_ms = int(datetime.fromisoformat(tx["created_at"].replace("Z", "+00:00")).timestamp() * 1000)
        perform_ms = (
            int(datetime.fromisoformat(tx["perform_time"].replace("Z", "+00:00")).timestamp() * 1000)
            if tx.get("perform_time")
            else 0
        )
        cancel_ms = (
            int(datetime.fromisoformat(tx["cancel_time"].replace("Z", "+00:00")).timestamp() * 1000)
            if tx.get("cancel_time")
            else 0
        )

        status = tx.get("status")
        if status == "created":
            state = 1
        elif status == "paid":
            state = 2
        elif status == "cancelled":
            state = -2 if perform_ms > 0 else -1
        else:
            state = -1

        return {
            "create_time": create_ms,
            "perform_time": perform_ms,
            "cancel_time": cancel_ms,
            "transaction": str(tx["id"]),
            "state": state,
            "reason": tx.get("cancel_reason"),
        }

    @classmethod
    async def _payme_get_statement(cls, params: dict) -> dict:
        from_ms = int(params.get("from") or 0)
        to_ms = int(params.get("to") or int(time.time() * 1000))
        from_iso = datetime.fromtimestamp(from_ms / 1000, tz=timezone.utc).isoformat()
        to_iso = datetime.fromtimestamp(to_ms / 1000, tz=timezone.utc).isoformat()

        try:
            res = await db._run_sync(
                db.client.table("payment_transactions")
                .select("*")
                .eq("provider", "payme")
                .gte("created_at", from_iso)
                .lte("created_at", to_iso)
                .execute
            )
            transactions_list = []
            for row in (res.data or []):
                c_ms = int(datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).timestamp() * 1000)
                p_ms = (
                    int(datetime.fromisoformat(row["perform_time"].replace("Z", "+00:00")).timestamp() * 1000)
                    if row.get("perform_time")
                    else 0
                )
                cn_ms = (
                    int(datetime.fromisoformat(row["cancel_time"].replace("Z", "+00:00")).timestamp() * 1000)
                    if row.get("cancel_time")
                    else 0
                )
                st = 1 if row["status"] == "created" else (2 if row["status"] == "paid" else (-2 if p_ms > 0 else -1))
                transactions_list.append({
                    "id": row["transaction_id"],
                    "time": c_ms,
                    "amount": int(row["amount"]) * 100,
                    "account": {"order_id": row["order_id"]},
                    "create_time": c_ms,
                    "perform_time": p_ms,
                    "cancel_time": cn_ms,
                    "transaction": str(row["id"]),
                    "state": st,
                    "reason": row.get("cancel_reason"),
                })
            return {"transactions": transactions_list}
        except Exception as e:
            logger.error(f"Payme GetStatement failed: {e}")
            return {"transactions": []}


class PaymeException(Exception):
    def __init__(self, code: int, message: str, data: str = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data
