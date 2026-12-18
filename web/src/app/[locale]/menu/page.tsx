import React, { Suspense } from 'react';
import type { Metadata } from 'next';
import { BurgerMark } from '@/components/BurgerMark';
import { MenuCatalogView } from '@/components/MenuCatalogView';
import { fetchMenuCatalogSafe, fetchPublicConfigSafe } from '@/lib/api';
import { getMessages, isLocale, resolveBrandName, type Locale } from '@/lib/i18n';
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
  const config = await fetchPublicConfigSafe();
  const siteName = resolveBrandName(config.site_name);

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
  const catalog = await fetchMenuCatalogSafe();

  return (
    <div className="page-gutter space-y-6 py-6 sm:py-10">
      <header className="menu-page-intro fc-animate-fade-up">
        <div className="menu-page-intro-copy">
          <h1 className="m-0 text-[clamp(48px,7vw,84px)] font-black leading-[0.92] tracking-[-0.04em] text-[var(--card-bg)]">
            {t.menu.title}
          </h1>
          <p className="mt-4 text-lg">{t.menu.subtitle}</p>
        </div>
        <BurgerMark className="menu-page-mark" />
      </header>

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
