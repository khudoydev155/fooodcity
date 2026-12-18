import React from 'react';
import type { Metadata } from 'next';
import { CheckoutPageView } from '@/components/CheckoutPageView';
import { fetchPaymentMethodsSafe, fetchPublicConfigSafe } from '@/lib/api';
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
    title: ct.title,
    description: ct.subtitle,
    robots: {
      index: false,
      follow: false,
    },
  };
}

export default async function CheckoutPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const ct = getCheckoutMessages(locale);

  const [config, paymentMethods] = await Promise.all([
    fetchPublicConfigSafe(),
    fetchPaymentMethodsSafe(),
  ]);

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6 sm:py-10">
      <div className="fc-animate-fade-up">
        <h1 className="text-3xl font-black tracking-tight text-[var(--text)]">{ct.title}</h1>
        <p className="mt-1 text-sm text-[var(--text2)]">{ct.subtitle}</p>
      </div>

      <CheckoutPageView
        locale={locale}
        config={config}
        initialPaymentMethods={paymentMethods}
      />
    </div>
  );
}
