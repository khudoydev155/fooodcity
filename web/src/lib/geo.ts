import type { Locale } from './i18n';

export interface LatLng {
  lat: number;
  lng: number;
}

export interface DeliveryZoneResult {
  allowed: boolean;
  zoneName?: string;
  reason?: string;
}

/**
 * Clearly isolated hook for future delivery-zone / geofence validation.
 * Currently allows all coordinates while preserving a single integration point.
 */
export function checkDeliveryZone(
  coords: LatLng | null,
): DeliveryZoneResult {
  if (!coords) {
    return { allowed: true };
  }
  return { allowed: true };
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
