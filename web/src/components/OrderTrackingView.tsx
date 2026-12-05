'use client';

import React, { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  CheckCircle2,
  ChefHat,
  Clock,
  CreditCard,
  Loader2,
  MapPin,
  PackageCheck,
  Phone,
  RefreshCw,
  Shield,
  Truck,
  XCircle,
} from 'lucide-react';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card } from './ui/card';
import { sanitizeExternalHref, type WebOrderStatusData } from '@/lib/api';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import { formatPrice, getLocalizedField, type Locale } from '@/lib/i18n';

const ORDERED_STAGES = ['new', 'confirmed', 'cooking', 'delivering', 'delivered'] as const;
const POLL_MS = 6000;

function TrackingSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true">
      <Card className="space-y-6 p-6 sm:p-8">
        <div className="flex items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="fc-skeleton h-3 w-28 rounded-md" />
            <div className="fc-skeleton h-8 w-44 rounded-xl" />
          </div>
          <div className="fc-skeleton h-9 w-24 rounded-xl" />
        </div>
        <div className="grid gap-3 sm:grid-cols-5">
          {[0, 1, 2, 3, 4].map((idx) => (
            <div key={idx} className="fc-skeleton h-20 rounded-2xl" />
          ))}
        </div>
      </Card>
      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="space-y-3 p-6 lg:col-span-7">
          <div className="fc-skeleton h-5 w-1/3 rounded-lg" />
          <div className="fc-skeleton h-16 w-full rounded-2xl" />
          <div className="fc-skeleton h-12 w-full rounded-2xl" />
        </Card>
        <Card className="space-y-3 p-6 lg:col-span-5">
          <div className="fc-skeleton h-24 w-full rounded-2xl" />
          <div className="fc-skeleton h-11 w-full rounded-2xl" />
        </Card>
      </div>
    </div>
  );
}

