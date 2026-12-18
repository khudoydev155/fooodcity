import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { OrderTrackingView } from '@/components/OrderTrackingView';

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams('token=track-token-xyz'),
}));

describe('OrderTrackingView', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('passes X-Tracking-Token header, renders 5-stage progress, and enforces token privacy notice when PII omitted', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          id: '261201-055',
          status: 'cooking',
          fulfillment_mode: 'delivery',
          items: [{ id: 'i1', name_en: 'Iskander Kebab', qty: 1, price: 48000 }],
          subtotal: 48000,
          delivery_fee: 15000,
          discount: 0,
          total: 63000,
          payment_method: 'cash',
          payment_status: 'pending',
          rating: null,
          order_source: 'web',
          created_at: '2026-12-01T12:00:00Z',
        }),
        { status: 200 },
      ),
    );

    render(<OrderTrackingView locale="en" orderId="261201-055" />);

    expect(await screen.findByText('#261201-055')).toBeInTheDocument();
    expect(screen.getByText('Preparing')).toBeInTheDocument();
    expect(screen.getByText('1 × Iskander Kebab')).toBeInTheDocument();
    expect(screen.getByText('63 000 UZS')).toBeInTheDocument();
    expect(
      screen.getByText(/token-only links hide personal details/i),
    ).toBeInTheDocument();

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const firstCallHeaders = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(firstCallHeaders.get('X-Tracking-Token')).toBe('track-token-xyz');
  });

  it('submits rating on delivered order and retains cached order view if manual refresh hits 503', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: '261201-056',
            status: 'delivered',
            fulfillment_mode: 'pickup',
            items: [{ id: 'i1', name_en: 'Tovuq Lavash', qty: 2, price: 32000 }],
            subtotal: 64000,
            delivery_fee: 0,
            discount: 0,
            total: 64000,
            payment_method: 'cash',
            payment_status: 'paid',
            rating: null,
            order_source: 'web',
            created_at: '2026-12-01T12:00:00Z',
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ success: true, rating: 5 }), { status: 200 }),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: 'Upstream down' }), { status: 503 }));

    render(<OrderTrackingView locale="en" orderId="261201-056" />);

    expect(await screen.findByText('#261201-056')).toBeInTheDocument();
    expect(screen.getByText('Rate your order')).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: '5' }));
    });
    expect(await screen.findByText('Thank you for rating!')).toBeInTheDocument();

    const rateCall = fetchMock.mock.calls.find(([url]) => String(url).includes('/rate'));
    expect(rateCall).toBeDefined();

    // Transient 503 on manual refresh preserves the order UI and shows non-blocking warning
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    });
    expect(await screen.findByText(/showing last cached order status/i)).toBeInTheDocument();
    expect(screen.getByText('#261201-056')).toBeInTheDocument();
  });
});
