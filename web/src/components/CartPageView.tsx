'use client';

import React, { useEffect } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import {
  AlertTriangle,
  ArrowRight,
  Coins,
  Minus,
  Plus,
  RefreshCw,
  ShoppingBag,
  Trash2,
} from 'lucide-react';
import { CashLogo, ClickLogo, PaymeLogo } from './PaymentBadges';
import { Badge } from './ui/badge';
import { Card } from './ui/card';
import { useCart } from '@/context/CartContext';
import { getMenuImage, type PublicConfig } from '@/lib/api';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import { formatPrice, getLocalizedField, getMessages, type Locale } from '@/lib/i18n';

function CartSkeleton() {
  return (
    <div className="grid gap-6 lg:grid-cols-12" aria-busy="true">
      <div className="space-y-3 lg:col-span-7">
        {[0, 1, 2].map((idx) => (
          <Card key={idx} className="flex items-center gap-4 p-4">
            <div className="fc-skeleton h-20 w-20 shrink-0 rounded-2xl" />
            <div className="flex-1 space-y-2.5">
              <div className="fc-skeleton h-4 w-2/3 rounded-lg" />
              <div className="fc-skeleton h-3 w-1/3 rounded-lg" />
              <div className="flex items-center justify-between pt-1">
                <div className="fc-skeleton h-9 w-28 rounded-xl" />
                <div className="fc-skeleton h-4 w-20 rounded-lg" />
              </div>
            </div>
          </Card>
        ))}
      </div>
      <div className="lg:col-span-5">
        <Card className="space-y-4 p-6">
          <div className="fc-skeleton h-4 w-1/2 rounded-lg" />
          <div className="fc-skeleton h-4 w-full rounded-lg" />
          <div className="fc-skeleton h-8 w-full rounded-xl" />
          <div className="fc-skeleton h-12 w-full rounded-2xl" />
        </Card>
      </div>
    </div>
  );
}

