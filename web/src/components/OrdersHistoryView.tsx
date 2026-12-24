'use client';

import React, { useCallback, useEffect, useReducer, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, Clock, Package, ShoppingBag } from 'lucide-react';
import { TelegramVerifyStep } from './TelegramVerifyStep';
import { Alert } from './ui/alert';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card } from './ui/card';
import { Skeleton } from './ui/skeleton';
import { CashLogo, ClickLogo, PaymeLogo } from './PaymentBadges';
import type { PublicConfig, WebSessionUser } from '@/lib/api';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import { INITIAL_PHONE_AUTH_STATE, phoneAuthReducer } from '@/lib/checkoutMachine';
import { formatPrice, getLocalizedField, type Locale } from '@/lib/i18n';

interface WebOrderSummary {
  id: string;
  status: 'new' | 'confirmed' | 'cooking' | 'delivering' | 'delivered' | 'cancelled';
  created_at: string;
  total: number;
  payment_method?: string;
  payment_status?: string;
  items?: Array<{
    name?: string;
    name_uz?: string;
    name_ru?: string;
    name_en?: string;
    qty?: number;
  }>;
}

export function OrdersHistoryView({
  locale,
  config,
}: {
  locale: Locale;
  config: PublicConfig;
}) {
  const ct = getCheckoutMessages(locale);
  const [authState, dispatchAuth] = useReducer(phoneAuthReducer, INITIAL_PHONE_AUTH_STATE);
  const [customerName, setCustomerName] = useState('');
  const [orders, setOrders] = useState<WebOrderSummary[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadOrdersList = useCallback(async () => {
    setErrorMsg(null);
    try {
      const res = await fetch('/api/session/orders?limit=25', { cache: 'no-store' });
      if (res.status === 401) {
        dispatchAuth({ type: 'LOGGED_OUT' });
        setOrders([]);
        return;
      }
      if (!res.ok) {
        setErrorMsg(ct.ordersHistory.error);
        return;
      }
      const data = (await res.json()) as unknown;
      setOrders(Array.isArray(data) ? (data as WebOrderSummary[]) : []);
    } catch {
      setErrorMsg(ct.ordersHistory.error);
    } finally {
      setLoading(false);
    }
  }, [ct.ordersHistory.error]);

  useEffect(() => {
    let active = true;
    const init = async () => {
      try {
        const meRes = await fetch('/api/session/me', { cache: 'no-store' });
        if (!active) return;
        if (meRes.ok) {
          const meJson = (await meRes.json()) as {
            authenticated?: boolean;
            user?: WebSessionUser | null;
          };
          if (meJson.authenticated && meJson.user) {
            dispatchAuth({ type: 'SESSION_LOADED', user: meJson.user });
            setCustomerName(meJson.user.full_name || '');
            await loadOrdersList();
            return;
          }
        }
      } catch {
        // show verification step
      } finally {
        if (active) setLoading(false);
      }
    };
    void init();
    return () => {
      active = false;
    };
  }, [loadOrdersList]);

  return (
    <div className="space-y-6">
      <TelegramVerifyStep
        locale={locale}
        turnstileEnabled={config.auth.turnstile_enabled}
        turnstileSiteKey={config.auth.turnstile_site_key}
        authState={authState}
        dispatchAuth={dispatchAuth}
        customerName={customerName}
        onCustomerNameChange={setCustomerName}
        onVerified={(user) => {
          if (user.full_name) setCustomerName((prev) => prev || user.full_name);
          setLoading(true);
          void loadOrdersList();
        }}
      />

      {authState.status !== 'verified' ? (
        <Card className="p-6 text-center text-sm font-semibold text-[var(--text2)]">
          {ct.ordersHistory.authHint}
        </Card>
      ) : loading ? (
        <div className="space-y-3" aria-busy="true">
          {[0, 1, 2].map((idx) => (
            <Card key={idx} className="space-y-3 p-5">
              <Skeleton className="h-5 w-1/3 rounded-lg" />
              <Skeleton className="h-4 w-2/3 rounded-lg" />
            </Card>
          ))}
        </div>
      ) : errorMsg ? (
        <Alert variant="destructive" role="alert" className="flex items-center justify-between gap-3">
          <p className="text-xs font-bold">{errorMsg}</p>
          <Button type="button" size="sm" variant="outline" onClick={() => void loadOrdersList()}>
            {ct.tracking.refreshBtn}
          </Button>
        </Alert>
      ) : !orders || orders.length === 0 ? (
        <Card className="flex flex-col items-center justify-center px-6 py-14 text-center">
          <span
            className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--primary)]/12 text-[var(--primary-text)]"
            aria-hidden="true"
          >
            <ShoppingBag className="h-7 w-7" />
          </span>
          <h2 className="mt-4 text-xl font-black text-[var(--text)]">{ct.ordersHistory.emptyTitle}</h2>
          <p className="mt-1.5 max-w-md text-sm text-[var(--text2)]">{ct.ordersHistory.emptyBody}</p>
          <Link
            href={`/${locale}/menu`}
            className="brand-gradient brand-shadow mt-5 inline-flex items-center gap-2 rounded-2xl px-5 py-2.5 text-sm font-black text-white"
          >
            <span>{ct.ordersHistory.emptyCta}</span>
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </Card>
      ) : (
        <div className="space-y-4">
          {orders.map((order) => {
            const stageLabel = ct.tracking.stages[order.status] || order.status;
            const summaryItems = (order.items || [])
              .slice(0, 3)
              .map(
                (i) =>
                  `${i.qty ?? 1}× ${getLocalizedField(i as unknown as Record<string, unknown>, 'name', locale) || i.name || 'Dish'}`,
              )
              .join(', ');
            const dateStr = order.created_at
              ? new Date(order.created_at).toLocaleString(locale === 'ru' ? 'ru-RU' : locale === 'en' ? 'en-US' : 'uz-UZ')
              : '';
            return (
              <Card key={order.id} className="p-5 transition-colors hover:border-[var(--primary)]/40">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <Package className="h-4 w-4 text-[var(--primary)]" aria-hidden="true" />
                      <span className="text-base font-black tabular-nums text-[var(--text)]">
                        #{order.id}
                      </span>
                      <Badge
                        variant={
                          order.status === 'delivered'
                            ? 'success'
                            : order.status === 'cancelled'
                              ? 'brand'
                              : 'accent'
                        }
                        className="rounded-lg px-2 py-0.5 text-[11px] font-black"
                      >
                        {stageLabel}
                      </Badge>
                    </div>
                    {dateStr ? (
                      <p className="inline-flex items-center gap-1 text-xs text-[var(--text2)]">
                        <Clock className="h-3 w-3" aria-hidden="true" />
                        <span>{dateStr}</span>
                      </p>
                    ) : null}
                    {summaryItems ? (
                      <p className="text-xs font-semibold text-[var(--text2)]">{summaryItems}</p>
                    ) : null}
                  </div>

                  <div className="flex items-center gap-4">
                    <div className="text-right">
                      <p className="text-base font-black tabular-nums text-[var(--text)]">
                        {formatPrice(order.total, locale)}
                      </p>
                      {order.payment_method ? (
                        <div className="mt-1 inline-flex items-center justify-end gap-1.5 text-[11px] font-bold uppercase text-[var(--text2)]">
                          {order.payment_method === 'click' ? <ClickLogo size={22} /> : order.payment_method === 'payme' ? <PaymeLogo size={22} /> : <CashLogo size={22} label={ct.paymentMethods.cash} />}
                          <span>{order.payment_method === 'cash' ? ct.paymentMethods.cash : order.payment_method}</span>
                        </div>
                      ) : null}
                    </div>
                    <Link
                      href={`/${locale}/orders/${encodeURIComponent(order.id)}`}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--primary)]/10 px-3.5 py-2 text-xs font-black text-[var(--primary-text)] transition-colors hover:bg-[var(--primary)]/18"
                    >
                      <span>{ct.ordersHistory.viewOrderBtn}</span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
