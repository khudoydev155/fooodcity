import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CartProvider } from '@/context/CartContext';
import { CheckoutPageView } from '@/components/CheckoutPageView';
import { type PublicConfig } from '@/lib/api';

const pushMock = vi.fn();

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: pushMock }),
}));

const sampleConfig: PublicConfig = {
  site_name: 'Food City',
  delivery: { mode: 'fixed', fee: 15000, currency: 'UZS' },
  loyalty: { earn_per_uzs: 1000, point_value_uzs: 10, max_discount_percent: 30 },
  contacts: {
    phones: [],
    instagram_handle: '',
    instagram_url: '',
    telegram_bot_handle: '',
    telegram_bot_url: '',
    opening_hours: '',
  },
  disabled_message: '',
  auth: { mode: 'telegram_bot_link', turnstile_enabled: false, turnstile_site_key: '' },
  is_active: true,
  available: true,
  payment_methods: { cash: true, click: true, payme: false },
  branches: [
    {
      id: 'b1',
      name_uz: 'Markaz',
      name_en: 'Center',
      address_uz: 'Amir Temur 10',
      address_en: 'Amir Temur 10',
      hours: '09:00-23:00',
      pickup_available: true,
      delivery_available: true,
    },
  ],
};

function seedCart() {
  window.localStorage.setItem(
    'foodcity_web_cart_v1',
    JSON.stringify([
      {
        id: 'item-1',
        category_id: 'cat-1',
        name_uz: 'Tovuq Lavash',
        name_en: 'Chicken Lavash',
        price: 32000,
        is_available: true,
        qty: 2,
      },
    ]),
  );
}

