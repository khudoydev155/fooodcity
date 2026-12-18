import React from 'react';
import type { Metadata } from 'next';
import { CartPageView } from '@/components/CartPageView';
import { fetchPublicConfigSafe } from '@/lib/api';
import { getMessages, isLocale, type Locale } from '@/lib/i18n';
import { buildLocaleAlternates } from '@/lib/seo';

export const revalidate = 45;

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);

  return {
    title: t.meta.cartTitle,
    description: t.meta.cartDescription,
    alternates: buildLocaleAlternates(locale, '/cart'),
    robots: {
      index: false,
      follow: false,
    },
  };
}

export default async function CartPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const config = await fetchPublicConfigSafe();

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6 sm:py-10">
      <div className="fc-animate-fade-up">
        <h1 className="text-3xl font-black tracking-tight text-[var(--text)]">{t.cart.title}</h1>
        <p className="mt-1 text-sm text-[var(--text2)]">{t.cart.subtitle}</p>
      </div>

      <CartPageView locale={locale} config={config} />
    </div>
  );
}
