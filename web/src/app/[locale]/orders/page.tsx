import React from 'react';
import type { Metadata } from 'next';
import { OrdersHistoryView } from '@/components/OrdersHistoryView';
import { fetchPublicConfigSafe } from '@/lib/api';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import { isLocale, type Locale } from '@/lib/i18n';

export const dynamic = 'force-dynamic';

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const ct = getCheckoutMessages(locale);

  return {
    title: ct.ordersHistory.title,
    description: ct.ordersHistory.subtitle,
    robots: {
      index: false,
      follow: false,
    },
  };
}

export default async function OrdersHistoryPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const ct = getCheckoutMessages(locale);
  const config = await fetchPublicConfigSafe();

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6 sm:py-10">
      <div className="fc-animate-fade-up">
        <h1 className="text-3xl font-black tracking-tight text-[var(--text)]">{ct.ordersHistory.title}</h1>
        <p className="mt-1 text-sm text-[var(--text2)]">{ct.ordersHistory.subtitle}</p>
      </div>

      <OrdersHistoryView locale={locale} config={config} />
    </div>
  );
}
