import type { Locale } from './i18n';

export const PUBLIC_REVALIDATE_SECONDS = 45;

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
  latitude?: number | string;
  longitude?: number | string;
  lat?: number | string;
  lon?: number | string;
  lng?: number | string;
  radius_km?: number;
  min_order_amount?: number;
  delivery_enabled?: boolean;
  is_active?: boolean;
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
    max_radius_km?: number;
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

function isMenuItem(value: unknown): value is MenuItem {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.category_id === 'string' &&
    typeof value.name_uz === 'string' &&
    typeof value.price === 'number' &&
    typeof value.is_available === 'boolean'
  );
}

function isMenuCategory(value: unknown): value is MenuCategory {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.name_uz === 'string' &&
    typeof value.sort_order === 'number'
  );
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
  cash_restricted?: boolean;
  cash_cancelled_count?: number;
  cash_blocked_until?: string | null;
  cash_restricted_reason?: string | null;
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
  cash_restricted?: boolean;
  cash_cancelled_count?: number;
  cash_blocked_until?: string | null;
  cash_restricted_reason?: string | null;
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
  coupon_code?: string | null;
  loyalty_points_used?: number;
  loyalty_points_used_uzs?: number;
  total: number;
  payment_method: 'cash' | 'click' | 'payme';
  payment_status: 'pending' | 'paid' | 'rejected' | 'failed' | 'cancelled';
  rating: number | null;
  order_source: 'telegram' | 'web';
  created_at: string;
  updated_at?: string;
  delivery_address?: string;
  customer_name?: string;
  customer_phone?: string;
  note?: string;
}

const LOCAL_DISH_PLACEHOLDERS = [
  '/images/lavash.webp',
  '/images/tombik_doner.webp',
  '/images/iskandar_kabob.webp',
  '/images/kushbashi_pide.webp',
  '/images/royal_hotdog.webp',
] as const;

export function getServerApiBase(): string {
  const configured = (process.env.BACKEND_INTERNAL_URL || '').trim();
  if (!configured && process.env.NODE_ENV === 'production') {
    throw new Error('BACKEND_INTERNAL_URL is required in production.');
  }
  const base = configured || 'http://127.0.0.1:8000';
  const parsed = new URL(base);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('BACKEND_INTERNAL_URL must use HTTP or HTTPS.');
  }
  return base.replace(/\/+$/, '');
}

export function getClientApiBase(): string {
  return (process.env.NEXT_PUBLIC_API_BASE || '').replace(/\/+$/, '');
}

export function getSiteUrl(): string {
  const configured = (process.env.NEXT_PUBLIC_SITE_URL || '').trim();
  if (!configured && process.env.NODE_ENV === 'production') {
    throw new Error('NEXT_PUBLIC_SITE_URL is required in production.');
  }
  const siteUrl = configured || 'http://127.0.0.1:3000';
  const parsed = new URL(siteUrl);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('NEXT_PUBLIC_SITE_URL must use HTTP or HTTPS.');
  }
  return siteUrl.replace(/\/+$/, '');
}

export function resolveMediaUrl(rawUrl?: string | null): string | null {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;

  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed;
  }

  if (trimmed.startsWith('/')) {
    if (trimmed.startsWith('//')) return null;
    const clientBase = getClientApiBase();
    return clientBase ? `${clientBase}${trimmed}` : trimmed;
  }

  return null;
}

export function getMenuImage(
  item: { id: string; image_url?: string | null; image_thumb_url?: string | null },
  preferThumbnail = false,
): { src: string; isPlaceholder: boolean } {
  const imageUrl = preferThumbnail
    ? item.image_thumb_url || item.image_url
    : item.image_url || item.image_thumb_url;
  const resolved = resolveMediaUrl(imageUrl);
  if (resolved) return { src: resolved, isPlaceholder: false };

  const index = [...item.id].reduce((sum, character) => sum + character.charCodeAt(0), 0);
  return {
    src: LOCAL_DISH_PLACEHOLDERS[index % LOCAL_DISH_PLACEHOLDERS.length],
    isPlaceholder: true,
  };
}

