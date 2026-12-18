import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fetchMenuCatalogSafe,
  fetchPaymentMethodsSafe,
  fetchPromotionsSafe,
  fetchPublicConfigSafe,
} from '@/lib/api';

const originalBackendUrl = process.env.BACKEND_INTERNAL_URL;

describe('SSR safe fetch fallbacks', () => {
  beforeEach(() => {
    process.env.BACKEND_INTERNAL_URL = 'http://backend.test';
    vi.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    if (originalBackendUrl === undefined) {
      delete process.env.BACKEND_INTERNAL_URL;
    } else {
      process.env.BACKEND_INTERNAL_URL = originalBackendUrl;
    }
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('degrades gracefully when backend returns 503', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
      }),
    );

    const [cfg, cat, promos, payments] = await Promise.all([
      fetchPublicConfigSafe(),
      fetchMenuCatalogSafe(),
      fetchPromotionsSafe(),
      fetchPaymentMethodsSafe(),
    ]);

    expect(cfg.available).toBe(false);
    expect(cfg.site_name).toBe('GUSTO');
    expect(cat).toEqual({ categories: [], items: [], available: false });
    expect(promos).toEqual([]);
    expect(payments).toEqual({ cash: true, click: false, payme: false });
  });
});
