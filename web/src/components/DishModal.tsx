'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import { Check, Minus, Plus, Sparkles, X } from 'lucide-react';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { useCart } from '@/context/CartContext';
import { resolveMediaUrl, type MenuItem } from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, type Locale } from '@/lib/i18n';

function DishModalContent({
  item,
  locale,
  onClose,
}: {
  item: MenuItem;
  locale: Locale;
  onClose: () => void;
}) {
  const t = getMessages(locale);
  const { addItem, getItemQty, hydrated } = useCart();
  const [modalQty, setModalQty] = useState(1);
  const [closing, setClosing] = useState(false);

  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const exitTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const beginClose = useCallback(() => {
    if (closing) return;
    const reduced =
      typeof window !== 'undefined' &&
      window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      onClose();
      return;
    }
    setClosing(true);
    exitTimerRef.current = setTimeout(() => {
      onClose();
    }, 170);
  }, [closing, onClose]);

  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const focusRaf = requestAnimationFrame(() => {
      closeBtnRef.current?.focus();
    });

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        beginClose();
        return;
      }
      if (e.key === 'Tab' && panelRef.current) {
        const focusables = panelRef.current.querySelectorAll<HTMLElement>(
          'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      cancelAnimationFrame(focusRaf);
      if (exitTimerRef.current) clearTimeout(exitTimerRef.current);
      window.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = prevOverflow;
      if (previouslyFocused && typeof previouslyFocused.focus === 'function') {
        previouslyFocused.focus();
      }
    };
  }, [beginClose]);

  const existingQty = hydrated ? getItemQty(item.id) : 0;
  const name = getLocalizedField(item, 'name', locale);
  const description = getLocalizedField(item, 'description', locale);
  const mediaSrc = resolveMediaUrl(item.image_url || item.image_thumb_url);
  const unavailable = item.is_available === false;

  const handleConfirmAdd = () => {
    if (unavailable || closing) return;
    addItem(item, modalQty);
    beginClose();
  };

  return (
    <div
      className={`fixed inset-0 z-50 flex items-end justify-center bg-black/65 p-0 backdrop-blur-sm sm:items-center sm:p-4 ${
        closing ? 'fc-modal-backdrop-exit' : 'fc-animate-fade-in'
      }`}
      role="dialog"
      aria-modal="true"
      aria-labelledby="dish-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) beginClose();
      }}
    >
      <div
        ref={panelRef}
        className={`relative flex max-h-[92dvh] w-full max-w-lg flex-col overflow-hidden rounded-t-3xl border border-[var(--border)] bg-[var(--card-bg)] shadow-2xl sm:rounded-3xl ${
          closing ? 'fc-modal-panel-exit' : 'fc-modal-panel-enter'
        }`}
      >
        {/* Mobile Sheet Drag Indicator */}
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-1/2 top-2.5 z-20 h-1 w-10 -translate-x-1/2 rounded-full bg-white/75 shadow-xs sm:hidden"
        />

        <button
          ref={closeBtnRef}
          type="button"
          onClick={beginClose}
          aria-label={t.menu.closeModal}
          className="absolute right-3.5 top-3.5 z-10 flex h-10 w-10 cursor-pointer items-center justify-center rounded-full bg-black/60 text-white backdrop-blur-md transition-all duration-150 hover:bg-black/80 active:scale-95"
        >
          <X className="h-5 w-5" aria-hidden="true" />
        </button>

        <div className="relative aspect-[16/11] w-full shrink-0 bg-[var(--chip-bg)]">
          {mediaSrc ? (
            <Image
              src={mediaSrc}
              alt={name}
              fill
              sizes="(max-width: 640px) 100vw, 520px"
              className="object-cover"
            />
          ) : (
            <div className="dish-fallback-surface relative flex h-full w-full items-center justify-center">
              <span
                className="pointer-events-none absolute h-44 w-44 rounded-full border border-dashed border-[var(--primary)]/18"
                aria-hidden="true"
              />
              <span
                className="pointer-events-none absolute h-28 w-28 rounded-full bg-white/65 shadow-sm dark:bg-white/10"
                aria-hidden="true"
              />
              <span className="relative text-6xl drop-shadow-sm">{item.emoji || '🍽️'}</span>
            </div>
          )}

          {item.badge ? (
            <Badge
              variant="brand"
              className="absolute bottom-3 left-4 px-3 py-1 text-xs font-black uppercase shadow-sm"
            >
              {item.badge}
            </Badge>
          ) : null}
        </div>

        <div className="flex-1 overflow-y-auto p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <h2 id="dish-modal-title" className="text-xl font-black leading-tight text-[var(--text)]">
              {name}
            </h2>
            <span className="shrink-0 whitespace-nowrap text-lg font-black tabular-nums text-[var(--primary-text)]">
              {formatPrice(item.price, locale)}
            </span>
          </div>

          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <Badge
              variant="outline"
              className="rounded-lg border-[var(--chip-border)] bg-[var(--chip-bg)] px-2.5 py-1 text-xs font-bold"
            >
              <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
              <span>{t.menu.freshPrepared}</span>
            </Badge>

            {existingQty > 0 ? (
              <Badge variant="success" className="rounded-lg px-2.5 py-1 text-xs font-extrabold tabular-nums">
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {t.menu.inCart}: {existingQty}
                </span>
              </Badge>
            ) : null}
          </div>

          {description ? (
            <p className="mt-4 text-sm leading-relaxed text-[var(--text2)]">{description}</p>
          ) : null}
        </div>

        <div className="flex items-center justify-between gap-3 border-t border-[var(--border)] bg-[var(--bg-soft)] p-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6 sm:pb-4">
          <div
            className="inline-flex items-center gap-1 rounded-xl border border-[var(--border)] bg-[var(--card-bg)] p-1 shadow-2xs"
            aria-label={t.menu.quantity}
          >
            <button
              type="button"
              disabled={unavailable || modalQty <= 1}
              onClick={() => setModalQty((q) => Math.max(1, q - 1))}
              className="flex h-10 w-10 cursor-pointer items-center justify-center rounded-lg text-[var(--text)] transition-colors hover:bg-[var(--chip-bg)] active:scale-90 disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="-"
            >
              <Minus className="h-4 w-4" aria-hidden="true" />
            </button>
            <span
              key={modalQty}
              className="fc-animate-pop min-w-8 text-center text-sm font-black tabular-nums text-[var(--text)]"
            >
              {modalQty}
            </span>
            <button
              type="button"
              disabled={unavailable || modalQty >= 20}
              onClick={() => setModalQty((q) => Math.min(20, q + 1))}
              className="flex h-10 w-10 cursor-pointer items-center justify-center rounded-lg text-[var(--text)] transition-colors hover:bg-[var(--chip-bg)] active:scale-90 disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="+"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <Button
            variant="brand"
            disabled={unavailable}
            onClick={handleConfirmAdd}
            className="h-12 flex-1"
          >
            {unavailable
              ? t.menu.unavailable
              : `${existingQty > 0 ? t.menu.addMore : t.menu.addToCart} • ${formatPrice(item.price * modalQty, locale)}`}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function DishModal({
  item,
  locale,
  onClose,
}: {
  item: MenuItem | null;
  locale: Locale;
  onClose: () => void;
}) {
  if (!item) return null;
  return <DishModalContent key={item.id} item={item} locale={locale} onClose={onClose} />;
}
