import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildAttemptSignature,
  checkoutSubmissionReducer,
  INITIAL_PHONE_AUTH_STATE,
  INITIAL_SUBMISSION_STATE,
  isSubmitDisabled,
  normalizeUzPhoneInput,
  phoneAuthReducer,
  selectIdempotencyKey,
} from '@/lib/checkoutMachine';
import { resetGeocodeRateLimitForTests, reverseGeocodeNominatim } from '@/lib/geo';
import type { WebQuoteResponse } from '@/lib/api';

const sampleQuote: WebQuoteResponse = {
  items: [{ id: 'item-1', name_uz: 'Lavash', price: 32000, qty: 1 }],
  subtotal: 32000,
  delivery_fee: 15000,
  fulfillment_mode: 'delivery',
  coupon_code: null,
  coupon_discount: 0,
  coupon_valid: false,
  coupon_error: null,
  points_available: 100,
  points_max_redeemable: 960,
  points_used: 0,
  points_used_uzs: 0,
  points_earned: 32,
  total: 47000,
};

describe('normalizeUzPhoneInput', () => {
  it('accepts 9-digit local and 12-digit +998 formats', () => {
    expect(normalizeUzPhoneInput('90 123 45 67')).toBe('+998901234567');
    expect(normalizeUzPhoneInput('+998 (90) 123-45-67')).toBe('+998901234567');
    expect(normalizeUzPhoneInput('12345')).toBeNull();
  });
});

describe('phoneAuthReducer state machine', () => {
  it('handles start -> pending -> bot_started -> verified and logout', () => {
    let s = phoneAuthReducer(INITIAL_PHONE_AUTH_STATE, { type: 'START_REQUESTED' });
    expect(s.status).toBe('starting');

    s = phoneAuthReducer(s, {
      type: 'START_SUCCEEDED',
      nonce: 'n1',
      pollSecret: 'sec1',
      botUrl: 'https://t.me/bot?start=web_n1',
      expiresIn: 300,
    });
    expect(s.status).toBe('pending');
    expect(s.nonce).toBe('n1');

    s = phoneAuthReducer(s, { type: 'POLL_UPDATE', status: 'bot_started' });
    expect(s.status).toBe('bot_started');

    s = phoneAuthReducer(s, {
      type: 'VERIFIED',
      user: { id: 777, full_name: 'Ali', phone: '+998901234567', loyalty_points: 100 },
    });
    expect(s.status).toBe('verified');
    expect(s.user?.phone).toBe('+998901234567');
    expect(s.nonce).toBeNull();

    s = phoneAuthReducer(s, { type: 'LOGGED_OUT' });
    expect(s.status).toBe('unauthenticated');
    expect(s.user).toBeNull();
  });

  it('handles expired, cancelled, and start failure cleanly', () => {
    const started = phoneAuthReducer(INITIAL_PHONE_AUTH_STATE, {
      type: 'START_SUCCEEDED',
      nonce: 'n2',
      pollSecret: 'sec2',
      botUrl: 'https://t.me/bot?start=web_n2',
      expiresIn: 300,
    });

    const expired = phoneAuthReducer(started, { type: 'EXPIRED', error: 'Expired' });
    expect(expired.status).toBe('expired');
    expect(expired.nonce).toBeNull();

    const cancelled = phoneAuthReducer(started, { type: 'CANCELLED' });
    expect(cancelled.status).toBe('cancelled');
    expect(cancelled.nonce).toBeNull();

    const errored = phoneAuthReducer(INITIAL_PHONE_AUTH_STATE, {
      type: 'START_FAILED',
      error: 'Rate limit exceeded',
    });
    expect(errored.status).toBe('error');
    expect(errored.error).toBe('Rate limit exceeded');
  });
});

