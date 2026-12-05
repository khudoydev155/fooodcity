import React, { Suspense } from 'react';
import type { Metadata } from 'next';
import { MenuCatalogView } from '@/components/MenuCatalogView';
import { fetchMenuCatalog, fetchPublicConfig } from '@/lib/api';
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
  const config = await fetchPublicConfig();
  const siteName = config.site_name || 'Food City';

  return {
    title: t.meta.menuTitle,
    description: t.meta.menuDescription,
    alternates: buildLocaleAlternates(locale, '/menu'),
    openGraph: {
      title: `${t.meta.menuTitle} | ${siteName}`,
      description: t.meta.menuDescription,
    },
  };
}

export default async function MenuPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const catalog = await fetchMenuCatalog();

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6 sm:py-10">
      <div className="fc-animate-fade-up">
        <h1 className="text-3xl font-black tracking-tight text-[var(--text)]">{t.menu.title}</h1>
        <p className="mt-1 text-sm text-[var(--text2)]">{t.menu.subtitle}</p>
      </div>

      <Suspense
        fallback={
          <div className="brand-card rounded-3xl p-8 text-center text-sm font-bold text-[var(--text2)]">
            {t.menu.catalogEmptyTitle}
          </div>
        }
      >
        <MenuCatalogView
          categories={catalog.categories}
          items={catalog.items}
          locale={locale}
          catalogAvailable={catalog.available}
        />
      </Suspense>
    </div>
  );
}
