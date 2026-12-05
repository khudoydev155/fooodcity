import type { Locale } from './i18n';

export const PUBLIC_REVALIDATE_SECONDS = 45;
const IS_NEXT_BUILD = process.env.NEXT_PHASE === 'phase-production-build';
let warnedMissingBackendEnv = false;
let warnedUnreachableBackend = false;

export class BackendFetchError extends Error {
  status: number | null;
  url: string;

  constructor(message: string, url: string, status: number | null = null) {
    super(message);
    this.name = 'BackendFetchError';
    this.url = url;
    this.status = status;
  }
}

export interface BranchInfo {
  id: string;
  name_uz: string;
  name_ru?: string;
  name_en?: string;
  address_uz: string;
  address_ru?: string;
  address_en?: string;
  hours?: string;
  pickup_available?: boolean;
  delivery_available?: boolean;
  [key: string]: unknown;
}

export interface PublicContacts {
  phones: string[];
  instagram_handle: string;
  instagram_url: string;
  telegram_bot_handle: string;
  telegram_bot_url: string;
  opening_hours: string;
}

export interface PublicConfig {
  site_name: string;
  delivery: {
    mode: string;
    fee: number;
    currency: string;
  };
  loyalty: {
    earn_per_uzs: number;
    point_value_uzs: number;
    max_discount_percent: number;
  };
  contacts: PublicContacts;
  branches: BranchInfo[];
  is_active: boolean;
  disabled_message: string;
  payment_methods: {
    cash: boolean;
    click: boolean;
    payme: boolean;
  };
  auth: {
    mode: string;
    turnstile_enabled: boolean;
    turnstile_site_key: string;
  };
  available: boolean;
}

export interface MenuCategory {
  id: string;
  name_uz: string;
  name_ru?: string;
  name_en?: string;
  emoji?: string | null;
  sort_order: number;
  is_active?: boolean;
  [key: string]: unknown;
}

export interface MenuItem {
  id: string;
  category_id: string;
  name_uz: string;
  name_ru?: string;
  name_en?: string;
  description_uz?: string;
  description_ru?: string;
  description_en?: string;
  price: number;
  image_url?: string | null;
  image_thumb_url?: string | null;
  emoji?: string | null;
  badge?: string | null;
  is_available: boolean;
  sort_order?: number;
  total_ordered?: number;
  categories?: MenuCategory | null;
  [key: string]: unknown;
}

export interface Promotion {
  id: string;
  kind: 'story' | 'banner';
  title_uz: string;
  title_ru?: string;
  title_en?: string;
  subtitle_uz?: string;
  subtitle_ru?: string;
  subtitle_en?: string;
  image_url: string;
  link_url?: string | null;
  sort_order: number;
  is_active: boolean;
  [key: string]: unknown;
}

export interface PaymentMethodsStatus {
  cash: boolean;
  click: boolean;
  payme: boolean;
}

export interface WebSessionUser {
  id: number;
  full_name: string;
  phone: string;
  phone_verified?: boolean;
  loyalty_points: number;
  total_orders?: number;
  total_spent?: number;
}

export interface WebQuoteResponse {
  items: Array<{
    id: string;
    category_id?: string | null;
    name_uz: string;
    name_ru?: string;
    name_en?: string;
    price: number;
    qty: number;
    image_url?: string | null;
    emoji?: string | null;
  }>;
  subtotal: number;
  delivery_fee: number;
  fulfillment_mode: 'delivery' | 'pickup';
  coupon_code: string | null;
  coupon_discount: number;
  coupon_valid: boolean;
  coupon_error: string | null;
  points_available: number;
  points_max_redeemable: number;
  points_used: number;
  points_used_uzs: number;
  points_earned: number;
  total: number;
}

export interface WebOrderStatusData {
  id: string;
  status: 'new' | 'confirmed' | 'cooking' | 'delivering' | 'delivered' | 'cancelled';
  fulfillment_mode: 'delivery' | 'pickup';
  items: Array<{
    id?: string;
    name?: string;
    name_uz?: string;
    name_ru?: string;
    name_en?: string;
    qty?: number;
    price?: number;
    image_url?: string | null;
    emoji?: string | null;
  }>;
  subtotal: number;
  delivery_fee: number;
  discount: number;
  total: number;
  payment_method: 'cash' | 'click' | 'payme';
  payment_status: 'pending' | 'paid' | 'failed' | 'cancelled';
  rating: number | null;
  order_source: 'telegram' | 'web';
  created_at: string;
  updated_at?: string;
  delivery_address?: string;
  customer_name?: string;
  customer_phone?: string;
  note?: string;
}

