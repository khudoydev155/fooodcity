import React from 'react';
import type { Metadata } from 'next';
import { Nunito, Oswald } from 'next/font/google';
import { notFound } from 'next/navigation';
import '../globals.css';
import { Footer } from '@/components/Footer';
import { Header } from '@/components/Header';
import { MobileCartBar } from '@/components/MobileCartBar';
import { PageTransition } from '@/components/PageTransition';
import { CartProvider } from '@/context/CartContext';
import { fetchPublicConfigSafe, getSiteUrl } from '@/lib/api';
import { getMessages, isLocale, resolveBrandName, SUPPORTED_LOCALES, type Locale } from '@/lib/i18n';
import { buildLocaleAlternates, buildRestaurantJsonLd } from '@/lib/seo';

const nunito = Nunito({
  subsets: ['latin', 'latin-ext', 'cyrillic', 'cyrillic-ext'],
  weight: ['400', '600', '700', '800', '900'],
  variable: '--font-nunito',
  display: 'swap',
});

const oswald = Oswald({
  subsets: ['latin', 'latin-ext', 'cyrillic', 'cyrillic-ext'],
  weight: ['600', '700'],
  variable: '--font-display',
  display: 'swap',
});

const THEME_INIT_SCRIPT = `(function(){try{var t=localStorage.getItem('foodcity_web_theme');if(t==='dark'||t==='light'){document.documentElement.dataset.theme=t;}else if(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches){document.documentElement.dataset.theme='dark';}}catch(e){}})();`;

export const dynamicParams = false;
export const revalidate = 45;

export function generateStaticParams() {
  return SUPPORTED_LOCALES.map((locale) => ({ locale }));
}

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
    metadataBase: new URL(getSiteUrl()),
    title: {
      default: `${siteName} — ${t.meta.homeTitle}`,
      template: `%s | ${siteName}`,
    },
    description: t.meta.homeDescription,
    alternates: buildLocaleAlternates(locale),
    openGraph: {
      type: 'website',
      siteName,
      locale: locale === 'ru' ? 'ru_RU' : locale === 'en' ? 'en_US' : 'uz_UZ',
      title: `${siteName} — ${t.meta.homeTitle}`,
      description: t.meta.homeDescription,
      images: [
        {
          url: '/images/lavash.webp',
          width: 960,
          height: 960,
          alt: siteName,
        },
      ],
    },
  };
}

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  if (!isLocale(rawLocale)) {
    notFound();
  }
  const locale: Locale = rawLocale;
  const config = await fetchPublicConfigSafe();
  const jsonLd = buildRestaurantJsonLd(config, locale);

  return (
    <html
      lang={locale}
      data-theme="light"
      data-scroll-behavior="smooth"
      className={`${nunito.variable} ${oswald.variable}`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="flex min-h-dvh flex-col">
        <CartProvider>
          <Header locale={locale} siteName={resolveBrandName(config.site_name)} />
          <main id="main-content" className="flex-1 pb-20 md:pb-0">
            <PageTransition>{children}</PageTransition>
          </main>
          <Footer locale={locale} config={config} />
          <MobileCartBar locale={locale} />
        </CartProvider>

        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: jsonLd }}
        />
      </body>
    </html>
  );
}
