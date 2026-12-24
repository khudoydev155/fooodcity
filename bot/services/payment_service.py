import base64
import hashlib
import hmac
import logging
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional, Tuple
from urllib.parse import quote

from bot.config import config
from bot.database import db

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_uzs_decimal(raw_val) -> Optional[int]:
    """Strict integer UZS amount parser without float truncation."""
    if raw_val is None or isinstance(raw_val, bool):
        return None
    try:
        raw_str = str(raw_val).strip()
        if not raw_str:
            return None
        dec = Decimal(raw_str)
        if not dec.is_finite() or dec <= 0 or dec != dec.to_integral_value():
            return None
        return int(dec)
    except (InvalidOperation, ValueError):
        return None


def _row_ms(row: dict, ms_field: str, iso_field: str, fallback: int = 0) -> int:
    ms_val = row.get(ms_field)
    if ms_val is not None:
        try:
            return int(ms_val)
        except (TypeError, ValueError):
            pass
    iso_val = row.get(iso_field)
    if iso_val:
        try:
            return int(datetime.fromisoformat(str(iso_val).replace("Z", "+00:00")).timestamp() * 1000)
        except Exception:
            pass
    return fallback


# ─── PAYME ERROR CODES ───────────────────────────────────────────────────────
class PaymeError:
    INVALID_AMOUNT = -31001
    TRANSACTION_NOT_FOUND = -31003
    COULD_NOT_CANCEL = -31007
    UNABLE_TO_PERFORM = -31008
    ORDER_NOT_FOUND = -31050
    PENDING = -31051
    ALREADY_DONE = -31060
    AUTH_ERROR = -32504
    SYSTEM_ERROR = -32400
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
    """Click va Payme to'lov tizimlari uchun fail-closed, atomar biznes-mantiq va xavfsizlik servisi."""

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
        clean_total = int(total_sum or 0)
        if clean_total <= 0:
            return ""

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
                f"&amount={clean_total}"
                f"&transaction_param={tx_param}"
                f"&return_url={ret_url}"
            )

        elif provider == "payme":
            merchant_id = settings.get("payme_merchant_id")
            test_mode = settings.get("payme_test_mode", True)
            if not merchant_id:
                logger.warning("Payme merchant sozlamasi (payme_merchant_id) kiritilmagan")
                return ""

            amount_tiyin = clean_total * 100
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
        click_trans_id = str(data.get("click_trans_id", "")).strip()
        merchant_trans_id = str(data.get("merchant_trans_id", "")).strip()
        amount_raw = data.get("amount")
        action = data.get("action")
        error = data.get("error")

        settings = await db.get_click_and_payme_settings()
        secret_key = settings.get("click_secret_key", "")
        expected_service_id = settings.get("click_service_id", "")

        # 1. Fail-closed imzo va service_id tekshiruvi
        if not secret_key or not cls._verify_click_signature(data, secret_key, is_complete=False):
            logger.warning("Click Prepare: Imzo mos kelmadi yoki kalit sozlanmagan (order=%s)", merchant_trans_id)
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.SIGN_CHECK_FAILED,
                "error_note": "SIGN CHECK FAILED",
            }

        if not expected_service_id or str(data.get("service_id", "")) != str(expected_service_id):
            logger.warning("Click Prepare: service_id mos kelmadi (%s)", data.get("service_id"))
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

        try:
            if int(error or 0) < 0:
                return {
                    "click_trans_id": click_trans_id,
                    "merchant_trans_id": merchant_trans_id,
                    "error": ClickError.TRANSACTION_CANCELLED,
                    "error_note": "Transaction cancelled",
                }
        except (TypeError, ValueError):
            pass

        # 3. Summani qat'iy Decimal butun UZS sifatida tekshirish
        req_amount = _parse_uzs_decimal(amount_raw)
        if req_amount is None:
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.INCORRECT_AMOUNT,
                "error_note": "Incorrect parameter amount",
            }

        # 4. Buyurtmani topib, DB darajasida FOR UPDATE bilan atomar prepare qilish
        order = await db.get_order_by_id(merchant_trans_id)
        if not order:
            logger.warning("Click Prepare: Buyurtma topilmadi (%s)", merchant_trans_id)
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ORDER_NOT_FOUND,
                "error_note": "Order not found",
            }

        # Raqamli merchant_prepare_id (Click qat'iy integer/raqamli formatni kutishi mumkin)
        numeric_prepare_id = str(int.from_bytes(uuid.uuid4().bytes[:6], "big") % 900_000_000_000 + 100_000_000_000)

        try:
            outcome = await db.prepare_click_transaction_atomic(
                order["id"],
                click_trans_id,
                req_amount,
                numeric_prepare_id,
                data,
            )
        except Exception as exc:
            logger.exception("Click Prepare DB error for order %s: %s", order["id"], exc)
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.UPDATE_FAILED,
                "error_note": "Could not store transaction",
            }

        if not outcome or not outcome.get("success"):
            code = (outcome or {}).get("code", "")
            if code == "ORDER_NOT_FOUND":
                err, note = ClickError.ORDER_NOT_FOUND, "Order not found"
            elif code in ("ORDER_CANCELLED", "TX_CANCELLED"):
                err, note = ClickError.TRANSACTION_CANCELLED, "Order or transaction is cancelled"
            elif code == "ALREADY_PAID":
                err, note = ClickError.ALREADY_PAID, "Already paid"
            elif code == "INCORRECT_AMOUNT":
                err, note = ClickError.INCORRECT_AMOUNT, "Incorrect parameter amount"
            elif code in ("PROVIDER_MISMATCH", "OTHER_PROVIDER_ACTIVE", "TX_MISMATCH"):
                err, note = ClickError.REQUEST_ERROR, "Invalid payment provider or conflicting transaction"
            else:
                err, note = ClickError.UPDATE_FAILED, "Could not prepare transaction"
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": err,
                "error_note": note,
            }

        return {
            "click_trans_id": click_trans_id,
            "merchant_trans_id": merchant_trans_id,
            "merchant_prepare_id": outcome["merchant_prepare_id"],
            "error": ClickError.SUCCESS,
            "error_note": "Success",
        }

    @classmethod
    async def process_click_complete(cls, data: dict) -> Tuple[dict, Optional[dict]]:
        click_trans_id = str(data.get("click_trans_id", "")).strip()
        merchant_trans_id = str(data.get("merchant_trans_id", "")).strip()
        merchant_prepare_id = str(data.get("merchant_prepare_id", "")).strip()
        error = data.get("error")

        settings = await db.get_click_and_payme_settings()
        secret_key = settings.get("click_secret_key", "")
        expected_service_id = settings.get("click_service_id", "")

        # 1. Fail-closed imzo va service_id tekshiruvi
        if not secret_key or not cls._verify_click_signature(data, secret_key, is_complete=True):
            logger.warning("Click Complete: Imzo xato yoki kalit sozlanmagan (%s)", merchant_trans_id)
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.SIGN_CHECK_FAILED,
                "error_note": "SIGN CHECK FAILED",
            }, None

        if not expected_service_id or str(data.get("service_id", "")) != str(expected_service_id):
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.REQUEST_ERROR,
                "error_note": "Invalid service_id",
            }, None

        if str(data.get("action", "")) != "1":
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.ACTION_NOT_FOUND,
                "error_note": "Action not found",
            }, None

        # 2. Summani tekshirish
        req_amount: Optional[int] = None
        if data.get("amount") is not None:
            req_amount = _parse_uzs_decimal(data.get("amount"))
            if req_amount is None:
                return {
                    "click_trans_id": click_trans_id,
                    "merchant_trans_id": merchant_trans_id,
                    "error": ClickError.INCORRECT_AMOUNT,
                    "error_note": "Incorrect parameter amount",
                }, None

        # 3. Tranzaksiyani tekshirish (order ID va prepare_id mosligi)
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

        if req_amount is not None and req_amount != int(tx.get("amount", 0)):
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.INCORRECT_AMOUNT,
                "error_note": "Incorrect parameter amount",
            }, None

        # 4. Click tomonda bekor qilingan bo'lsa -> atomar bekor
        try:
            err_code = int(error or 0)
        except (ValueError, TypeError):
            err_code = 0

        if err_code < 0:
            cancel_res = await db.cancel_click_transaction_atomic(click_trans_id, err_code, data)
            if cancel_res.get("code") == "ALREADY_PAID":
                return {
                    "click_trans_id": click_trans_id,
                    "merchant_trans_id": merchant_trans_id,
                    "error": ClickError.ALREADY_PAID,
                    "error_note": "Already paid",
                }, None
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": ClickError.TRANSACTION_CANCELLED,
                "error_note": "Transaction cancelled",
            }, None

        # 5. Bitta DB tranzaksiya ichida FOR UPDATE bilan yakuniy tasdiq
        outcome = await db.complete_payment_atomic(
            "click",
            click_trans_id,
            expected_order_id=tx["order_id"],
            merchant_prepare_id=expected_prepare_id,
            expected_amount=req_amount,
            raw_payload=data,
        )

        if not outcome or not outcome.get("success"):
            code = (outcome or {}).get("code", "")
            if code in ("TX_NOT_FOUND", "PREPARE_MISMATCH"):
                err, note = ClickError.TRANSACTION_NOT_FOUND, "Transaction not found"
            elif code in ("ORDER_MISMATCH", "ORDER_NOT_FOUND"):
                err, note = ClickError.ORDER_NOT_FOUND, "Order not found"
            elif code == "INCORRECT_AMOUNT":
                err, note = ClickError.INCORRECT_AMOUNT, "Incorrect parameter amount"
            elif code in ("ORDER_CANCELLED", "TX_CANCELLED"):
                err, note = ClickError.TRANSACTION_CANCELLED, "Order or transaction cancelled"
            elif code == "ALREADY_PAID":
                err, note = ClickError.ALREADY_PAID, "Already paid"
            elif code == "PROVIDER_MISMATCH":
                err, note = ClickError.REQUEST_ERROR, "Provider mismatch"
            else:
                err, note = ClickError.UPDATE_FAILED, "Could not complete payment"
            return {
                "click_trans_id": click_trans_id,
                "merchant_trans_id": merchant_trans_id,
                "error": err,
                "error_note": note,
            }, None

        paid_order = None
        if not outcome.get("already_paid"):
            paid_order = await db.get_order_by_id(outcome["order_id"])
            logger.info("Click to'lov muvaffaqiyatli qabul qilindi: Order #%s, ClickTx #%s", outcome["order_id"], click_trans_id)

        return {
            "click_trans_id": click_trans_id,
            "merchant_trans_id": merchant_trans_id,
            "merchant_confirm_id": outcome.get("merchant_prepare_id") or expected_prepare_id,
            "error": ClickError.SUCCESS,
            "error_note": "Success",
        }, paid_order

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
        resp, paid_order, _ = await cls.process_payme_rpc_detailed(payload, auth_header)
        return resp, paid_order

    @classmethod
    async def process_payme_rpc_detailed(
        cls,
        payload: dict,
        auth_header: str,
    ) -> Tuple[dict, Optional[dict], Optional[dict]]:
        rpc_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}
        if not isinstance(params, dict):
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {"code": PaymeError.INVALID_PARAMS, "message": "Invalid params"},
            }, None, None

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
            }, None, None

        paid_order = None
        refunded_order = None
        try:
            if method == "CheckPerformTransaction":
                result = await cls._payme_check_perform_transaction(params)
            elif method == "CreateTransaction":
                result = await cls._payme_create_transaction(params)
            elif method == "PerformTransaction":
                result, paid_order = await cls._payme_perform_transaction(params)
            elif method == "CancelTransaction":
                result, refunded_order = await cls._payme_cancel_transaction(params)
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
                }, None, None

            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": result,
            }, paid_order, refunded_order

        except PaymeException as pe:
            err_obj: dict = {
                "code": pe.code,
                "message": pe.message,
            }
            if pe.data is not None:
                err_obj["data"] = pe.data
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": err_obj,
            }, None, None
        except Exception as e:
            logger.exception("Payme RPC kutilmagan xatolik: %s", e)
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "error": {
                    "code": PaymeError.UNABLE_TO_PERFORM,
                    "message": "Internal server error",
                },
            }, None, None

    @staticmethod
    def _parse_tiyin_int(raw_amount) -> int:
        if isinstance(raw_amount, bool) or not isinstance(raw_amount, int):
            raise PaymeException(PaymeError.INVALID_AMOUNT, "Noto'g'ri to'lov summasi", "amount")
        if raw_amount <= 0 or (raw_amount % 100) != 0:
            raise PaymeException(PaymeError.INVALID_AMOUNT, "Noto'g'ri to'lov summasi", "amount")
        return raw_amount

    @classmethod
    async def _payme_check_perform_transaction(cls, params: dict) -> dict:
        account = params.get("account") or {}
        if not isinstance(account, dict):
            raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi", "order_id")
        order_id = str(account.get("order_id", "")).strip()
        amount_tiyin = cls._parse_tiyin_int(params.get("amount"))

        order = await db.get_order_by_id(order_id)
        if not order:
            raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi", "order_id")

        if order.get("status") == "cancelled":
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Buyurtma bekor qilingan")

        if order.get("payment_status") == "paid":
            raise PaymeException(PaymeError.ALREADY_DONE, "Buyurtma allaqachon to'langan")

        if str(order.get("payment_method") or "").lower() != "payme":
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Buyurtma boshqa to'lov usulida yaratilgan")

        active_other = await db.get_active_order_transaction_any_provider(order["id"])
        if active_other:
            if active_other.get("status") == "paid":
                raise PaymeException(PaymeError.ALREADY_DONE, "Buyurtma allaqachon to'langan")
            is_stale_payme = (
                active_other.get("provider") == "payme"
                and active_other.get("status") == "created"
                and (int(time.time() * 1000) - _row_ms(active_other, "create_time_ms", "created_at")) > 43200000
            )
            if not is_stale_payme:
                raise PaymeException(PaymeError.PENDING, "Buyurtma uchun faol tranzaksiya kutilmoqda")

        order_total_tiyin = int(float(order.get("total", 0))) * 100
        if order_total_tiyin <= 0 or amount_tiyin != order_total_tiyin:
            raise PaymeException(PaymeError.INVALID_AMOUNT, "Noto'g'ri to'lov summasi", "amount")

        return {"allow": True}

    @classmethod
    async def _payme_create_transaction(cls, params: dict) -> dict:
        trans_id = str(params.get("id", "")).strip()
        if not trans_id:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Transaction id required", "id")

        raw_time = params.get("time")
        if raw_time is None:
            time_ms = int(time.time() * 1000)
        elif isinstance(raw_time, bool) or not isinstance(raw_time, int) or raw_time <= 0:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Invalid time", "time")
        else:
            time_ms = raw_time

        amount_tiyin = cls._parse_tiyin_int(params.get("amount"))
        account = params.get("account") or {}
        if not isinstance(account, dict):
            raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi", "order_id")
        order_id = str(account.get("order_id", "")).strip()

        order = await db.get_order_by_id(order_id)
        if not order:
            raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi", "order_id")

        res = await db.create_payme_transaction_atomic(
            order["id"],
            trans_id,
            amount_tiyin,
            time_ms,
            params,
        )
        if not res or not res.get("success"):
            code = (res or {}).get("code", "")
            if code == "ORDER_NOT_FOUND":
                raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi", "order_id")
            if code == "INVALID_AMOUNT":
                raise PaymeException(PaymeError.INVALID_AMOUNT, "Noto'g'ri to'lov summasi", "amount")
            if code == "ALREADY_DONE":
                raise PaymeException(PaymeError.ALREADY_DONE, "Buyurtma allaqachon to'langan")
            if code == "PENDING":
                raise PaymeException(PaymeError.PENDING, "Buyurtma uchun boshqa tranzaksiya kutilmoqda")
            if code == "TIMEOUT":
                raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya vaqti tugagan")
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiyani yaratib bo'lmadi")

        return {
            "create_time": int(res["create_time"]),
            "transaction": str(res["transaction"]),
            "state": int(res.get("state", 1)),
        }

    @classmethod
    async def _payme_perform_transaction(cls, params: dict) -> Tuple[dict, Optional[dict]]:
        trans_id = str(params.get("id", "")).strip()
        if not trans_id:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Transaction id required", "id")

        now_ms = int(time.time() * 1000)
        res = await db.complete_payment_atomic(
            "payme",
            trans_id,
            now_ms=now_ms,
            raw_payload=params,
        )

        if not res or not res.get("success"):
            code = (res or {}).get("code", "")
            if code == "TX_NOT_FOUND":
                raise PaymeException(PaymeError.TRANSACTION_NOT_FOUND, "Tranzaksiya topilmadi")
            if code == "ORDER_NOT_FOUND":
                raise PaymeException(PaymeError.ORDER_NOT_FOUND, "Buyurtma topilmadi")
            if code == "ALREADY_PAID":
                raise PaymeException(PaymeError.ALREADY_DONE, "Buyurtma allaqachon to'langan")
            if code == "TIMEOUT":
                raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiya vaqti tugagan")
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiyani amalga oshirib bo'lmadi")

        paid_order = None
        if not res.get("already_paid"):
            paid_order = await db.get_order_by_id(res["order_id"])
            logger.info("Payme to'lov muvaffaqiyatli qabul qilindi: Order #%s, PaymeTx #%s", res["order_id"], trans_id)

        return {
            "transaction": str(res["transaction"]),
            "perform_time": int(res["perform_time"]),
            "state": 2,
        }, paid_order

    @classmethod
    async def _payme_cancel_transaction(cls, params: dict) -> Tuple[dict, Optional[dict]]:
        trans_id = str(params.get("id", "")).strip()
        if not trans_id:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Transaction id required", "id")

        raw_reason = params.get("reason")
        if raw_reason is None or isinstance(raw_reason, bool):
            raise PaymeException(PaymeError.INVALID_PARAMS, "Reason required", "reason")
        try:
            reason = int(raw_reason)
        except (TypeError, ValueError) as exc:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Invalid reason", "reason") from exc

        now_ms = int(time.time() * 1000)
        res = await db.cancel_payme_transaction_atomic(trans_id, reason, now_ms=now_ms)
        if not res or not res.get("success"):
            code = (res or {}).get("code", "")
            if code == "TX_NOT_FOUND":
                raise PaymeException(PaymeError.TRANSACTION_NOT_FOUND, "Tranzaksiya topilmadi")
            if code == "COULD_NOT_CANCEL":
                raise PaymeException(
                    PaymeError.COULD_NOT_CANCEL,
                    "Buyurtma allaqachon yetkazilgan, to'lovni bekor qilib bo'lmaydi",
                )
            raise PaymeException(PaymeError.UNABLE_TO_PERFORM, "Tranzaksiyani bekor qilib bo'lmadi")

        refunded_order = None
        if res.get("was_paid") and not res.get("already_cancelled") and res.get("order_id"):
            refunded_order = await db.get_order_by_id(res["order_id"])

        return {
            "transaction": str(res["transaction"]),
            "cancel_time": int(res["cancel_time"]),
            "state": int(res["state"]),
        }, refunded_order

    @classmethod
    async def _payme_check_transaction(cls, params: dict) -> dict:
        trans_id = str(params.get("id", "")).strip()
        if not trans_id:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Transaction id required", "id")

        tx = await db.get_payment_transaction("payme", trans_id)
        if not tx:
            raise PaymeException(PaymeError.TRANSACTION_NOT_FOUND, "Tranzaksiya topilmadi")

        create_ms = _row_ms(tx, "create_time_ms", "created_at")
        perform_ms = _row_ms(tx, "perform_time_ms", "perform_time") if (tx.get("perform_time_ms") or tx.get("perform_time")) else 0
        cancel_ms = _row_ms(tx, "cancel_time_ms", "cancel_time") if (tx.get("cancel_time_ms") or tx.get("cancel_time")) else 0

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
        raw_from = params.get("from")
        raw_to = params.get("to")
        if raw_from is None or raw_to is None or isinstance(raw_from, bool) or isinstance(raw_to, bool):
            raise PaymeException(PaymeError.INVALID_PARAMS, "from and to timestamps required", "from")
        try:
            from_ms = int(raw_from)
            to_ms = int(raw_to)
        except (TypeError, ValueError) as exc:
            raise PaymeException(PaymeError.INVALID_PARAMS, "Invalid from/to range", "from") from exc

        try:
            transactions = await db._query(
                """
                SELECT * FROM payment_transactions
                WHERE provider = %s
                  AND COALESCE(create_time_ms, FLOOR(EXTRACT(EPOCH FROM created_at) * 1000)::BIGINT) >= %s
                  AND COALESCE(create_time_ms, FLOOR(EXTRACT(EPOCH FROM created_at) * 1000)::BIGINT) <= %s
                ORDER BY COALESCE(create_time_ms, FLOOR(EXTRACT(EPOCH FROM created_at) * 1000)::BIGINT) ASC
                """,
                ("payme", from_ms, to_ms),
            )
            transactions_list = []
            for row in transactions:
                c_ms = _row_ms(row, "create_time_ms", "created_at")
                p_ms = _row_ms(row, "perform_time_ms", "perform_time") if (row.get("perform_time_ms") or row.get("perform_time")) else 0
                cn_ms = _row_ms(row, "cancel_time_ms", "cancel_time") if (row.get("cancel_time_ms") or row.get("cancel_time")) else 0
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
            logger.error("Payme GetStatement failed: %s", e)
            raise PaymeException(PaymeError.SYSTEM_ERROR, "Database temporarily unavailable") from e


class PaymeException(Exception):
    def __init__(self, code: int, message: str, data: str = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data
