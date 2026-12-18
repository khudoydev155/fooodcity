'use client';

import React from 'react';
import Image from 'next/image';
import { Minus, Plus } from 'lucide-react';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { useCart } from '@/context/CartContext';
import { getMenuImage, stripEmoji, type MenuItem } from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, type Locale } from '@/lib/i18n';
import { flyToCart } from '@/lib/cartMotion';

export function DishCard({
  item,
  locale,
  onSelect,
  priority = false,
  showAddIcon = true,
}: {
  item: MenuItem;
  locale: Locale;
  onSelect: (item: MenuItem) => void;
  priority?: boolean;
  showAddIcon?: boolean;
}) {
  const t = getMessages(locale);
  const { hydrated, getItemQty, addItem, setQuantity } = useCart();

  const qty = hydrated ? getItemQty(item.id) : 0;
  const name = getLocalizedField(item, 'name', locale);
  const description = getLocalizedField(item, 'description', locale);
  const image = getMenuImage(item, true);
  const badgeText = stripEmoji(item.badge || '');
  const unavailable = item.is_available === false;

  return (
    <article
      data-category-id={item.category_id}
      data-product-id={item.id}
      className={`brand-card-interactive group flex flex-col overflow-hidden rounded-[var(--radius-ui)] border shadow-[var(--shadow-card)] ${
        unavailable
          ? 'border-[var(--border)] opacity-70'
          : qty > 0
            ? 'border-[var(--primary)]/45 ring-1 ring-[var(--primary)]/15 hover:-translate-y-1 hover:shadow-[var(--shadow-card-hover)]'
            : 'border-[var(--border)] hover:-translate-y-1 hover:shadow-[var(--shadow-card-hover)]'
      }`}
    >
      <button
        type="button"
        onClick={() => onSelect(item)}
        className="relative aspect-[4/3] w-full cursor-pointer overflow-hidden bg-[var(--chip-bg)] text-left"
        aria-label={name}
      >
        <Image
          src={image.src}
          alt={image.isPlaceholder ? '' : name}
          fill
          sizes="(max-width: 640px) 50vw, (max-width: 1024px) 50vw, 33vw"
          priority={priority}
          loading={priority ? 'eager' : undefined}
          className="dish-card-image"
        />

        {badgeText ? (
          <Badge
            variant="brand"
            className="absolute left-3 top-3 px-3 py-1 font-black"
          >
            {badgeText}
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
          <span className="absolute inset-x-0 bottom-0 bg-black/78 py-2 text-center text-sm font-extrabold text-white">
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
            <p className="mt-1.5 line-clamp-2 text-sm leading-relaxed text-[var(--text2)]">
              {description}
            </p>
          ) : null}
        </div>

        <div className="mt-4 flex items-center justify-between gap-2 pt-3.5">
          <span className="whitespace-nowrap text-base font-black tracking-tight tabular-nums text-[var(--text)]">
            {formatPrice(item.price, locale)}
          </span>

          {unavailable ? (
            <span className="rounded-xl bg-[var(--chip-bg)] px-3 py-2 text-sm font-bold text-[var(--text)]">
              {t.menu.unavailable}
            </span>
          ) : qty > 0 ? (
            <div className="inline-flex items-center gap-0.5 rounded-xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-1">
              <button
                type="button"
                onClick={() => setQuantity(item.id, qty - 1)}
                aria-label={`${name} -`}
                className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-[10px] bg-[var(--card-bg)] text-[var(--text)] transition-all duration-150 hover:text-[var(--primary-text)] active:scale-90 sm:h-10 sm:w-10"
              >
                <Minus className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <span
                key={qty}
                className="fc-animate-pop min-w-6 text-center text-sm font-black tabular-nums text-[var(--primary-text)] sm:min-w-7"
              >
                {qty}
              </span>
              <button
                type="button"
                onClick={(event) => {
                  addItem(item, 1);
                  flyToCart(event.currentTarget);
                }}
                aria-label={`${name} +`}
                className="brand-gradient flex h-9 w-9 cursor-pointer items-center justify-center rounded-[10px] text-white transition-all duration-150 hover:brightness-105 active:scale-90 sm:h-10 sm:w-10"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          ) : (
            <Button
              variant="brand"
              size="sm"
              onClick={(event) => {
                addItem(item, 1);
                flyToCart(event.currentTarget);
              }}
              className={`dish-card-add-button h-11 justify-center rounded-[var(--radius-ui)] ${
                showAddIcon ? 'w-11 px-0 sm:w-auto sm:px-4' : 'w-auto px-3'
              }`}
            >
              {showAddIcon ? <Plus className="h-3.5 w-3.5" aria-hidden="true" /> : null}
              <span className={showAddIcon ? 'sr-only sm:not-sr-only' : undefined}>
                {t.menu.addToCart}
              </span>
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}
