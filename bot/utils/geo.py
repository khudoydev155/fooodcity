"""Shared delivery-zone (Haversine radius) & branch minimum-order validator."""

import math
from typing import Any


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * earth_radius_km * math.asin(min(1.0, math.sqrt(a)))


def _branch_coords(branch: dict[str, Any]) -> tuple[float, float] | None:
    raw_lat = branch.get("latitude", branch.get("lat"))
    raw_lon = branch.get("longitude", branch.get("lon", branch.get("lng")))
    if raw_lat in (None, "") or raw_lon in (None, ""):
        return None
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def parse_client_location(raw_location: Any) -> tuple[float | None, float | None, str | None]:
    if not raw_location:
        return None, None, None
    if not isinstance(raw_location, dict):
        return None, None, "Manzil koordinatalari noto'g'ri"
    raw_lat = raw_location.get("lat", raw_location.get("latitude"))
    raw_lon = raw_location.get("lon", raw_location.get("lng", raw_location.get("longitude")))
    if raw_lat is None and raw_lon is None:
        return None, None, None
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None, None, "Manzil koordinatalari noto'g'ri"
    if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None, None, "Manzil koordinatalari ruxsat etilgan oraliqda emas"
    return lat, lon, None


def validate_delivery_location_and_min_order(
    branches: list[dict[str, Any]],
    raw_location: Any,
    subtotal: int,
    *,
    default_radius_km: float = 15.0,
) -> tuple[dict[str, float], str | None]:
    """
    Validates optional client GPS coordinates against active delivery branches and
    enforces branch minimum order amount when configured.
    Returns `(clean_location, error_message)`.
    """
    lat, lon, parse_err = parse_client_location(raw_location)
    if parse_err:
        return {}, parse_err

    clean_loc = {"lat": lat, "lon": lon} if (lat is not None and lon is not None) else {}
    delivery_branches = [
        b for b in (branches or [])
        if b.get("is_active", True) is not False
        and b.get("delivery_available", True) is not False
        and b.get("delivery_enabled", True) is not False
    ]
    if not delivery_branches:
        return clean_loc, None

    matched_branch: dict[str, Any] | None = None

    if lat is not None and lon is not None:
        located: list[tuple[float, dict[str, Any], float]] = []
        for branch in delivery_branches:
            coords = _branch_coords(branch)
            if coords is None:
                continue
            dist_km = haversine_km(lat, lon, coords[0], coords[1])
            try:
                radius_km = float(branch.get("radius_km") or default_radius_km or 15.0)
            except (TypeError, ValueError):
                radius_km = float(default_radius_km or 15.0)
            located.append((dist_km, branch, max(0.5, radius_km)))

        if located:
            located.sort(key=lambda item: item[0])
            nearest_dist, nearest_branch, nearest_radius = located[0]
            within = [entry for entry in located if entry[0] <= entry[2]]
            if not within:
                branch_name = str(
                    nearest_branch.get("name_uz")
                    or nearest_branch.get("name_ru")
                    or nearest_branch.get("name_en")
                    or "filial"
                )
                return clean_loc, (
                    f"Manzil yetkazib berish hududidan tashqarida "
                    f"({branch_name}: {nearest_dist:.1f} km, maksimal {nearest_radius:.0f} km)"
                )
            matched_branch = within[0][1]

    candidate_branches = [matched_branch] if matched_branch else delivery_branches
    min_amounts: list[int] = []
    for br in candidate_branches:
        raw_min = br.get("min_order_amount")
        if raw_min not in (None, "", 0):
            try:
                val = int(raw_min)
                if val > 0:
                    min_amounts.append(val)
            except (TypeError, ValueError):
                pass

    if min_amounts:
        required_min = min(min_amounts)
        if int(subtotal) < required_min:
            return clean_loc, f"Minimal buyurtma summasi: {required_min:,} so'm"

    return clean_loc, None