describe('checkoutSubmissionReducer & idempotency retry key reuse', () => {
  const sigA = buildAttemptSignature({
    items: [{ id: 'i1', qty: 1, price: 32000 }],
    fulfillmentMode: 'delivery',
    deliveryAddress: 'Chilonzor 5-kvartal',
    couponCode: null,
    usePoints: false,
    paymentMethod: 'cash',
    note: '',
  });
  const sigB = buildAttemptSignature({
    items: [{ id: 'i1', qty: 2, price: 32000 }],
    fulfillmentMode: 'delivery',
    deliveryAddress: 'Chilonzor 5-kvartal',
    couponCode: null,
    usePoints: false,
    paymentMethod: 'cash',
    note: '',
  });

  it('reuses same idempotency key on retry after failure, rotates on payload edit or conflict', () => {
    let counter = 0;
    const nextKey = () => `idem-${++counter}`;

    const k1 = selectIdempotencyKey(INITIAL_SUBMISSION_STATE, sigA, nextKey);
    expect(k1).toBe('idem-1');

    let st = checkoutSubmissionReducer(INITIAL_SUBMISSION_STATE, {
      type: 'SUBMIT_START',
      signature: sigA,
      idempotencyKey: k1,
    });
    st = checkoutSubmissionReducer(st, { type: 'SUBMIT_FAILED', error: 'Timeout' });
    expect(st.phase).toBe('error');
    // Retry of identical payload MUST reuse idem-1
    expect(selectIdempotencyKey(st, sigA, nextKey)).toBe('idem-1');

    // Editing payload rotates key
    st = checkoutSubmissionReducer(st, { type: 'PAYLOAD_CHANGED', signature: sigB });
    expect(selectIdempotencyKey(st, sigB, nextKey)).toBe('idem-2');

    // Cart conflict clears key so next submit uses fresh key
    st = checkoutSubmissionReducer(st, {
      type: 'SUBMIT_CART_CONFLICT',
      error: 'Price changed',
    });
    expect(st.phase).toBe('cart_conflict');
    expect(st.idempotencyKey).toBeNull();
    expect(selectIdempotencyKey(st, sigB, nextKey)).toBe('idem-3');
  });
});

describe('isSubmitDisabled guards', () => {
  const base = {
    storeOpen: true,
    authStatus: 'verified' as const,
    availableCount: 1,
    submissionPhase: 'idle' as const,
    quoting: false,
    quote: sampleQuote,
    fulfillmentMode: 'delivery' as const,
    deliveryAddress: 'Amir Temur 10',
    zoneAllowed: true,
    couponCodeInput: '',
  };

  it('blocks ordering when store closed, unauthenticated, short address, or submitting', () => {
    expect(isSubmitDisabled(base)).toBe(false);
    expect(isSubmitDisabled({ ...base, storeOpen: false })).toBe(true);
    expect(isSubmitDisabled({ ...base, authStatus: 'pending' })).toBe(true);
    expect(isSubmitDisabled({ ...base, deliveryAddress: '123' })).toBe(true);
    expect(isSubmitDisabled({ ...base, fulfillmentMode: 'pickup', deliveryAddress: '' })).toBe(false);
    expect(isSubmitDisabled({ ...base, submissionPhase: 'submitting' })).toBe(true);
    expect(isSubmitDisabled({ ...base, zoneAllowed: false })).toBe(true);
    expect(
      isSubmitDisabled({
        ...base,
        cashRestricted: true,
        paymentMethod: 'cash',
        paymentMethods: { cash: true, click: true, payme: false },
      }),
    ).toBe(true);
    expect(
      isSubmitDisabled({
        ...base,
        cashRestricted: true,
        paymentMethod: 'click',
        paymentMethods: { cash: true, click: true, payme: false },
      }),
    ).toBe(false);
    expect(
      isSubmitDisabled({
        ...base,
        cashRestricted: false,
        paymentMethod: 'payme',
        paymentMethods: { cash: true, click: true, payme: false },
      }),
    ).toBe(true);
  });
});

describe('Nominatim reverse geocode rate limiting & caching', () => {
  beforeEach(() => {
    resetGeocodeRateLimitForTests();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('enforces <= 1 req/sec policy and caches nearby coordinates', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        address: {
          city: 'Tashkent',
          suburb: 'Chilonzor',
          road: 'Bunyodkor avenue',
        },
      }),
    });
    vi.stubGlobal('fetch', fetchMock);

    const first = await reverseGeocodeNominatim(41.2995, 69.2401, 'en');
    expect(first.address).toContain('Chilonzor');
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Same rounded coord uses cache without network call
    const cached = await reverseGeocodeNominatim(41.2995, 69.2401, 'en');
    expect(cached.address).toBe(first.address);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Immediate call for different coord within < 1.1s is rate-limited locally
    const second = await reverseGeocodeNominatim(41.3100, 69.2500, 'en');
    expect(second.rateLimited).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