const LOCAL_WEBP_IMAGE_STEMS = new Set([
  'iskandar_kabob',
  'kushbashi_pide',
  'lavash',
  'royal_hotdog',
  'tombik_doner',
]);

export function getServerApiBase(): string {
  const configured = (process.env.BACKEND_INTERNAL_URL || '').trim();
  if (!configured && IS_NEXT_BUILD && !warnedMissingBackendEnv) {
    warnedMissingBackendEnv = true;
    console.warn(
      '[foodcity-web] WARNING: BACKEND_INTERNAL_URL is unset during next build; defaulting to http://127.0.0.1:8000.',
    );
  }
  const base = configured || process.env.NEXT_PUBLIC_API_BASE || 'http://127.0.0.1:8000';
  return base.replace(/\/+$/, '');
}

export function getClientApiBase(): string {
  return (process.env.NEXT_PUBLIC_API_BASE || '').replace(/\/+$/, '');
}

export function getSiteUrl(): string {
  return (process.env.NEXT_PUBLIC_SITE_URL || 'http://127.0.0.1:3000').replace(/\/+$/, '');
}

export function resolveMediaUrl(rawUrl?: string | null): string | null {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;

  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed;
  }

  const localMatch = trimmed.match(/^\/?images\/([a-zA-Z0-9_-]+)\.(?:png|jpe?g|webp)$/i);
  if (localMatch && LOCAL_WEBP_IMAGE_STEMS.has(localMatch[1])) {
    return `/images/${localMatch[1]}.webp`;
  }

  if (trimmed.startsWith('/')) {
    const clientBase = getClientApiBase();
    return clientBase ? `${clientBase}${trimmed}` : trimmed;
  }

  return trimmed;
}

export function sanitizeExternalHref(href?: string | null): string | null {
  if (!href || typeof href !== 'string') return null;
  const trimmed = href.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.toString();
    }
    return null;
  } catch {
    if (trimmed.startsWith('/') && !trimmed.startsWith('//')) {
      return trimmed;
    }
    return null;
  }
}

export function buildMenuRedirectHref(locale: Locale, linkUrl?: string | null): string {
  const safe = sanitizeExternalHref(linkUrl);
  if (!safe) return `/${locale}/menu`;
  if (safe.startsWith('/')) return safe;
  return safe;
}

export const DEFAULT_PUBLIC_CONFIG: PublicConfig = {
  site_name: 'Food City',
  delivery: {
    mode: 'flat_fee',
    fee: 0,
    currency: 'UZS',
  },
  loyalty: {
    earn_per_uzs: 1000,
    point_value_uzs: 10,
    max_discount_percent: 30,
  },
  contacts: {
    phones: [],
    instagram_handle: '',
    instagram_url: '',
    telegram_bot_handle: '',
    telegram_bot_url: '',
    opening_hours: '',
  },
  branches: [],
  is_active: true,
  disabled_message: '',
  payment_methods: {
    cash: true,
    click: false,
    payme: false,
  },
  auth: {
    mode: 'telegram_bot_link',
    turnstile_enabled: false,
    turnstile_site_key: '',
  },
  available: false,
};

function warnBuildFallbackOnce(url: string, detail: string): void {
  if (!IS_NEXT_BUILD || warnedUnreachableBackend) return;
  warnedUnreachableBackend = true;
  console.warn(
    `[foodcity-web] WARNING: Backend fetch failed during next build (${url}: ${detail}). Static HTML uses temporary offline fallback; ISR will refresh once backend is reachable.`,
  );
}

/**
 * Fetches public JSON from the backend for Server Components / ISR.
 * At runtime, non-OK or network failures ALWAYS throw so Next.js ISR keeps
 * the last good cached page instead of caching empty fallback data.
 * Only during `next build` (`phase-production-build`) returns `null` with a clear warning.
 */
