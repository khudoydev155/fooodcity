import React from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowRight } from 'lucide-react';
import { BrandImageSlot } from '@/components/BurgerMark';
import { MotionReveal } from '@/components/MotionReveal';
import { fetchPublicConfigSafe } from '@/lib/api';
import { formatPrice, getMessages, isLocale, type Locale } from '@/lib/i18n';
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
    title: t.meta.aboutTitle,
    description: t.meta.aboutDescription,
    alternates: buildLocaleAlternates(locale, '/about'),
  };
}

export default async function AboutPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const config = await fetchPublicConfigSafe();

  return (
    <div className="about-page page-gutter">
      <header className="about-page-intro">
        <div className="about-page-copy">
          <h1>{t.pages.aboutTitle}</h1>
          <p>{t.pages.aboutIntro}</p>
          <Link className="action-button" href={`/${locale}/menu`}>
            {t.pages.browseMenu}
            <ArrowRight aria-hidden="true" size={20} />
          </Link>
        </div>
        <BrandImageSlot
          kind="team"
          src="/images/gusto-logo.webp"
          alt="GUSTO BY EGO — Street Food"
          className="about-page-team-slot"
        />
      </header>

      <section className="about-page-details" aria-label={t.pages.aboutTitle}>
        <MotionReveal delayMs={40}>
          <article className="about-page-story">
            <h2>{t.pages.aboutMenuTitle}</h2>
            <p>{t.pages.aboutMenuBody}</p>
          </article>
        </MotionReveal>
        <MotionReveal delayMs={100}>
          <article className="about-page-story about-page-ordering">
            <h2>{t.pages.aboutOrderingTitle}</h2>
            <p>{t.pages.aboutOrderingBody}</p>
          </article>
        </MotionReveal>
      </section>

      {config.available ? (
        <MotionReveal>
          <section className="about-page-service" aria-labelledby="about-service-title">
            <div>
              <h2 id="about-service-title">{t.home.deliveryFrom}</h2>
              {config.contacts.opening_hours ? (
                <p>{config.contacts.opening_hours}</p>
              ) : null}
            </div>
            {config.delivery.fee > 0 ? (
              <p className="about-page-fee">{formatPrice(config.delivery.fee, locale)}</p>
            ) : null}
          </section>
        </MotionReveal>
      ) : (
        <p className="catalog-state" role="status">{t.home.catalogUnavailable}</p>
      )}
    </div>
  );
}