export function OrderTrackingView({
  locale,
  orderId,
}: {
  locale: Locale;
  orderId: string;
}) {
  const ct = getCheckoutMessages(locale);
  const searchParams = useSearchParams();
  const trackingToken = (searchParams.get('token') || '').trim();

  const [order, setOrder] = useState<WebOrderStatusData | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [tabHidden, setTabHidden] = useState(false);
  const [confirmCancelOpen, setConfirmCancelOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [paying, setPaying] = useState(false);

  const buildHeaders = useCallback((): Record<string, string> => {
    const h: Record<string, string> = {};
    if (trackingToken) {
      h['X-Tracking-Token'] = trackingToken;
    }
    return h;
  }, [trackingToken]);

  const fetchOrder = useCallback(
    async (manual = false) => {
      if (manual) setRefreshing(true);
      try {
        const res = await fetch(`/api/session/orders/${encodeURIComponent(orderId)}/status`, {
          method: 'GET',
          headers: buildHeaders(),
          cache: 'no-store',
        });
        const data = (await res.json().catch(() => ({}))) as WebOrderStatusData & { error?: string };
        if (!res.ok) {
          setErrorMsg(data.error || ct.tracking.notFoundBody);
          setOrder(null);
          return;
        }
        setOrder(data);
        setErrorMsg(null);
      } catch {
        setErrorMsg(ct.tracking.notFoundBody);
      } finally {
        setLoading(false);
        if (manual) setRefreshing(false);
      }
    },
    [orderId, buildHeaders, ct.tracking.notFoundBody],
  );

  useEffect(() => {
    let active = true;
    const loadInitial = async () => {
      try {
        const res = await fetch(`/api/session/orders/${encodeURIComponent(orderId)}/status`, {
          method: 'GET',
          headers: buildHeaders(),
          cache: 'no-store',
        });
        const data = (await res.json().catch(() => ({}))) as WebOrderStatusData & { error?: string };
        if (!active) return;
        if (!res.ok) {
          setErrorMsg(data.error || ct.tracking.notFoundBody);
          setOrder(null);
        } else {
          setOrder(data);
          setErrorMsg(null);
        }
      } catch {
        if (active) {
          setErrorMsg(ct.tracking.notFoundBody);
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };
    void loadInitial();
    return () => {
      active = false;
    };
  }, [orderId, buildHeaders, ct.tracking.notFoundBody]);

  useEffect(() => {
    const isTerminal = order?.status === 'delivered' || order?.status === 'cancelled';
    if (isTerminal) return;

    const onVisibility = () => {
      const hidden = document.visibilityState === 'hidden';
      setTabHidden(hidden);
      if (!hidden) {
        void fetchOrder();
      }
    };
    document.addEventListener('visibilitychange', onVisibility);

    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') {
        void fetchOrder();
      }
    }, POLL_MS);

    return () => {
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [order?.status, fetchOrder]);

  const handlePayNow = async () => {
    if (!order || order.payment_method === 'cash') return;
    setPaying(true);
    try {
      const res = await fetch(
        `/api/session/orders/${encodeURIComponent(order.id)}/payment-link?provider=${encodeURIComponent(order.payment_method)}&lang=${locale}`,
        {
          method: 'GET',
          headers: buildHeaders(),
          cache: 'no-store',
        },
      );
      const data = (await res.json().catch(() => ({}))) as { payment_url?: string; error?: string };
      const url = sanitizeExternalHref(data.payment_url);
      if (res.ok && url) {
        window.location.assign(url);
      } else {
        setErrorMsg(data.error || ct.genericOrderError);
      }
    } finally {
      setPaying(false);
    }
  };

  const handleCancelOrder = async () => {
    if (!order) return;
    setCancelling(true);
    try {
      const res = await fetch(`/api/session/orders/${encodeURIComponent(order.id)}/cancel`, {
        method: 'POST',
        headers: {
          ...buildHeaders(),
          'X-Requested-With': 'fetch',
        },
      });
      if (res.ok) {
        setConfirmCancelOpen(false);
        await fetchOrder();
      } else {
        const data = (await res.json().catch(() => ({}))) as { error?: string };
        setErrorMsg(data.error || ct.genericOrderError);
      }
    } finally {
      setCancelling(false);
    }
  };

  if (loading) {
    return <TrackingSkeleton />;
  }

  if (errorMsg || !order) {
    return (
      <Card className="fc-animate-scale-in mx-auto max-w-xl space-y-4 p-8 text-center">
        <XCircle className="mx-auto h-12 w-12 text-[var(--primary-text)]" aria-hidden="true" />
        <h2 className="text-xl font-black text-[var(--text)]">{ct.tracking.notFoundTitle}</h2>
        <p className="text-sm text-[var(--text2)]">{errorMsg || ct.tracking.notFoundBody}</p>
        <Link
          href={`/${locale}/menu`}
          className="brand-gradient brand-shadow inline-flex items-center justify-center rounded-2xl px-6 py-3 text-sm font-black text-white transition-all hover:-translate-y-0.5 hover:brightness-105 active:scale-[0.97]"
        >
          {ct.tracking.backToMenu}
        </Link>
      </Card>
    );
  }

  const activeStageIndex = Math.max(
    0,
    ORDERED_STAGES.indexOf(order.status as (typeof ORDERED_STAGES)[number]),
  );
  const progressPercent = (activeStageIndex / (ORDERED_STAGES.length - 1)) * 100;
  const stageIcons = [Clock, CheckCircle2, ChefHat, Truck, PackageCheck];
  const hasOwnerPii = Boolean(order.delivery_address || order.customer_phone || order.customer_name);
  const isActiveLive = order.status !== 'delivered' && order.status !== 'cancelled';

  return (
    <div className="fc-animate-fade-up space-y-6">
      {/* Header Status Card */}
      <Card>
        <div className="mx-5 mt-4 h-1 rounded-full brand-gradient opacity-90 sm:mx-8" aria-hidden="true" />
        <div className="space-y-6 px-5 pb-5 pt-4 sm:px-8 sm:pb-8">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <p className="text-xs font-extrabold uppercase tracking-wider text-[var(--text2)]">
                {ct.tracking.title}
              </p>
              <h1 className="mt-1 text-2xl font-black tabular-nums text-[var(--text)] sm:text-3xl">
                #{order.id}
              </h1>
              <p className="mt-1 inline-flex items-center gap-2 text-xs text-[var(--text2)]">
                {isActiveLive && !tabHidden ? (
                  <span className="relative flex h-2 w-2" aria-hidden="true">
                    <span className="fc-pulse-ring absolute inline-flex h-full w-full rounded-full bg-[var(--success)]" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-[var(--success)]" />
                  </span>
                ) : null}
                <span>{tabHidden ? ct.tracking.pausedHint : ct.tracking.subtitle}</span>
              </p>
            </div>

            <Button
              variant="outline"
              size="sm"
              disabled={refreshing}
              onClick={() => void fetchOrder(true)}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin text-[var(--primary)]' : ''}`}
                aria-hidden="true"
              />
              <span>{ct.tracking.refreshBtn}</span>
            </Button>
          </div>

          {/* 5-Stage Progress Stepper + Progress Rail */}
          {order.status === 'cancelled' ? (
            <div
              role="status"
              className="flex items-center gap-3 rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-4 text-[var(--primary-text)]"
            >
              <XCircle className="h-6 w-6 shrink-0" aria-hidden="true" />
              <span className="text-base font-black">{ct.tracking.stages.cancelled}</span>
            </div>
          ) : (
            <div className="space-y-3">
              <div
                className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--chip-bg)]"
                aria-hidden="true"
              >
                <div
                  className="brand-gradient h-full rounded-full transition-all duration-500 ease-[var(--ease-out-expo)]"
                  style={{ width: `${Math.max(8, progressPercent)}%` }}
                />
              </div>

              <ol className="grid gap-3 sm:grid-cols-5" aria-label={ct.tracking.title}>
                {ORDERED_STAGES.map((stage, idx) => {
                  const Icon = stageIcons[idx];
                  const reached = activeStageIndex >= idx;
                  const current = activeStageIndex === idx;
                  return (
                    <li
                      key={stage}
                      aria-current={current ? 'step' : undefined}
                      className={`flex items-center gap-3 rounded-2xl border p-3.5 transition-all duration-300 sm:flex-col sm:items-start ${
                        current
                          ? 'border-[var(--primary)] bg-[var(--primary)]/10 shadow-xs'
                          : reached
                            ? 'border-[var(--success)]/45 bg-[var(--success)]/10'
                            : 'border-[var(--border)] bg-[var(--bg-soft)] opacity-60'
                      }`}
                    >
                      <span className="relative inline-flex shrink-0">
                        {current && isActiveLive ? (
                          <span
                            className="fc-pulse-ring pointer-events-none absolute inset-0 rounded-xl bg-[var(--primary)]/35"
                            aria-hidden="true"
                          />
                        ) : null}
                        <span
                          className={`relative flex h-9 w-9 items-center justify-center rounded-xl transition-transform duration-300 ${
                            current
                              ? 'brand-gradient brand-shadow scale-105 text-white'
                              : reached
                                ? 'bg-[var(--success)] text-white'
                                : 'bg-[var(--chip-bg)] text-[var(--text2)]'
                          }`}
                        >
                          <Icon className="h-4 w-4" aria-hidden="true" />
                        </span>
                      </span>
                      <span className="text-xs font-black text-[var(--text)]">
                        {ct.tracking.stages[stage]}
                      </span>
                    </li>
                  );
                })}
              </ol>
            </div>
          )}

          {/* Payment & Fulfillment Strip */}
          <div className="grid gap-3 border-t border-[var(--border)] pt-5 sm:grid-cols-3">
            <div className="rounded-2xl bg-[var(--bg-soft)] p-3.5">
              <p className="text-[11px] font-bold uppercase text-[var(--text2)]">
                {ct.tracking.fulfillmentLabel}
              </p>
              <p className="mt-1 text-sm font-black text-[var(--text)]">
                {order.fulfillment_mode === 'pickup'
                  ? ct.tracking.fulfillmentPickup
                  : ct.tracking.fulfillmentDelivery}
              </p>
            </div>

            <div className="rounded-2xl bg-[var(--bg-soft)] p-3.5">
              <p className="text-[11px] font-bold uppercase text-[var(--text2)]">
                {ct.tracking.paymentMethodLabel}
              </p>
              <p className="mt-1 text-sm font-black uppercase text-[var(--text)]">
                {order.payment_method}
              </p>
            </div>

            <div className="rounded-2xl bg-[var(--bg-soft)] p-3.5">
              <p className="text-[11px] font-bold uppercase text-[var(--text2)]">
                {ct.tracking.paymentStatusLabel}
              </p>
              <div className="mt-1">
                <Badge
                  variant={order.payment_status === 'paid' ? 'success' : 'accent'}
                  className="rounded-lg px-2.5 py-0.5 text-xs font-black"
                >
                  {ct.tracking.paymentStates[order.payment_status] || order.payment_status}
                </Badge>
              </div>
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex flex-wrap items-center gap-3">
            {order.status !== 'cancelled' &&
            order.payment_status !== 'paid' &&
            (order.payment_method === 'click' || order.payment_method === 'payme') ? (
              <Button variant="brand" disabled={paying} onClick={handlePayNow}>
                {paying ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <CreditCard className="h-4 w-4" aria-hidden="true" />
                )}
                <span>{ct.tracking.payNowBtn}</span>
              </Button>
            ) : null}

            {order.status === 'new' && !confirmCancelOpen ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setConfirmCancelOpen(true)}
                className="text-[var(--text2)] hover:text-[var(--primary-text)]"
              >
                {ct.tracking.cancelOrderBtn}
              </Button>
            ) : null}

            {confirmCancelOpen ? (
              <div className="fc-animate-scale-in flex flex-wrap items-center gap-2 rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/8 p-2">
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={cancelling}
                  onClick={handleCancelOrder}
                >
                  {cancelling ? ct.tracking.cancellingBtn : ct.tracking.cancelConfirmBtn}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setConfirmCancelOpen(false)}
                >
                  {ct.tracking.keepOrderBtn}
                </Button>
              </div>
            ) : null}
          </div>
        </div>
      </Card>

      {/* Items + PII Guarded Details */}
      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="space-y-4 p-5 sm:p-6 lg:col-span-7">
          <h2 className="text-lg font-black text-[var(--text)]">{ct.tracking.itemsTitle}</h2>
          <ul className="divide-y divide-[var(--border)] text-sm">
            {order.items.map((item, idx) => {
              const title =
                getLocalizedField(item as unknown as Record<string, unknown>, 'name', locale) ||
                item.name ||
                'Taom';
              const qty = Number(item.qty || 1);
              const price = Number(item.price || 0);
              return (
                <li key={`${item.id || idx}`} className="flex items-center justify-between gap-3 py-3">
                  <span className="font-bold tabular-nums text-[var(--text)]">
                    {qty} × {title}
                  </span>
                  <span className="whitespace-nowrap font-extrabold tabular-nums text-[var(--text)]">
                    {formatPrice(price * qty, locale)}
                  </span>
                </li>
              );
            })}
          </ul>

          <div className="space-y-2 border-t border-[var(--border)] pt-4 text-sm">
            <div className="flex justify-between">
              <span className="text-[var(--text2)]">{ct.tracking.subtotalLabel}</span>
              <span className="font-bold tabular-nums text-[var(--text)]">
                {formatPrice(order.subtotal, locale)}
              </span>
            </div>
            {order.delivery_fee > 0 ? (
              <div className="flex justify-between">
                <span className="text-[var(--text2)]">{ct.tracking.deliveryFeeLabel}</span>
                <span className="font-bold tabular-nums text-[var(--text)]">
                  {formatPrice(order.delivery_fee, locale)}
                </span>
              </div>
            ) : null}
            {order.discount > 0 ? (
              <div className="flex justify-between text-[var(--success-text)]">
                <span>{ct.tracking.discountLabel}</span>
                <span className="font-bold tabular-nums">-{formatPrice(order.discount, locale)}</span>
              </div>
            ) : null}
            <div className="flex justify-between border-t border-[var(--border)] pt-2 text-base">
              <span className="font-black text-[var(--text)]">{ct.tracking.totalLabel}</span>
              <span className="text-lg font-black tabular-nums text-[var(--primary-text)]">
                {formatPrice(order.total, locale)}
              </span>
            </div>
          </div>
        </Card>

        <aside className="lg:col-span-5">
          <Card className="space-y-4 p-5 sm:p-6">
            {hasOwnerPii ? (
              <div className="space-y-3 text-sm">
                {order.delivery_address ? (
                  <div>
                    <p className="inline-flex items-center gap-1.5 text-xs font-extrabold uppercase text-[var(--text2)]">
                      <MapPin className="h-3.5 w-3.5 text-[var(--primary)]" aria-hidden="true" />
                      <span>{ct.tracking.addressLabel}</span>
                    </p>
                    <p className="mt-1 font-bold text-[var(--text)]">{order.delivery_address}</p>
                  </div>
                ) : null}

                {order.customer_phone ? (
                  <div>
                    <p className="inline-flex items-center gap-1.5 text-xs font-extrabold uppercase text-[var(--text2)]">
                      <Phone className="h-3.5 w-3.5 text-[var(--primary)]" aria-hidden="true" />
                      <span>{ct.tracking.phoneLabel}</span>
                    </p>
                    <p className="mt-1 font-bold tabular-nums text-[var(--text)]" dir="ltr">
                      {order.customer_phone}
                    </p>
                  </div>
                ) : null}

                {order.note ? (
                  <div>
                    <p className="text-xs font-extrabold uppercase text-[var(--text2)]">
                      {ct.tracking.noteLabel}
                    </p>
                    <p className="mt-1 text-xs text-[var(--text)]">{order.note}</p>
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="flex items-start gap-3 rounded-2xl bg-[var(--bg-soft)] p-4 text-xs leading-relaxed text-[var(--text2)]">
                <Shield className="mt-0.5 h-4 w-4 shrink-0 text-[var(--primary)]" aria-hidden="true" />
                <span>{ct.tracking.tokenPrivacyNotice}</span>
              </div>
            )}

            <Link
              href={`/${locale}/menu`}
              className="inline-flex w-full items-center justify-center rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] px-4 py-3 text-xs font-black text-[var(--text)] transition-colors hover:border-[var(--primary)]/40 hover:text-[var(--primary-text)]"
            >
              {ct.tracking.backToMenu}
            </Link>
          </Card>
        </aside>
      </div>
    </div>
  );
}