export function stripEmoji(value: string): string {
  return value
    .replace(/\p{Extended_Pictographic}(?:\uFE0F|\uFE0E)?/gu, '')
    .replace(/[\u200D\uFE0E\uFE0F]/g, '')
    .trim();
}

export function sanitizeExternalHref(href?: string | null): string | null {
  if (!href || typeof href !== 'string') return null;
  const trimmed = href.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:' || parsed.protocol === 'tg:') {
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

function invalidResponse(path: string, detail: string): BackendFetchError {
  const url = `${getServerApiBase()}${path}`;
  return new BackendFetchError(`Invalid backend response for ${path}: ${detail}`, url);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

async function fetchJsonServer<T>(path: string, revalidate = PUBLIC_REVALIDATE_SECONDS): Promise<T> {
  const url = `${getServerApiBase()}${path}`;
  try {
    const res = await fetch(url, {
      next: { revalidate },
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) {
      throw new BackendFetchError(`Backend returned HTTP ${res.status} for ${path}`, url, res.status);
    }
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof BackendFetchError) {
      throw err;
    }
    const msg = err instanceof Error ? err.message : 'network error';
    throw new BackendFetchError(`Backend request failed for ${path}: ${msg}`, url, null);
  }
}

export async function fetchPublicConfig(): Promise<PublicConfig> {
  const path = '/api/public/config';
  const data = await fetchJsonServer<unknown>(path, PUBLIC_REVALIDATE_SECONDS);
  if (
    !isRecord(data) ||
    typeof data.site_name !== 'string' ||
    !isRecord(data.delivery) ||
    typeof data.delivery.mode !== 'string' ||
    typeof data.delivery.fee !== 'number' ||
    typeof data.delivery.currency !== 'string' ||
    !isRecord(data.loyalty) ||
    typeof data.loyalty.earn_per_uzs !== 'number' ||
    typeof data.loyalty.point_value_uzs !== 'number' ||
    typeof data.loyalty.max_discount_percent !== 'number' ||
    !isRecord(data.contacts) ||
    !Array.isArray(data.contacts.phones) ||
    !data.contacts.phones.every((phone) => typeof phone === 'string') ||
    typeof data.contacts.instagram_handle !== 'string' ||
    typeof data.contacts.instagram_url !== 'string' ||
    typeof data.contacts.telegram_bot_handle !== 'string' ||
    typeof data.contacts.telegram_bot_url !== 'string' ||
    typeof data.contacts.opening_hours !== 'string' ||
    !Array.isArray(data.branches) ||
    typeof data.is_active !== 'boolean' ||
    typeof data.disabled_message !== 'string' ||
    !isRecord(data.payment_methods) ||
    typeof data.payment_methods.cash !== 'boolean' ||
    typeof data.payment_methods.click !== 'boolean' ||
    typeof data.payment_methods.payme !== 'boolean' ||
    !isRecord(data.auth) ||
    typeof data.auth.mode !== 'string' ||
    typeof data.auth.turnstile_enabled !== 'boolean' ||
    typeof data.auth.turnstile_site_key !== 'string'
  ) {
    throw invalidResponse(path, 'required public configuration fields are missing or invalid');
  }
  const safeBranches = data.branches.filter(
    (branch) =>
      isRecord(branch) &&
      typeof branch.id === 'string' &&
      typeof branch.name_uz === 'string',
  );
  return { ...(data as Omit<PublicConfig, 'available'>), branches: safeBranches as unknown as BranchInfo[], available: true };
}

export async function fetchMenuCatalog(): Promise<{
  categories: MenuCategory[];
  items: MenuItem[];
  available: boolean;
}> {
  const [items, categories] = await Promise.all([
    fetchJsonServer<unknown>('/api/menu', PUBLIC_REVALIDATE_SECONDS),
    fetchJsonServer<unknown>('/api/menu/categories', PUBLIC_REVALIDATE_SECONDS),
  ]);
  if (!Array.isArray(items) || !items.every(isMenuItem)) {
    throw invalidResponse('/api/menu', 'expected an array of valid menu items');
  }
  if (!Array.isArray(categories) || !categories.every(isMenuCategory)) {
    throw invalidResponse('/api/menu/categories', 'expected an array of valid categories');
  }
  return {
    categories,
    items,
    available: true,
  };
}

export async function fetchPromotions(): Promise<Promotion[]> {
  const promos = await fetchJsonServer<unknown>('/api/promotions', PUBLIC_REVALIDATE_SECONDS);
  if (!Array.isArray(promos)) {
    throw invalidResponse('/api/promotions', 'expected a promotion array');
  }
  if (
    !promos.every(
      (promo) =>
        isRecord(promo) &&
        typeof promo.id === 'string' &&
        (promo.kind === 'story' || promo.kind === 'banner') &&
        typeof promo.title_uz === 'string' &&
        typeof promo.image_url === 'string' &&
        typeof promo.sort_order === 'number' &&
        typeof promo.is_active === 'boolean',
    )
  ) {
    throw invalidResponse('/api/promotions', 'expected an array of valid promotions');
  }
  return promos.filter((promo) => (promo as Promotion).is_active);
}

export async function fetchPaymentMethods(): Promise<PaymentMethodsStatus> {
  const path = '/api/payments/methods';
  const data = await fetchJsonServer<unknown>(path, 60);
  if (
    !isRecord(data) ||
    typeof data.cash !== 'boolean' ||
    typeof data.click !== 'boolean' ||
    typeof data.payme !== 'boolean'
  ) {
    throw invalidResponse(path, 'cash, click, and payme availability are required');
  }
  return {
    cash: data.cash,
    click: data.click,
    payme: data.payme,
  };
}

export const FALLBACK_PUBLIC_CONFIG: PublicConfig = {
  site_name: 'GUSTO',
  delivery: {
    mode: 'fixed',
    fee: 15000,
    currency: 'UZS',
    max_radius_km: 15,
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

export async function fetchPublicConfigSafe(): Promise<PublicConfig> {
  try {
    return await fetchPublicConfig();
  } catch (err) {
    console.warn('SSR fetchPublicConfigSafe fallback:', err);
    return FALLBACK_PUBLIC_CONFIG;
  }
}

export async function fetchMenuCatalogSafe(): Promise<{
  categories: MenuCategory[];
  items: MenuItem[];
  available: boolean;
}> {
  try {
    return await fetchMenuCatalog();
  } catch (err) {
    console.warn('SSR fetchMenuCatalogSafe fallback:', err);
    return { categories: [], items: [], available: false };
  }
}

export async function fetchPromotionsSafe(): Promise<Promotion[]> {
  try {
    return await fetchPromotions();
  } catch (err) {
    console.warn('SSR fetchPromotionsSafe fallback:', err);
    return [];
  }
}

export async function fetchPaymentMethodsSafe(): Promise<PaymentMethodsStatus> {
  try {
    return await fetchPaymentMethods();
  } catch (err) {
    console.warn('SSR fetchPaymentMethodsSafe fallback:', err);
    return { cash: true, click: false, payme: false };
  }
}

export async function fetchClientMenuSnapshot(): Promise<MenuItem[]> {
  const base = getClientApiBase();
  const url = `${base}/api/menu`;
  let res: Response;
  try {
    res = await fetch(url, {
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const detail = err instanceof Error ? err.message : 'network error';
    throw new BackendFetchError(`Backend request failed for /api/menu: ${detail}`, url, null);
  }
  if (!res.ok) {
    throw new BackendFetchError(
      `Backend returned HTTP ${res.status} for /api/menu`,
      url,
      res.status,
    );
  }
  const data = (await res.json()) as unknown;
  if (!Array.isArray(data) || !data.every(isMenuItem)) {
    throw new BackendFetchError(
      'Invalid backend response for /api/menu: expected an array of valid menu items',
      url,
    );
  }
  return data;
}
