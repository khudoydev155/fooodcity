import React, { Suspense } from 'react';
import type { Metadata } from 'next';
import { OrderTrackingView } from '@/components/OrderTrackingView';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import { isLocale, type Locale } from '@/lib/i18n';

export const dynamic = 'force-dynamic';

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string; id: string }>;
}): Promise<Metadata> {
  const { locale: rawLocale, id } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const ct = getCheckoutMessages(locale);

  return {
    title: `${ct.tracking.title} #${id}`,
    referrer: 'no-referrer',
    robots: {
      index: false,
      follow: false,
    },
  };
}

export default async function OrderTrackingPage({
  params,
}: {
  params: Promise<{ locale: string; id: string }>;
}) {
  const { locale: rawLocale, id } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const ct = getCheckoutMessages(locale);

  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-10">
      <Suspense
        fallback={
          <div className="brand-card rounded-3xl p-8 text-center text-sm font-bold text-[var(--text2)]">
            {ct.tracking.loading}
          </div>
        }
      >
        <OrderTrackingView locale={locale} orderId={id} />
      </Suspense>
    </div>
  );
}
