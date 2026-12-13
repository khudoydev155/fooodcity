'use client';

import React, { createContext, useCallback, useContext, useMemo, useState, useSyncExternalStore } from 'react';
import { fetchClientMenuSnapshot, type MenuItem } from '@/lib/api';

const STORAGE_KEY = 'foodcity_web_cart_v1';

export interface CartItem {
  id: string;
  category_id: string;
  name_uz: string;
  name_ru?: string;
  name_en?: string;
  price: number;
  image_url?: string | null;
  emoji?: string | null;
  is_available: boolean;
  qty: number;
  previousPrice?: number;
}

export interface CartSyncReport {
  checkedAt: number;
  priceUpdates: Array<{
    id: string;
    name_uz: string;
    name_ru?: string;
    name_en?: string;
    oldPrice: number;
    newPrice: number;
  }>;
  unavailableItems: CartItem[];
}

export interface CartAddedEvent {
  nonce: number;
  id: string;
  name_uz: string;
  name_ru?: string;
  name_en?: string;
  delta: number;
}

interface CartContextValue {
  items: CartItem[];
  hydrated: boolean;
  totalCount: number;
  availableCount: number;
  subtotal: number;
  syncing: boolean;
  syncError: boolean;
  syncReport: CartSyncReport | null;
  lastAdded: CartAddedEvent | null;
  getItemQty: (id: string) => number;
  addItem: (item: MenuItem, delta?: number) => void;
  setQuantity: (id: string, qty: number) => void;
  removeItem: (id: string) => void;
  removeUnavailable: () => void;
  clearCart: () => void;
  dismissAddedToast: () => void;
  syncWithMenu: (snapshot?: MenuItem[]) => Promise<CartSyncReport | null>;
}

const CartContext = createContext<CartContextValue | null>(null);

const EMPTY_CART: CartItem[] = [];
const listeners = new Set<() => void>();
let cachedRaw: string | null = null;
let cachedParsed: CartItem[] = EMPTY_CART;

function sanitizeStoredItems(raw: unknown): CartItem[] {
  if (!Array.isArray(raw)) return EMPTY_CART;
  const valid: CartItem[] = [];
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue;
    const obj = entry as Record<string, unknown>;
    if (typeof obj.id !== 'string' || !obj.id) continue;
    const qty = typeof obj.qty === 'number' && Number.isFinite(obj.qty) ? Math.floor(obj.qty) : 0;
    const price =
      typeof obj.price === 'number' && Number.isFinite(obj.price)
        ? Math.max(0, Math.round(obj.price))
        : 0;
    if (qty <= 0) continue;
    valid.push({
      id: obj.id,
      category_id: typeof obj.category_id === 'string' ? obj.category_id : '',
      name_uz: typeof obj.name_uz === 'string' ? obj.name_uz : 'Taom',
      name_ru: typeof obj.name_ru === 'string' ? obj.name_ru : undefined,
      name_en: typeof obj.name_en === 'string' ? obj.name_en : undefined,
      price,
      image_url: typeof obj.image_url === 'string' ? obj.image_url : null,
      emoji: typeof obj.emoji === 'string' ? obj.emoji : null,
      is_available: typeof obj.is_available === 'boolean' ? obj.is_available : true,
      qty: Math.min(qty, 99),
      previousPrice: typeof obj.previousPrice === 'number' ? obj.previousPrice : undefined,
    });
  }
  return valid.length > 0 ? valid : EMPTY_CART;
}

function getClientCartSnapshot(): CartItem[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) {
      cachedRaw = null;
      cachedParsed = EMPTY_CART;
      return EMPTY_CART;
    }
    if (raw === cachedRaw) {
      return cachedParsed;
    }
    cachedRaw = raw;
    cachedParsed = sanitizeStoredItems(JSON.parse(raw));
    return cachedParsed;
  } catch {
    return cachedParsed;
  }
}

