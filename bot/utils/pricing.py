from bot.config import config


def compute_order_totals(
    subtotal: int,
    delivery_fee: int = 0,
    discount: int = 0,
    requested_points_uzs: int = 0,
    point_value: int | None = None,
) -> tuple[int, int, int, int]:
    """Compute (points_to_deduct, points_used_uzs, points_earned, final_total) for an order."""
    clean_subtotal = max(0, int(subtotal))
    clean_delivery_fee = max(0, int(delivery_fee))
    clean_discount = min(max(0, int(discount)), clean_subtotal)
    pts_val = max(1, int(point_value if point_value is not None else (config.LOYALTY_POINTS_VALUE or 10)))

    max_points_uzs = int(clean_subtotal * 0.30)
    remaining_after_discount = max(0, clean_subtotal - clean_discount)
    effective_max_uzs = min(max_points_uzs, remaining_after_discount)

    capped_requested_uzs = min(max(0, int(requested_points_uzs)), effective_max_uzs)
    points_to_deduct = capped_requested_uzs // pts_val
    points_used_uzs = points_to_deduct * pts_val

    final_total = max(0, clean_subtotal + clean_delivery_fee - clean_discount - points_used_uzs)
    points_earned = clean_subtotal // 1000
    return points_to_deduct, points_used_uzs, points_earned, final_total