async function fetchJsonServer<T>(path: string, revalidate = PUBLIC_REVALIDATE_SECONDS): Promise<T | null> {
  const url = `${getServerApiBase()}${path}`;
  try {
    const res = await fetch(url, {
      next: { revalidate },
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) {
      if (IS_NEXT_BUILD) {
        warnBuildFallbackOnce(url, `HTTP ${res.status}`);
        return null;
      }
      throw new BackendFetchError(`Backend returned HTTP ${res.status} for ${path}`, url, res.status);
    }
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof BackendFetchError) {
      throw err;
    }
    const msg = err instanceof Error ? err.message : 'network error';
    if (IS_NEXT_BUILD) {
      warnBuildFallbackOnce(url, msg);
      return null;
    }
    throw new BackendFetchError(`Backend request failed for ${path}: ${msg}`, url, null);
  }
}

export async function fetchPublicConfig(): Promise<PublicConfig> {
  const data = await fetchJsonServer<Partial<PublicConfig>>('/api/public/config', PUBLIC_REVALIDATE_SECONDS);
  if (!data) {
    return DEFAULT_PUBLIC_CONFIG;
  }
  return {
    site_name: data.site_name || 'Food City',
    delivery: data.delivery ?? DEFAULT_PUBLIC_CONFIG.delivery,
    loyalty: data.loyalty ?? DEFAULT_PUBLIC_CONFIG.loyalty,
    contacts: {
      phones: Array.isArray(data.contacts?.phones) ? data.contacts.phones : [],
      instagram_handle: data.contacts?.instagram_handle || '',
      instagram_url: data.contacts?.instagram_url || '',
      telegram_bot_handle: data.contacts?.telegram_bot_handle || '',
      telegram_bot_url: data.contacts?.telegram_bot_url || '',
      opening_hours: data.contacts?.opening_hours || '',
    },
    branches: Array.isArray(data.branches) ? data.branches : [],
    is_active: data.is_active ?? true,
    disabled_message: data.disabled_message || '',
    payment_methods: {
      cash: data.payment_methods?.cash ?? true,
      click: data.payment_methods?.click ?? false,
      payme: data.payment_methods?.payme ?? false,
    },
    auth: data.auth ?? DEFAULT_PUBLIC_CONFIG.auth,
    available: true,
  };
}

export async function fetchMenuCatalog(): Promise<{
  categories: MenuCategory[];
  items: MenuItem[];
  available: boolean;
}> {
  const [cats, items] = await Promise.all([
    fetchJsonServer<MenuCategory[]>('/api/menu/categories', PUBLIC_REVALIDATE_SECONDS),
    fetchJsonServer<MenuItem[]>('/api/menu', PUBLIC_REVALIDATE_SECONDS),
  ]);
  const available = Array.isArray(cats) && Array.isArray(items);
  return {
    categories: Array.isArray(cats) ? cats : [],
    items: Array.isArray(items) ? items : [],
    available,
  };
}

export async function fetchPromotions(): Promise<Promotion[]> {
  const promos = await fetchJsonServer<Promotion[]>('/api/promotions', PUBLIC_REVALIDATE_SECONDS);
  if (!Array.isArray(promos)) return [];
  return promos.filter((p) => p && p.is_active !== false);
}

export async function fetchPaymentMethods(): Promise<PaymentMethodsStatus> {
  const data = await fetchJsonServer<Partial<PaymentMethodsStatus>>('/api/payments/methods', 60);
  if (!data) {
    return DEFAULT_PUBLIC_CONFIG.payment_methods;
  }
  return {
    cash: data.cash ?? true,
    click: Boolean(data.click),
    payme: Boolean(data.payme),
  };
}

export async function fetchClientMenuSnapshot(): Promise<MenuItem[] | null> {
  const base = getClientApiBase();
  const url = `${base}/api/menu`;
  try {
    const res = await fetch(url, {
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
    if (!res.ok) return null;
    const data = (await res.json()) as unknown;
    return Array.isArray(data) ? (data as MenuItem[]) : null;
  } catch {
    return null;
  }
}

export async function fetchClientPaymentMethods(): Promise<PaymentMethodsStatus | null> {
  const base = getClientApiBase();
  try {
    const res = await fetch(`${base}/api/payments/methods`, {
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
    if (!res.ok) return null;
    const data = (await res.json()) as Partial<PaymentMethodsStatus>;
    return {
      cash: data.cash ?? true,
      click: Boolean(data.click),
      payme: Boolean(data.payme),
    };
  } catch {
    return null;
  }
}
