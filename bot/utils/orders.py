def clean_order_id(raw_id: str, *, strip_ord_prefix: bool = False) -> str:
    """Normalize an order ID from URL params or Telegram callback payloads."""
    val = str(raw_id or "").replace("%23", "").strip()
    if strip_ord_prefix and val.startswith("ORD"):
        val = val[3:]
    return val.lstrip("#").strip()
