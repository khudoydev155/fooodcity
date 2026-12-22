import React from 'react';
import type { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import { ArrowRight } from 'lucide-react';
import { BurgerMark } from '@/components/BurgerMark';
import { MotionReveal } from '@/components/MotionReveal';
import {
  buildMenuRedirectHref,
  fetchPromotionsSafe,
  resolveMediaUrl,
  sanitizeExternalHref,
} from '@/lib/api';
import { getLocalizedField, getMessages, isLocale, type Locale } from '@/lib/i18n';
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
    title: t.meta.promosTitle,
    description: t.meta.promosDescription,
    alternates: buildLocaleAlternates(locale, '/promos'),
  };
}

export default async function PromotionsPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const promotions = await fetchPromotionsSafe();

  return (
    <div className="page-gutter space-y-8 py-8 sm:py-12">
      <header className="route-hero">
        <div className="route-hero-copy">
          <h1>{t.pages.promosTitle}</h1>
          <p>{t.pages.promosSubtitle}</p>
        </div>
        <BurgerMark className="route-hero-mark" />
      </header>

      {promotions.length > 0 ? (
        <div className="promo-list">
          {promotions.map((promotion, index) => {
            const image = resolveMediaUrl(promotion.image_url);
            const href = buildMenuRedirectHref(locale, promotion.link_url);
            const externalHref = sanitizeExternalHref(href);
            const isTrueExternal = Boolean(externalHref && /^https?:\/\//i.test(externalHref));
            const content = (
              <>
                {image ? (
                  <Image
                    src={image}
                    alt=""
                    fill
                    priority={index === 0}
                    loading={index === 0 ? 'eager' : undefined}
                    sizes="(max-width: 700px) 100vw, 55vw"
                    className="promo-image"
                  />
                ) : null}
                <span className="promo-copy">
                  <span className="promo-title">
                    {getLocalizedField(promotion, 'title', locale)}
                  </span>
                  {getLocalizedField(promotion, 'subtitle', locale) ? (
                    <span className="promo-subtitle">
                      {getLocalizedField(promotion, 'subtitle', locale)}
                    </span>
                  ) : null}
                </span>
              </>
            );
            const className = `promo-item promo-item-${index % 2}`;
            const card = isTrueExternal && externalHref ? (
              <a href={externalHref} target="_blank" rel="noopener noreferrer" className={className}>
                {content}
              </a>
            ) : (
              <Link href={href} className={className}>
                {content}
              </Link>
            );

            return (
              <MotionReveal
                key={promotion.id}
                className={`promo-motion-item promo-motion-item-${index % 2}`}
                delayMs={Math.min(index * 70, 210)}
              >
                {card}
              </MotionReveal>
            );
          })}
        </div>
      ) : (
        <section className="brand-card rounded-[var(--radius-ui)] p-6" role="status">
          <p>{t.pages.promosEmpty}</p>
          <Link className="text-link" href={`/${locale}/menu`}>
            {t.pages.browseMenu}
            <ArrowRight aria-hidden="true" size={18} />
          </Link>
        </section>
      )}
    </div>
  );
}
