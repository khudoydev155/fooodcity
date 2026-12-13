import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchMenuCatalog, type MenuCategory, type MenuItem } from '@/lib/api';

const categoryWraps: MenuCategory = {
  id: 'wraps',
  name_uz: 'Lavashlar',
  sort_order: 2,
};
const categoryDrinks: MenuCategory = {
  id: 'drinks',
  name_uz: 'Ichimliklar',
  sort_order: 1,
};

const menuItems: MenuItem[] = [
  {
    id: 'wrap-1',
    category_id: 'wraps',
    categories: categoryWraps,
    name_uz: 'Lavash',
    price: 32000,
    is_available: true,
  },
  {
    id: 'drink-1',
    category_id: 'drinks',
    categories: categoryDrinks,
    name_uz: 'Choy',
    price: 5000,
    is_available: true,
  },
  {
    id: 'wrap-2',
    category_id: 'wraps',
    categories: categoryWraps,
    name_uz: 'Tovuq lavash',
    price: 35000,
    is_available: true,
  },
];

const originalBackendUrl = process.env.BACKEND_INTERNAL_URL;

describe('fetchMenuCatalog', () => {
  beforeEach(() => {
    process.env.BACKEND_INTERNAL_URL = 'http://backend.test';
    vi.stubGlobal(
      'fetch',
      vi.fn()
        .mockResolvedValueOnce({
          ok: true,
          json: async () => menuItems,
        })
        .mockResolvedValueOnce({
          ok: true,
          json: async () => [categoryDrinks, categoryWraps],
        }),
    );
  });

  afterEach(() => {
    if (originalBackendUrl === undefined) {
      delete process.env.BACKEND_INTERNAL_URL;
    } else {
      process.env.BACKEND_INTERNAL_URL = originalBackendUrl;
    }
    vi.unstubAllGlobals();
  });

  it('loads categories and menu items from their API endpoints', async () => {
    const catalog = await fetchMenuCatalog();

    expect(catalog.available).toBe(true);
    expect(catalog.categories.map(({ id }) => id)).toEqual(['drinks', 'wraps']);
    expect(catalog.items.map(({ id }) => id)).toEqual(['wrap-1', 'drink-1', 'wrap-2']);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch).toHaveBeenNthCalledWith(
      1,
      'http://backend.test/api/menu',
      expect.objectContaining({ next: { revalidate: 45 } }),
    );
    expect(fetch).toHaveBeenNthCalledWith(
      2,
      'http://backend.test/api/menu/categories',
      expect.objectContaining({ next: { revalidate: 45 } }),
    );
  });

  it('rejects a failed backend response rather than presenting an empty catalog', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
      }),
    );

    await expect(fetchMenuCatalog()).rejects.toThrow('Backend returned HTTP 503 for /api/menu');
  });
});
