export type Lang = 'uz' | 'ru' | 'en';

export type OrderStatus = 'new' | 'confirmed' | 'cooking' | 'delivering' | 'delivered' | 'cancelled';

export interface Category {
  id: string;
  name_uz: string;
  name_ru?: string;
  name_en?: string;
  emoji?: string | null;
  sort_order: number;
  /** name_${lang} ko'rinishidagi dinamik kirish uchun */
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
  sort_order?: number;
  total_ordered?: number;
  product_code?: string | null;
  emoji?: string | null;
  badge?: string | null;
  is_available: boolean;
  categories?: Category | null;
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
}

export interface CartEntry {
  item: MenuItem;
  qty: number;
}

export type Cart = Record<string, CartEntry>;

export interface AppliedCoupon {
  code: string;
  discount_type: 'percent' | 'fixed';
  discount_value: number;
  min_order_amount?: number;
  valid_until?: string | null;
  /** API validatsiyasi qaytargan tayyor chegirma summasi */
  discount?: number;
}

export interface OrderItem {
  id?: string;
  name?: string;
  name_uz?: string;
  name_ru?: string;
  name_en?: string;
  qty?: number;
  price?: number;
  emoji?: string;
  image_url?: string | null;
  category_id?: string | null;
}

export interface UserOrder {
  id: string;
  status: OrderStatus;
  created_at: string;
  total: number;
  items: OrderItem[];
  payment_method?: 'cash' | 'click' | 'payme';
  payment_status?: 'pending' | 'paid' | 'rejected' | 'cancelled';
  rating?: number | null;
  delivery_address?: string | null;
  note?: string | null;
}

export interface Profile {
  points: number;
  orders: number;
  spent: number;
}

export interface Avatar {
  id: string;
  icon:
    | 'user'
    | 'smile'
    | 'briefcase'
    | 'chef'
    | 'code'
    | 'award'
    | 'music'
    | 'search'
    | 'rocket'
    | 'crown'
    | 'heart'
    | 'sparkles'
    | 'palette'
    | 'graduation'
    | 'shield'
    | 'flame'
    | 'star'
    | 'zap'
    | 'coffee'
    | 'compass';
  bg: string;
  label: string;
}
