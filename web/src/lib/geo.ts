import type { Locale } from './i18n';

export interface LatLng {
  lat: number;
  lng: number;
}

export interface DeliveryZoneResult {
  allowed: boolean;
  zoneName?: string;
  distanceKm?: number;
  radiusKm?: number;
  reason?: string;
}

export interface DeliveryBranchGeoInput {
  name_uz?: string;
  name_ru?: string;
  name_en?: string;
  latitude?: number | string;
  longitude?: number | string;
  lat?: number | string;
  lon?: number | string;
  lng?: number | string;
  radius_km?: number | string;
  delivery_enabled?: boolean;
  delivery_available?: boolean;
  is_active?: boolean;
}

function toFiniteNumber(val: unknown): number | null {
  if (typeof val === 'number' && Number.isFinite(val)) return val;
  if (typeof val === 'string' && val.trim() !== '') {
    const n = Number(val);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

export function haversineKm(a: LatLng, b: LatLng): number {
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLng = toRad(b.lng - a.lng);
  const sinLat = Math.sin(dLat / 2);
  const sinLng = Math.sin(dLng / 2);
  const h =
    sinLat * sinLat +
    Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * sinLng * sinLng;
  return 6371 * (2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h)));
}

/**
 * Validates customer delivery coordinates against active branch service radii
 * using Haversine distance. Falls back to allowed when no branch coordinates
 * are configured.
 */
export function checkDeliveryZone(
  coords: LatLng | null,
  branches: DeliveryBranchGeoInput[] = [],
  defaultRadiusKm = 15,
): DeliveryZoneResult {
  if (!coords) {
    return { allowed: true };
  }
  if (
    !Number.isFinite(coords.lat) ||
    !Number.isFinite(coords.lng) ||
    coords.lat < -90 ||
    coords.lat > 90 ||
    coords.lng < -180 ||
    coords.lng > 180
  ) {
    return { allowed: false, reason: 'Invalid delivery coordinates' };
  }

  const activeBranches = branches.filter(
    (b) =>
      b.is_active !== false &&
      b.delivery_enabled !== false &&
      b.delivery_available !== false,
  );
  const geoBranches = activeBranches
    .map((branch) => {
      const lat = toFiniteNumber(branch.latitude ?? branch.lat);
      const lng = toFiniteNumber(branch.longitude ?? branch.lon ?? branch.lng);
      if (lat === null || lng === null) return null;
      return { branch, lat, lng };
    })
    .filter((entry): entry is { branch: DeliveryBranchGeoInput; lat: number; lng: number } => entry !== null);

  if (geoBranches.length === 0) {
    return { allowed: true };
  }

  let closest = geoBranches[0];
  let minDist = haversineKm(coords, { lat: closest.lat, lng: closest.lng });
  for (let i = 1; i < geoBranches.length; i++) {
    const candidate = geoBranches[i];
    const dist = haversineKm(coords, { lat: candidate.lat, lng: candidate.lng });
    if (dist < minDist) {
      minDist = dist;
      closest = candidate;
    }
  }

  const branchRadius = toFiniteNumber(closest.branch.radius_km);
  const allowedRadiusKm =
    branchRadius !== null && branchRadius > 0 ? branchRadius : defaultRadiusKm;
  const roundedDist = Math.round(minDist * 10) / 10;
  const zoneName = closest.branch.name_uz || closest.branch.name_en || closest.branch.name_ru;

  if (minDist > allowedRadiusKm) {
    return {
      allowed: false,
      zoneName,
      distanceKm: roundedDist,
      radiusKm: allowedRadiusKm,
      reason: `${roundedDist} km (${allowedRadiusKm} km max)`,
    };
  }

  return {
    allowed: true,
    zoneName,
    distanceKm: roundedDist,
    radiusKm: allowedRadiusKm,
  };
}

/** Default viewport center (Tashkent city center) used only until the user moves the pin. */
export const DEFAULT_MAP_CENTER: LatLng = { lat: 41.2995, lng: 69.2401 };

const MIN_NOMINATIM_INTERVAL_MS = 1100;
let lastNominatimCallAt = 0;
const geocodeCache = new Map<string, string>();

function coordCacheKey(lat: number, lng: number, locale: Locale): string {
  return `${locale}:${lat.toFixed(4)},${lng.toFixed(4)}`;
}

export function resetGeocodeRateLimitForTests(): void {
  lastNominatimCallAt = 0;
  geocodeCache.clear();
}

export interface ReverseGeocodeResult {
  address: string | null;
  rateLimited?: boolean;
  aborted?: boolean;
}

/**
 * Reverse geocodes a selected map coordinate via OpenStreetMap Nominatim while respecting
 * Nominatim's strict <= 1 req/s usage policy and coordinate caching (no autocomplete spam).
 */
export async function reverseGeocodeNominatim(
  lat: number,
  lng: number,
  locale: Locale,
  signal?: AbortSignal,
): Promise<ReverseGeocodeResult> {
  const key = coordCacheKey(lat, lng, locale);
  const cached = geocodeCache.get(key);
  if (cached) {
    return { address: cached };
  }

  const now = Date.now();
  if (lastNominatimCallAt > 0 && now - lastNominatimCallAt < MIN_NOMINATIM_INTERVAL_MS) {
    return { address: null, rateLimited: true };
  }
  lastNominatimCallAt = now;

  const langHeader = locale === 'ru' ? 'ru,uz,en' : locale === 'en' ? 'en,uz,ru' : 'uz,ru,en';
  const url = new URL('https://nominatim.openstreetmap.org/reverse');
  url.searchParams.set('format', 'jsonv2');
  url.searchParams.set('lat', lat.toFixed(6));
  url.searchParams.set('lon', lng.toFixed(6));
  url.searchParams.set('zoom', '18');
  url.searchParams.set('addressdetails', '1');
  url.searchParams.set('accept-language', langHeader);

  try {
    const res = await fetch(url.toString(), {
      method: 'GET',
      signal,
      headers: {
        Accept: 'application/json',
        'Accept-Language': langHeader,
      },
    });
    if (!res.ok) {
      return { address: null };
    }
    const data = (await res.json()) as {
      display_name?: string;
      address?: Record<string, string | undefined>;
    };
    const addr = data.address;
    const compactParts = addr
      ? [
          addr.city || addr.town || addr.village || addr.county,
          addr.suburb || addr.neighbourhood || addr.city_district || addr.district,
          addr.road || addr.pedestrian || addr.residential,
          addr.house_number,
        ].filter((p): p is string => Boolean(p && p.trim()))
      : [];

    const formatted =
      compactParts.length >= 2
        ? compactParts.join(', ')
        : (data.display_name || '').split(',').slice(0, 3).join(',').trim();

    if (formatted) {
      geocodeCache.set(key, formatted);
      return { address: formatted };
    }
    return { address: null };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { address: null, aborted: true };
    }
    return { address: null };
  }
}