export function CartPageView({
  locale,
  config,
}: {
  locale: Locale;
  config: PublicConfig;
}) {
  const t = getMessages(locale);
  const ct = getCheckoutMessages(locale);
  const {
    items,
    hydrated,
    availableCount,
    subtotal,
    syncing,
    syncError,
    syncReport,
    setQuantity,
    removeItem,
    removeUnavailable,
    clearCart,
    syncWithMenu,
  } = useCart();

  useEffect(() => {
    if (!hydrated || items.length === 0) return;
    void syncWithMenu();
    // Intentionally sync once on mount after localStorage hydration
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated]);

  const deliveryFee = config.available ? Math.max(0, Number(config.delivery.fee) || 0) : 0;
  const estimatedTotal = availableCount > 0 ? subtotal + deliveryFee : 0;

  if (!hydrated) {
    return <CartSkeleton />;
  }

  if (items.length === 0) {
    return (
      <Card className="fc-animate-scale-in flex flex-col items-center justify-center px-6 py-16 text-center">
        <span
          className="fc-animate-float flex h-16 w-16 items-center justify-center rounded-3xl bg-[var(--primary)]/12 text-[var(--primary-text)]"
          aria-hidden="true"
        >
          <ShoppingBag className="h-8 w-8" />
        </span>
        <h2 className="mt-5 text-2xl font-black text-[var(--text)]">{t.cart.emptyTitle}</h2>
        <p className="mt-2 max-w-md text-sm leading-relaxed text-[var(--text2)]">{t.cart.emptyBody}</p>
        <Link
          href={`/${locale}/menu`}
          className="brand-gradient brand-shadow group mt-6 inline-flex items-center gap-2 rounded-2xl px-6 py-3 text-sm font-black text-white transition-all duration-150 hover:-translate-y-0.5 hover:brightness-105 active:translate-y-0 active:scale-[0.97]"
        >
          <span>{t.cart.emptyCta}</span>
          <ArrowRight
            className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
            aria-hidden="true"
          />
        </Link>
      </Card>
    );
  }

  const hasUnavailable = items.some((entry) => !entry.is_available);

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Items Column */}
      <div className="space-y-4 lg:col-span-7">
        {/* Live Sync Status / Warnings */}
        {syncing ? (
          <div className="fc-animate-fade-in flex items-center gap-2.5 rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] px-4 py-3 text-xs font-bold text-[var(--text2)]">
            <RefreshCw className="h-4 w-4 animate-spin text-[var(--primary)]" aria-hidden="true" />
            <span>{t.cart.syncChecking}</span>
          </div>
        ) : null}
        {syncError ? (
          <div
            role="alert"
            className="flex items-center gap-2.5 rounded-2xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs font-bold text-[var(--text)]"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 text-red-600" aria-hidden="true" />
            <span>{t.cart.syncError}</span>
          </div>
        ) : null}

        {syncReport && (syncReport.priceUpdates.length > 0 || syncReport.unavailableItems.length > 0) ? (
          <div
            role="status"
            className="fc-animate-scale-in space-y-2 rounded-2xl border border-[var(--accent)]/50 bg-[var(--accent)]/12 p-4 text-xs"
          >
            <div className="flex items-center gap-2 font-black text-[var(--accent-text)]">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t.cart.syncNoticeTitle}</span>
            </div>
            {syncReport.priceUpdates.length > 0 ? (
              <p className="text-[var(--text)]">{t.cart.priceUpdatedNotice}</p>
            ) : null}
            {syncReport.unavailableItems.length > 0 ? (
              <div className="space-y-1 text-[var(--text)]">
                <p>{t.cart.unavailableRemovedNotice}</p>
                <ul className="list-disc pl-5 font-bold">
                  {syncReport.unavailableItems.map((u) => (
                    <li key={u.id}>{getLocalizedField(u as unknown as Record<string, unknown>, 'name', locale)}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Action Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-1">
          <Badge variant="outline" className="rounded-xl px-3 py-1.5 text-xs font-extrabold tabular-nums">
            {availableCount} {t.cart.itemsInCart}
          </Badge>
          <div className="flex items-center gap-3">
            {hasUnavailable ? (
              <button
                type="button"
                onClick={removeUnavailable}
                className="cursor-pointer rounded-lg px-2 py-1 text-xs font-extrabold text-[var(--primary-text)] transition-colors hover:bg-[var(--primary)]/10"
              >
                {t.cart.remove} ({t.cart.unavailableTag})
              </button>
            ) : null}
            <button
              type="button"
              onClick={clearCart}
              className="cursor-pointer rounded-lg px-2 py-1 text-xs font-extrabold text-[var(--text2)] transition-colors hover:bg-[var(--primary)]/10 hover:text-[var(--primary-text)]"
            >
              {t.cart.clearAll}
            </button>
          </div>
        </div>

        {/* Cart Line Items */}
        <ul className="fc-stagger space-y-3">
          {items.map((entry) => {
            const name = getLocalizedField(entry as unknown as Record<string, unknown>, 'name', locale);
            const image = getMenuImage(entry);
            const unavailable = !entry.is_available;

            return (
              <li
                key={entry.id}
                className={`brand-card-interactive flex items-center gap-4 rounded-3xl p-3.5 sm:p-4 ${
                  unavailable ? 'opacity-65' : ''
                }`}
              >
                <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-2xl bg-[var(--chip-bg)] sm:h-22 sm:w-22">
                  <Image
                    src={image.src}
                    alt={image.isPlaceholder ? '' : name}
                    fill
                    sizes="88px"
                    className="object-cover"
                  />
                </div>

                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="truncate text-sm font-black text-[var(--text)] sm:text-base">
                      {name}
                    </h3>
                    <button
                      type="button"
                      onClick={() => removeItem(entry.id)}
                      aria-label={`${t.cart.remove} ${name}`}
                      className="flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-xl text-[var(--text2)] transition-colors hover:bg-[var(--primary)]/10 hover:text-[var(--primary-text)] active:scale-95"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-bold tabular-nums text-[var(--text2)]">
                      {formatPrice(entry.price, locale)}
                    </span>
                    {entry.previousPrice !== undefined && entry.previousPrice !== entry.price ? (
                      <Badge variant="accent" className="rounded-md px-1.5 py-0.5 text-[11px]">
                        {t.cart.priceChangedTag}: {formatPrice(entry.previousPrice, locale)} → {formatPrice(entry.price, locale)}
                      </Badge>
                    ) : null}
                    {unavailable ? (
                      <Badge variant="soft" className="rounded-md px-2 py-0.5 text-[11px]">
                        {t.cart.unavailableTag}
                      </Badge>
                    ) : null}
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <div className="inline-flex items-center gap-1 rounded-xl border border-[var(--border)] bg-[var(--bg-soft)] p-0.5">
                      <button
                        type="button"
                        onClick={() => setQuantity(entry.id, entry.qty - 1)}
                        aria-label={`${name} -`}
                        className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg text-[var(--text)] transition-colors hover:bg-[var(--card-bg)] active:scale-90"
                      >
                        <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                      <span
                        key={entry.qty}
                        className="fc-animate-pop min-w-7 text-center text-sm font-black tabular-nums text-[var(--text)]"
                      >
                        {entry.qty}
                      </span>
                      <button
                        type="button"
                        disabled={unavailable}
                        onClick={() => setQuantity(entry.id, entry.qty + 1)}
                        aria-label={`${name} +`}
                        className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg text-[var(--text)] transition-colors hover:bg-[var(--card-bg)] active:scale-90 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>

                    <span className="whitespace-nowrap text-sm font-black tabular-nums text-[var(--text)]">
                      {unavailable ? '—' : formatPrice(entry.price * entry.qty, locale)}
                    </span>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      {/* Summary Column */}
      <aside className="space-y-4 lg:col-span-5">
        <Card className="sticky top-24">
          <div className="mx-5 mt-4 h-1 rounded-full brand-gradient opacity-90 sm:mx-6" aria-hidden="true" />
          <div className="space-y-5 px-5 pb-5 pt-4 sm:px-6 sm:pb-6">
            <div className="space-y-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-[var(--text2)]">{t.cart.subtotalLabel}</span>
                <span className="font-extrabold tabular-nums text-[var(--text)]">
                  {formatPrice(subtotal, locale)}
                </span>
              </div>

              {deliveryFee > 0 ? (
                <div className="flex items-center justify-between">
                  <span className="text-[var(--text2)]">{t.cart.deliveryFeeLabel}</span>
                  <span className="font-extrabold tabular-nums text-[var(--text)]">
                    {formatPrice(deliveryFee, locale)}
                  </span>
                </div>
              ) : null}

              <div className="flex items-center justify-between border-t border-[var(--border)] pt-3 text-base">
                <span className="font-black text-[var(--text)]">{t.cart.estimatedTotalLabel}</span>
                <span className="text-xl font-black tabular-nums text-[var(--primary-text)]">
                  {formatPrice(estimatedTotal, locale)}
                </span>
              </div>
            </div>

            <div className="space-y-2.5 rounded-2xl bg-[var(--bg-soft)] p-3.5 text-xs leading-relaxed text-[var(--text2)]">
              <p>{t.cart.serverQuoteHint}</p>
              <p className="inline-flex items-center gap-1.5 font-extrabold text-[var(--accent-text)]">
                <Coins className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{t.cart.loyaltyHintPrefix}</span>
              </p>
            </div>

            {!config.is_active ? (
              <div
                role="alert"
                className="rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-4 text-xs font-bold text-[var(--primary-text)]"
              >
                <p className="font-black">{ct.storeClosedTitle}</p>
                <p className="mt-1">{config.disabled_message || ct.storeClosedFallback}</p>
              </div>
            ) : null}

            <div className="flex flex-col gap-2.5">
              {config.is_active && availableCount > 0 ? (
                <Link
                  href={`/${locale}/checkout`}
                  className="brand-gradient brand-shadow group inline-flex items-center justify-center gap-2 rounded-2xl px-5 py-3.5 text-sm font-black text-white transition-all duration-150 hover:-translate-y-0.5 hover:brightness-105 active:translate-y-0 active:scale-[0.98]"
                >
                  <span>{ct.proceedFromCart}</span>
                  <ArrowRight
                    className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                </Link>
              ) : (
                <span
                  aria-disabled="true"
                  className="inline-flex cursor-not-allowed items-center justify-center rounded-2xl bg-[var(--chip-bg)] px-5 py-3.5 text-sm font-black text-[var(--text2)] opacity-60"
                >
                  {ct.proceedFromCart}
                </span>
              )}

              <Link
                href={`/${locale}/menu`}
                className="inline-flex items-center justify-center rounded-xl border border-[var(--border)] bg-[var(--card-bg)] px-4 py-2.5 text-xs font-extrabold text-[var(--text)] transition-colors hover:border-[var(--primary)]/40 hover:text-[var(--primary-text)]"
              >
                {t.cart.continueShopping}
              </Link>
            </div>

            {/* Accepted Payment Methods */}
            <div className="border-t border-[var(--border)] pt-4">
              <p className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--text2)]">
                {t.cart.acceptedPayments}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                {config.payment_methods.click ? <ClickLogo size={30} /> : null}
                {config.payment_methods.payme ? <PaymeLogo size={30} /> : null}
                {config.payment_methods.cash ? <CashLogo size={30} label={t.footer.cashLabel} /> : null}
              </div>
            </div>
          </div>
        </Card>
      </aside>
    </div>
  );
}
