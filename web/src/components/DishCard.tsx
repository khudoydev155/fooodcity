'use client';

import React from 'react';
import Image from 'next/image';
import { Minus, Plus } from 'lucide-react';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { useCart } from '@/context/CartContext';
import { resolveMediaUrl, type MenuItem } from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, type Locale } from '@/lib/i18n';

export function DishCard({
  item,
  locale,
  onSelect,
  priority = false,
}: {
  item: MenuItem;
  locale: Locale;
  onSelect: (item: MenuItem) => void;
  priority?: boolean;
}) {
  const t = getMessages(locale);
  const { hydrated, getItemQty, addItem, setQuantity } = useCart();

  const qty = hydrated ? getItemQty(item.id) : 0;
  const name = getLocalizedField(item, 'name', locale);
  const description = getLocalizedField(item, 'description', locale);
  const mediaSrc = resolveMediaUrl(item.image_thumb_url || item.image_url);
  const unavailable = item.is_available === false;

  return (
    <article
      className={`brand-card-interactive group flex flex-col overflow-hidden rounded-3xl ${
        unavailable
          ? 'opacity-70'
          : qty > 0
            ? 'border-[var(--primary)]/35 ring-1 ring-[var(--primary)]/15 hover:-translate-y-1'
            : 'hover:-translate-y-1'
      }`}
    >
      <button
        type="button"
        onClick={() => onSelect(item)}
        className="relative aspect-[4/3] w-full cursor-pointer overflow-hidden bg-[var(--chip-bg)] text-left"
        aria-label={name}
      >
        {mediaSrc ? (
          <>
            <Image
              src={mediaSrc}
              alt={name}
              fill
              sizes="(max-width: 640px) 100vw, (max-width: 1024px) 50vw, 33vw"
              priority={priority}
              loading={priority ? 'eager' : undefined}
              className="object-cover transition-transform duration-500 ease-[var(--ease-out-expo)] group-hover:scale-105"
            />
            <div
              className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-black/30 to-transparent opacity-0 transition-opacity duration-300 group-hover:opacity-100"
              aria-hidden="true"
            />
          </>
        ) : (
          <div className="dish-fallback-surface relative flex h-full w-full items-center justify-center overflow-hidden">
            <span
              className="pointer-events-none absolute h-40 w-40 rounded-full border border-dashed border-[var(--primary)]/18 transition-transform duration-500 group-hover:rotate-12 group-hover:scale-105"
              aria-hidden="true"
            />
            <span
              className="pointer-events-none absolute h-26 w-26 rounded-full border border-[var(--primary)]/10 bg-white/65 shadow-sm transition-transform duration-300 ease-[var(--ease-spring)] group-hover:scale-110 dark:bg-white/10"
              aria-hidden="true"
            />
            <span className="relative text-5xl drop-shadow-sm transition-transform duration-300 ease-[var(--ease-spring)] group-hover:scale-115 group-hover:-rotate-3">
              {item.emoji || '🍽️'}
            </span>
          </div>
        )}

        {item.badge ? (
          <Badge
            variant="brand"
            className="absolute left-3 top-3 px-3 py-1 text-[11px] font-black uppercase tracking-wide shadow-sm"
          >
            {item.badge}
          </Badge>
        ) : null}

        {!unavailable && qty > 0 ? (
          <span
            key={qty}
            className="fc-animate-pop brand-gradient brand-shadow absolute right-3 top-3 inline-flex h-7 min-w-7 items-center justify-center rounded-full px-2 text-xs font-black tabular-nums text-white ring-2 ring-white/80 dark:ring-[var(--card-bg)]"
            aria-label={`${t.menu.inCart}: ${qty}`}
          >
            ×{qty}
          </span>
        ) : null}

        {unavailable ? (
          <span className="absolute inset-x-0 bottom-0 bg-black/78 py-1.5 text-center text-xs font-extrabold uppercase tracking-wider text-white backdrop-blur-xs">
            {t.menu.unavailable}
          </span>
        ) : null}
      </button>

      <div className="flex flex-1 flex-col justify-between p-4 sm:p-5">
        <div>
          <button
            type="button"
            onClick={() => onSelect(item)}
            className="cursor-pointer text-left font-[family-name:var(--font-display)] text-base font-black leading-snug text-[var(--text)] transition-colors hover:text-[var(--primary-text)]"
          >
            {name}
          </button>
          {description ? (
            <p className="mt-1.5 line-clamp-2 text-xs leading-relaxed text-[var(--text2)]">
              {description}
            </p>
          ) : null}
        </div>

        <div className="mt-4 flex items-center justify-between gap-2 border-t border-[var(--border)]/60 pt-3.5">
          <span className="whitespace-nowrap text-base font-black tracking-tight tabular-nums text-[var(--text)]">
            {formatPrice(item.price, locale)}
          </span>

          {unavailable ? (
            <span className="rounded-xl border border-[var(--border)] bg-[var(--chip-bg)] px-3 py-2 text-xs font-bold text-[var(--text2)]">
              {t.menu.unavailable}
            </span>
          ) : qty > 0 ? (
            <div className="inline-flex items-center gap-1 rounded-xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-1">
              <button
                type="button"
                onClick={() => setQuantity(item.id, qty - 1)}
                aria-label={`${name} -`}
                className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg bg-[var(--card-bg)] text-[var(--text)] shadow-xs transition-all duration-150 hover:text-[var(--primary-text)] active:scale-90"
              >
                <Minus className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <span
                key={qty}
                className="fc-animate-pop min-w-7 text-center text-sm font-black tabular-nums text-[var(--primary-text)]"
              >
                {qty}
              </span>
              <button
                type="button"
                onClick={() => addItem(item, 1)}
                aria-label={`${name} +`}
                className="brand-gradient flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg text-white shadow-xs transition-all duration-150 hover:brightness-105 active:scale-90"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          ) : (
            <Button
              variant="brand"
              size="sm"
              onClick={() => addItem(item, 1)}
              className="h-10 rounded-xl px-4"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t.menu.addToCart}</span>
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}