describe('CheckoutPageView quote + auth + order flow (mocked API)', () => {
  beforeEach(() => {
    window.localStorage.clear();
    seedCart();
    pushMock.mockReset();
    vi.restoreAllMocks();
  });

  it('blocks checkout clearly when store is closed', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/session/me')) {
        return new Response(JSON.stringify({ authenticated: false, user: null }), { status: 200 });
      }
      if (url.includes('/api/payments/methods')) {
        return new Response(JSON.stringify({ cash: true, click: true, payme: false }), { status: 200 });
      }
      if (url.includes('/api/menu')) {
        return new Response(
          JSON.stringify([{ id: 'item-1', category_id: 'cat-1', name_uz: 'Tovuq Lavash', name_en: 'Chicken Lavash', price: 32000, is_available: true }]),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/quote')) {
        return new Response(
          JSON.stringify({
            items: [{ id: 'item-1', name_uz: 'Tovuq Lavash', price: 32000, qty: 2 }],
            subtotal: 64000,
            delivery_fee: 15000,
            fulfillment_mode: 'delivery',
            coupon_code: null,
            coupon_discount: 0,
            coupon_valid: false,
            coupon_error: null,
            points_available: 0,
            points_max_redeemable: 0,
            points_used: 0,
            points_used_uzs: 0,
            points_earned: 64,
            total: 79000,
          }),
          { status: 200 },
        );
      }
      return new Response('{}', { status: 404 });
    });

    render(
      <CartProvider>
        <CheckoutPageView
          locale="en"
          config={{ ...sampleConfig, is_active: false, disabled_message: 'Kitchen closed until 09:00' }}
          initialPaymentMethods={{ cash: true, click: true, payme: false }}
        />
      </CartProvider>,
    );

    expect(await screen.findByText('Store is currently closed')).toBeInTheDocument();
    expect(screen.getByText('Kitchen closed until 09:00')).toBeInTheDocument();

    const submitBtn = screen.getByRole('button', { name: /Place order/i });
    expect(submitBtn).toBeDisabled();
  });

  it('quotes from server, verifies phone via Telegram polling, retries with same Idempotency-Key, and submits cash order', async () => {
    let quoteCallCount = 0;
    let pollCount = 0;
    let orderAttempts = 0;
    const seenIdemKeys: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes('/api/session/me')) {
        return new Response(JSON.stringify({ authenticated: false, user: null }), { status: 200 });
      }
      if (url.includes('/api/payments/methods')) {
        return new Response(JSON.stringify({ cash: true, click: true, payme: false }), { status: 200 });
      }
      if (url.includes('/api/menu')) {
        return new Response(
          JSON.stringify([{ id: 'item-1', category_id: 'cat-1', name_uz: 'Tovuq Lavash', name_en: 'Chicken Lavash', price: 32000, is_available: true }]),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/quote')) {
        quoteCallCount++;
        const body = JSON.parse(String(init?.body || '{}'));
        const isPickup = body.fulfillment_mode === 'pickup';
        return new Response(
          JSON.stringify({
            items: [{ id: 'item-1', name_uz: 'Tovuq Lavash', price: 32000, qty: 2 }],
            subtotal: 64000,
            delivery_fee: isPickup ? 0 : 15000,
            fulfillment_mode: isPickup ? 'pickup' : 'delivery',
            coupon_code: body.coupon_code || null,
            coupon_discount: body.coupon_code === 'TEST10' ? 6400 : 0,
            coupon_valid: body.coupon_code === 'TEST10',
            coupon_error: null,
            points_available: 500,
            points_max_redeemable: 500,
            points_used: body.use_points ? 500 : 0,
            points_used_uzs: body.use_points ? 5000 : 0,
            points_earned: 64,
            total: (isPickup ? 64000 : 79000) - (body.coupon_code === 'TEST10' ? 6400 : 0),
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/auth/start')) {
        return new Response(
          JSON.stringify({
            nonce: 'nonce-123',
            poll_secret: 'poll-sec-123',
            bot_url: 'https://t.me/test_bot?start=web_nonce-123',
            expires_in: 300,
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/auth/status')) {
        pollCount++;
        if (pollCount === 1) {
          return new Response(
            JSON.stringify({
              status: 'verified',
              user: { id: 777, full_name: 'Ali', phone: '+998901234567', loyalty_points: 500 },
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ status: 'pending' }), { status: 200 });
      }
      if (url.includes('/api/session/orders')) {
        orderAttempts++;
        const hdrs = new Headers(init?.headers);
        seenIdemKeys.push(hdrs.get('Idempotency-Key') || '');
        if (orderAttempts === 1) {
          return new Response(JSON.stringify({ error: 'Temporary gateway timeout' }), { status: 503 });
        }
        return new Response(
          JSON.stringify({
            success: true,
            order: { id: '261201-010', tracking_token: 'tok-abc-999' },
            payment_url: '',
          }),
          { status: 200 },
        );
      }
      return new Response('{}', { status: 404 });
    });

    render(
      <CartProvider>
        <CheckoutPageView
          locale="en"
          config={sampleConfig}
          initialPaymentMethods={{ cash: true, click: true, payme: false }}
        />
      </CartProvider>,
    );

    // Wait for initial debounced server quote
    await waitFor(() => expect(quoteCallCount).toBeGreaterThanOrEqual(1), { timeout: 2000 });
    expect(await screen.findByText('79 000 UZS')).toBeInTheDocument();

    // Switch to pickup -> server re-quotes without delivery fee
    fireEvent.click(screen.getByRole('radio', { name: /^Pickup$/i }));
    await waitFor(
      () =>
        expect(
          screen.getByRole('button', { name: /Place order • 64 000 UZS/i }),
        ).toBeInTheDocument(),
      { timeout: 2000 },
    );

    // Start Telegram phone verification
    fireEvent.change(screen.getByLabelText(/Phone number/i), { target: { value: '+998901234567' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Verify via Telegram/i }));
    });
    expect(await screen.findByRole('link', { name: /Open Telegram Bot/i })).toBeInTheDocument();

    // Wait for 2.2s poll cycle to resolve verified session
    expect(await screen.findByText('Phone verified', {}, { timeout: 4000 })).toBeInTheDocument();

    // Select Cash
    fireEvent.click(screen.getByRole('radio', { name: /Cash/i }));

    // Submit attempt 1 -> fails with 503, then retry attempt 2 -> succeeds & reuses exact same Idempotency-Key
    const placeBtn = screen.getByRole('button', { name: /Place order/i });
    await act(async () => {
      fireEvent.click(placeBtn);
    });
    expect(await screen.findByText('Temporary gateway timeout')).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Place order/i }));
    });

    await waitFor(() =>
      expect(pushMock).toHaveBeenCalledWith('/en/orders/261201-010?token=tok-abc-999'),
    );
    expect(seenIdemKeys.length).toBe(2);
    expect(seenIdemKeys[0]).not.toBe('');
    expect(seenIdemKeys[0]).toBe(seenIdemKeys[1]);
  });

  it('re-syncs cart and surfaces conflict notice when server reports price or availability change', async () => {
    let menuPrice = 32000;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/session/me')) {
        return new Response(
          JSON.stringify({
            authenticated: true,
            user: { id: 777, full_name: 'Ali', phone: '+998901234567', loyalty_points: 100 },
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/payments/methods')) {
        return new Response(JSON.stringify({ cash: true, click: false, payme: false }), { status: 200 });
      }
      if (url.includes('/api/menu')) {
        return new Response(
          JSON.stringify([
            {
              id: 'item-1',
              category_id: 'cat-1',
              name_uz: 'Tovuq Lavash',
              name_en: 'Chicken Lavash',
              price: menuPrice,
              is_available: true,
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/quote')) {
        return new Response(
          JSON.stringify({
            items: [{ id: 'item-1', name_uz: 'Tovuq Lavash', price: menuPrice, qty: 2 }],
            subtotal: menuPrice * 2,
            delivery_fee: 0,
            fulfillment_mode: 'pickup',
            coupon_code: null,
            coupon_discount: 0,
            coupon_valid: false,
            coupon_error: null,
            points_available: 100,
            points_max_redeemable: 100,
            points_used: 0,
            points_used_uzs: 0,
            points_earned: 64,
            total: menuPrice * 2,
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/orders')) {
        menuPrice = 36000;
        return new Response(JSON.stringify({ error: 'Buyurtma tarkibidagi narx yangilandi' }), {
          status: 400,
        });
      }
      return new Response('{}', { status: 404 });
    });

    render(
      <CartProvider>
        <CheckoutPageView
          locale="en"
          config={sampleConfig}
          initialPaymentMethods={{ cash: true, click: false, payme: false }}
        />
      </CartProvider>,
    );

    expect(await screen.findByText('Phone verified')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: /^Pickup$/i }));
    const placeBtnBefore = await screen.findByRole(
      'button',
      { name: /Place order • 64 000 UZS/i },
      { timeout: 2000 },
    );
    await waitFor(() => expect(placeBtnBefore).toBeEnabled(), { timeout: 2000 });

    await act(async () => {
      fireEvent.click(placeBtnBefore);
    });

    expect(
      await screen.findByText(/Menu prices or availability changed/i, {}, { timeout: 2000 }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: /Place order • 72 000 UZS/i }, { timeout: 2000 }),
    ).toBeInTheDocument();
  });

  it('disables Cash option and auto-switches to Click when cash_restricted is true', async () => {
    window.localStorage.setItem(
      'foodcity-web-cart-v1',
      JSON.stringify([
        {
          id: 'item-1',
          name_uz: 'Tovuq Lavash',
          name_en: 'Chicken Lavash',
          price: 32000,
          qty: 1,
          is_available: true,
        },
      ]),
    );

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/session/me')) {
        return new Response(
          JSON.stringify({
            authenticated: true,
            user: {
              id: 777001,
              full_name: 'Ali',
              phone: '+998901234567',
              loyalty_points: 100,
              cash_restricted: true,
              cash_cancelled_count: 1,
              cash_restricted_reason: 'Naqd buyurtma bekor qilingan',
            },
          }),
          { status: 200 },
        );
      }
      if (url.includes('/api/menu')) {
        return new Response(
          JSON.stringify([{ id: 'item-1', category_id: 'cat-1', name_uz: 'Tovuq Lavash', name_en: 'Chicken Lavash', price: 32000, is_available: true }]),
          { status: 200 },
        );
      }
      if (url.includes('/api/session/quote')) {
        return new Response(
          JSON.stringify({
            items: [{ id: 'item-1', name_uz: 'Tovuq Lavash', price: 32000, qty: 1 }],
            subtotal: 32000,
            delivery_fee: 0,
            fulfillment_mode: 'pickup',
            coupon_code: null,
            coupon_discount: 0,
            coupon_valid: false,
            coupon_error: null,
            points_available: 100,
            points_max_redeemable: 100,
            points_used: 0,
            points_used_uzs: 0,
            points_earned: 32,
            total: 32000,
            cash_restricted: true,
            cash_restricted_reason: 'Naqd buyurtma bekor qilingan',
          }),
          { status: 200 },
        );
      }
      return new Response('{}', { status: 404 });
    });

    render(
      <CartProvider>
        <CheckoutPageView
          locale="en"
          config={sampleConfig}
          initialPaymentMethods={{ cash: true, click: true, payme: false }}
        />
      </CartProvider>,
    );

    expect(await screen.findByText('Phone verified')).toBeInTheDocument();
    const cashRadio = screen.getByRole('radio', { name: /Cash/i });
    const clickRadio = screen.getByRole('radio', { name: /Click/i });
    await waitFor(() => {
      expect(cashRadio).toBeDisabled();
      expect(clickRadio).toHaveAttribute('aria-checked', 'true');
    });
    expect(screen.getByText('Naqd buyurtma bekor qilingan')).toBeInTheDocument();
  });
});
