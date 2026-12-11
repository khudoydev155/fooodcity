"""
Authoritative server-side order pricing & quote calculator.

Mirrors the exact rules enforced by `bot/database.py:create_order` and the
`create_order_atomic` PostgreSQL function so web quotes and created orders match
bit-for-bit:
  - Items validated strictly against live DB menu prices and availability
  - Delivery fee: config.DELIVERY_FEE for delivery, 0 for pickup
  - Coupons validated against active status, expiry, max_uses, min_order_amount,
    and (when user_id is present) single-use-per-user coupon_usage
  - Loyalty points:
      * 1 point earned per 1,000 UZS subtotal (calculated_subtotal // 1000)
      * 1 point redeemed = config.LOYALTY_POINTS_VALUE UZS (10 UZS default)
      * Max redemption capped at 30% of subtotal and remaining payable subtotal
"""

from dataclasses import dataclass
from typing import Optional

from bot.config import config
from bot.database import db
from bot.utils.pricing import compute_order_totals


@dataclass(frozen=True)
class OrderQuoteResult:
    items: list[dict]
    subtotal: int
    delivery_fee: int
    fulfillment_mode: str
    coupon_code: Optional[str]
    coupon_discount: int
    coupon_valid: Optional[bool]
    coupon_error: Optional[str]
    points_available: int
    points_max_redeemable: int
    points_to_deduct: int
    points_used_uzs: int
    points_earned: int
    total: int


async def calculate_order_quote(
    raw_items: list,
    fulfillment_mode: str = "delivery",
    coupon_code: Optional[str] = None,
    use_points: bool = False,
    requested_points: Optional[int] = None,
    user_id: Optional[int] = None,
) -> tuple[Optional[OrderQuoteResult], Optional[str]]:
    """
    Validates cart items and computes authoritative pricing & loyalty numbers.
    Returns `(quote, error_message)`. When `error_message` is non-None, `quote` is None.
    """
    mode = str(fulfillment_mode or "delivery").strip().lower()
    if mode not in ("delivery", "pickup"):
        return None, "Noto'g'ri buyurtma turi"

    validated_items, subtotal, items_error = await db.validate_and_prepare_items(raw_items)
    if items_error:
        return None, items_error

    delivery_fee = int(config.DELIVERY_FEE) if mode == "delivery" else 0

    clean_coupon = str(coupon_code or "").strip().upper() or None
    coupon_discount = 0
    coupon_valid: Optional[bool] = None
    coupon_error: Optional[str] = None

    if clean_coupon:
        from bot.api.router import validate_coupon_for_order

        coupon_discount, coupon_error = await validate_coupon_for_order(
            clean_coupon,
            int(user_id) if user_id is not None else None,
            float(subtotal),
        )
        coupon_valid = coupon_error is None
        if coupon_error:
            coupon_discount = 0

    coupon_discount = min(max(0, int(coupon_discount)), int(subtotal))

    available_points = 0
    if user_id is not None:
        user_row = await db.get_user(int(user_id))
        if user_row:
            available_points = max(0, int(user_row.get("loyalty_points") or 0))

    point_value = max(1, int(config.LOYALTY_POINTS_VALUE or 10))
    max_points_uzs = int(subtotal * 0.30)
    remaining_after_coupon = max(0, int(subtotal) - coupon_discount)
    effective_max_uzs = min(max_points_uzs, remaining_after_coupon)
    max_redeemable_by_subtotal = effective_max_uzs // point_value
    points_max_redeemable = (
        min(available_points, max_redeemable_by_subtotal)
        if user_id is not None
        else max_redeemable_by_subtotal
    )

    points_to_deduct = 0
    if use_points and user_id is not None and points_max_redeemable > 0:
        if requested_points is not None:
            try:
                req_pts = max(0, int(requested_points))
            except (TypeError, ValueError):
                return None, "Ball miqdori noto'g'ri"
            points_to_deduct = min(req_pts, points_max_redeemable)
        else:
            points_to_deduct = points_max_redeemable

    points_to_deduct, points_used_uzs, points_earned, total = compute_order_totals(
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        discount=coupon_discount,
        requested_points_uzs=points_to_deduct * point_value,
        point_value=point_value,
    )

    return (
        OrderQuoteResult(
            items=validated_items,
            subtotal=int(subtotal),
            delivery_fee=delivery_fee,
            fulfillment_mode=mode,
            coupon_code=clean_coupon if coupon_valid else None,
            coupon_discount=coupon_discount,
            coupon_valid=coupon_valid,
            coupon_error=coupon_error,
            points_available=available_points,
            points_max_redeemable=points_max_redeemable,
            points_to_deduct=points_to_deduct,
            points_used_uzs=points_used_uzs,
            points_earned=points_earned,
            total=total,
        ),
        None,
    )
