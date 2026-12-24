'use client';

import React from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { UtensilsCrossed } from 'lucide-react';
import { Card } from '@/components/ui/card';
import { DEFAULT_LOCALE, getMessages, isLocale, type Locale } from '@/lib/i18n';

export default function LocaleNotFound() {
  const params = useParams();
  const rawLocale = typeof params?.locale === 'string' ? params.locale : '';
  const locale: Locale = isLocale(rawLocale) ? rawLocale : DEFAULT_LOCALE;
  const t = getMessages(locale);
  return (
    <div className="mx-auto flex max-w-xl flex-col items-center justify-center px-4 py-20 text-center">
      <Card className="fc-animate-scale-in w-full space-y-4 p-8 sm:p-10">
        <span
          className="fc-animate-float mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--primary)]/12 text-[var(--primary-text)]"
          aria-hidden="true"
        >
          <UtensilsCrossed className="h-7 w-7" />
        </span>
        <p className="font-[family-name:var(--font-display)] text-5xl font-black text-[var(--primary-text)]">
          404
        </p>
        <h1 className="text-2xl font-black text-[var(--text)]">{t.menu.noResultsTitle}</h1>
        <p className="text-sm text-[var(--text2)]">{t.menu.noResultsHint}</p>
        <div className="pt-2">
          <Link
            href={`/${locale}/menu`}
            className="brand-gradient brand-shadow inline-flex items-center justify-center rounded-2xl px-6 py-3 text-sm font-black text-white transition-all hover:-translate-y-0.5 hover:brightness-105 active:scale-[0.97]"
          >
            {t.cart.emptyCta}
          </Link>
        </div>
      </Card>
    </div>
  );
}