function getServerCartSnapshot(): CartItem[] {
  return EMPTY_CART;
}

function subscribeCart(onStoreChange: () => void): () => void {
  listeners.add(onStoreChange);
  const handleStorage = (e: StorageEvent) => {
    if (e.key === STORAGE_KEY || e.key === null) {
      onStoreChange();
    }
  };
  window.addEventListener('storage', handleStorage);
  return () => {
    listeners.delete(onStoreChange);
    window.removeEventListener('storage', handleStorage);
  };
}

function writeCart(updater: (prev: CartItem[]) => CartItem[]): void {
  const next = updater(getClientCartSnapshot());
  const normalized = next.length > 0 ? next : EMPTY_CART;
  const serialized = normalized.length > 0 ? JSON.stringify(normalized) : null;
  cachedRaw = serialized;
  cachedParsed = normalized;
  try {
    if (serialized) {
      window.localStorage.setItem(STORAGE_KEY, serialized);
    } else {
      window.localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota errors in private browsing modes
  }
  for (const listener of listeners) {
    listener();
  }
}

const noopSubscribe = () => () => {};

export function CartProvider({ children }: { children: React.ReactNode }) {
  const items = useSyncExternalStore(subscribeCart, getClientCartSnapshot, getServerCartSnapshot);
  const hydrated = useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false,
  );
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState(false);
  const [syncReport, setSyncReport] = useState<CartSyncReport | null>(null);
  const [lastAdded, setLastAdded] = useState<CartAddedEvent | null>(null);

  const dismissAddedToast = useCallback(() => {
    setLastAdded(null);
  }, []);

  const addItem = useCallback((item: MenuItem, delta = 1) => {
    if (!item || !item.id || item.is_available === false) return;
    if (delta > 0) {
      setLastAdded({
        nonce: Date.now() + Math.random(),
        id: item.id,
        name_uz: item.name_uz,
        name_ru: item.name_ru,
        name_en: item.name_en,
        delta,
      });
    }
    writeCart((prev) => {
      const existing = prev.find((entry) => entry.id === item.id);
      if (!existing) {
        const initialQty = Math.max(1, Math.min(99, delta));
        return [
          ...prev,
          {
            id: item.id,
            category_id: item.category_id,
            name_uz: item.name_uz,
            name_ru: item.name_ru,
            name_en: item.name_en,
            price: Math.max(0, Math.round(Number(item.price) || 0)),
            image_url: item.image_url ?? null,
            emoji: item.emoji ?? null,
            is_available: true,
            qty: initialQty,
          },
        ];
      }
      const nextQty = existing.qty + delta;
      if (nextQty <= 0) {
        return prev.filter((entry) => entry.id !== item.id);
      }
      return prev.map((entry) =>
        entry.id === item.id
          ? {
              ...entry,
              name_uz: item.name_uz,
              name_ru: item.name_ru,
              name_en: item.name_en,
              price: Math.max(0, Math.round(Number(item.price) || 0)),
              image_url: item.image_url ?? entry.image_url,
              emoji: item.emoji ?? entry.emoji,
              is_available: true,
              qty: Math.min(99, nextQty),
            }
          : entry,
      );
    });
  }, []);

  const setQuantity = useCallback((id: string, qty: number) => {
    const cleanQty = Math.floor(qty);
    writeCart((prev) => {
      if (cleanQty <= 0) {
        return prev.filter((entry) => entry.id !== id);
      }
      return prev.map((entry) =>
        entry.id === id ? { ...entry, qty: Math.min(99, cleanQty) } : entry,
      );
    });
  }, []);

  const removeItem = useCallback((id: string) => {
    writeCart((prev) => prev.filter((entry) => entry.id !== id));
  }, []);

  const removeUnavailable = useCallback(() => {
    writeCart((prev) => prev.filter((entry) => entry.is_available));
    setSyncReport((prev) => (prev ? { ...prev, unavailableItems: [] } : null));
  }, []);

  const clearCart = useCallback(() => {
    writeCart(() => EMPTY_CART);
    setSyncReport(null);
  }, []);

  const syncWithMenu = useCallback(
    async (snapshot?: MenuItem[]): Promise<CartSyncReport | null> => {
      if (!hydrated) return null;
      setSyncing(true);
      setSyncError(false);
      try {
        const liveCatalog = snapshot ?? (await fetchClientMenuSnapshot());

        const byId = new Map<string, MenuItem>();
        for (const row of liveCatalog) {
          if (row && row.id) byId.set(row.id, row);
        }

        const priceUpdates: CartSyncReport['priceUpdates'] = [];
        const unavailableItems: CartItem[] = [];

        writeCart((prev) =>
          prev.map((entry) => {
            const live = byId.get(entry.id);
            if (!live || live.is_available === false) {
              const marked: CartItem = {
                ...entry,
                name_uz: live?.name_uz || entry.name_uz,
                name_ru: live?.name_ru ?? entry.name_ru,
                name_en: live?.name_en ?? entry.name_en,
                image_url: live?.image_url ?? entry.image_url,
                is_available: false,
              };
              unavailableItems.push(marked);
              return marked;
            }
            const serverPrice = Math.max(0, Math.round(Number(live.price) || 0));
            const priceChanged = serverPrice !== entry.price;
            if (priceChanged) {
              priceUpdates.push({
                id: entry.id,
                name_uz: live.name_uz,
                name_ru: live.name_ru,
                name_en: live.name_en,
                oldPrice: entry.price,
                newPrice: serverPrice,
              });
            }
            return {
              ...entry,
              category_id: live.category_id,
              name_uz: live.name_uz,
              name_ru: live.name_ru,
              name_en: live.name_en,
              price: serverPrice,
              previousPrice: priceChanged ? entry.price : undefined,
              image_url: live.image_url ?? null,
              emoji: live.emoji ?? null,
              is_available: true,
            };
          }),
        );

        const report: CartSyncReport = {
          checkedAt: Date.now(),
          priceUpdates,
          unavailableItems,
        };
        if (priceUpdates.length > 0 || unavailableItems.length > 0) {
          setSyncReport(report);
        } else {
          setSyncReport(null);
        }
        return report;
      } catch {
        setSyncError(true);
        return null;
      } finally {
        setSyncing(false);
      }
    },
    [hydrated],
  );

  const getItemQty = useCallback(
    (id: string) => {
      const found = items.find((entry) => entry.id === id);
      return found ? found.qty : 0;
    },
    [items],
  );

  const totalCount = useMemo(
    () => items.reduce((acc, entry) => acc + entry.qty, 0),
    [items],
  );

  const availableCount = useMemo(
    () => items.reduce((acc, entry) => (entry.is_available ? acc + entry.qty : acc), 0),
    [items],
  );

  const subtotal = useMemo(
    () => items.reduce((acc, entry) => (entry.is_available ? acc + entry.price * entry.qty : acc), 0),
    [items],
  );

  const value = useMemo<CartContextValue>(
    () => ({
      items,
      hydrated,
      totalCount,
      availableCount,
      subtotal,
      syncing,
      syncError,
      syncReport,
      lastAdded,
      getItemQty,
      addItem,
      setQuantity,
      removeItem,
      removeUnavailable,
      clearCart,
      dismissAddedToast,
      syncWithMenu,
    }),
    [
      items,
      hydrated,
      totalCount,
      availableCount,
      subtotal,
      syncing,
      syncError,
      syncReport,
      lastAdded,
      getItemQty,
      addItem,
      setQuantity,
      removeItem,
      removeUnavailable,
      clearCart,
      dismissAddedToast,
      syncWithMenu,
    ],
  );

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) {
    throw new Error('useCart must be used within CartProvider');
  }
  return ctx;
}
