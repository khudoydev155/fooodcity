import React from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { ArrowRight, Clock3, MapPin } from 'lucide-react';
import { BurgerMark } from '@/components/BurgerMark';
import { MotionReveal } from '@/components/MotionReveal';
import { PopularDishesView } from '@/components/PopularDishesView';
import {
  buildMenuRedirectHref,
  fetchMenuCatalogSafe,
  fetchPromotionsSafe,
  fetchPublicConfigSafe,
  getMenuImage,
  resolveMediaUrl,
  sanitizeExternalHref,
} from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, isLocale, resolveBrandName, type Locale } from '@/lib/i18n';

export const revalidate = 45;

export default async function HomePage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const [config, catalog, promotions] = await Promise.all([
    fetchPublicConfigSafe(),
    fetchMenuCatalogSafe(),
    fetchPromotionsSafe(),
  ]);

  const categories = [...catalog.categories].sort(
    (a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0),
  );
  const popularDishes = [...catalog.items]
    .filter((item) => item && item.is_available !== false)
    .sort((a, b) => {
      const ordersDiff = (b.total_ordered ?? 0) - (a.total_ordered ?? 0);
      return ordersDiff || (a.sort_order ?? 0) - (b.sort_order ?? 0);
    })
    .slice(0, 6);
  const heroItem = popularDishes[0] ?? catalog.items.find((item) => item.is_available !== false);
  const heroImage = heroItem ? getMenuImage(heroItem) : null;
  const heroName = heroItem ? getLocalizedField(heroItem, 'name', locale) : '';
  const featuredPromos = promotions.slice(0, 4);
  const botHref = sanitizeExternalHref(config.contacts.telegram_bot_url);

  return (
    <div className="home-page">
      {!config.is_active && config.disabled_message ? (
        <p role="status" className="store-pause-notice">
          {config.disabled_message}
        </p>
      ) : null}

      <section className="home-hero" aria-labelledby="home-title">
        <div className="home-hero-copy">
          <h1 id="home-title">{t.home.heroTitle}</h1>
          <p>{t.home.heroSubtitle}</p>
          <Link href={`/${locale}/menu`} className="action-button">
            <span>{t.home.orderNow}</span>
            <ArrowRight aria-hidden="true" size={20} />
          </Link>
          {!heroItem ? (
            <p className="home-hero-feature">
              {catalog.available ? t.menu.catalogEmptyTitle : t.home.catalogUnavailable}
            </p>
          ) : null}
        </div>

        <div className="home-hero-art">
          <BurgerMark />
          {heroItem && heroImage ? (
            <Image
              src={heroImage.src}
              alt={heroImage.isPlaceholder ? '' : heroName}
              fill
              priority
              loading="eager"
              sizes="(max-width: 700px) 100vw, 58vw"
              className="home-hero-image"
            />
          ) : (
            <div className="home-hero-empty">
              <span>{resolveBrandName(config.site_name)}</span>
            </div>
          )}
          {heroItem ? (
            <div className="home-hero-caption">
              <h2>{heroName}</h2>
              <p>{formatPrice(heroItem.price, locale)}</p>
            </div>
          ) : null}
        </div>
      </section>

      {categories.length > 0 ? (
        <nav className="home-category-rail" aria-label={t.home.categoriesTitle}>
          <h2>{t.home.categoriesTitle}</h2>
          <div className="home-category-links">
            {categories.map((category) => (
              <Link
                key={category.id}
                data-category-id={category.id}
                href={`/${locale}/menu?category=${encodeURIComponent(category.id)}`}
              >
                {getLocalizedField(category, 'name', locale)}
              </Link>
            ))}
            <Link href={`/${locale}/menu`} className="category-all-link">
              {t.home.allDishes}
              <ArrowRight aria-hidden="true" size={16} />
            </Link>
          </div>
        </nav>
      ) : null}

      {featuredPromos.length > 0 ? (
        <>
          <section className="promo-ticker" aria-label={t.home.promosTitle}>
            <div className="promo-ticker-track">
              {[...featuredPromos, ...featuredPromos].map((promo, index) => (
                <span key={`${promo.id}-${index}`} className="promo-ticker-item">
                  {getLocalizedField(promo, 'title', locale)}
                  <span aria-hidden="true" className="promo-ticker-dot" />
                </span>
              ))}
            </div>
          </section>

          <MotionReveal>
            <section className="promo-section page-gutter" aria-labelledby="promos-heading">
              <div className="section-heading-row">
                <h2 id="promos-heading">{t.home.promosTitle}</h2>
                <p>{t.home.promosSubtitle}</p>
              </div>
              <div className="promo-list">
                {featuredPromos.map((promo, index) => {
                  const title = getLocalizedField(promo, 'title', locale);
                  const subtitle = getLocalizedField(promo, 'subtitle', locale);
                  const image = resolveMediaUrl(promo.image_url);
                  const href = buildMenuRedirectHref(locale, promo.link_url);
                  const isExternal = href.startsWith('http');
                  const content = (
                    <>
                      {image ? (
                        <Image
                          src={image}
                          alt=""
                          fill
                          sizes="(max-width: 700px) 100vw, 55vw"
                          className="promo-image"
                        />
                      ) : null}
                      <span className="promo-copy">
                        <span className="promo-title">{title}</span>
                        {subtitle ? <span className="promo-subtitle">{subtitle}</span> : null}
                      </span>
                    </>
                  );
                  const className = `promo-item promo-item-${index % 2}`;

                  return (
                    <MotionReveal
                      key={promo.id}
                      delayMs={Math.min(index * 70, 210)}
                    >
                      {isExternal ? (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                          className={className}
                        >
                          {content}
                        </a>
                      ) : (
                        <Link href={href} className={className}>
                          {content}
                        </Link>
                      )}
                    </MotionReveal>
                  );
                })}
              </div>
            </section>
          </MotionReveal>
        </>
      ) : null}

      <MotionReveal>
        <section className="bestsellers-section page-gutter" aria-labelledby="popular-heading">
          <div className="section-heading-row">
            <h2 id="popular-heading">{t.home.popularTitle}</h2>
            <Link href={`/${locale}/menu`} className="text-link">
              <span>{t.home.viewFullMenu}</span>
              <ArrowRight aria-hidden="true" size={18} />
            </Link>
          </div>
          {popularDishes.length > 0 ? (
            <PopularDishesView items={popularDishes} locale={locale} layout="rail" />
          ) : (
            <p role={catalog.available ? 'status' : 'alert'} className="catalog-state">
              {catalog.available ? t.menu.catalogEmptyTitle : t.home.catalogUnavailable}
            </p>
          )}
        </section>
      </MotionReveal>

      <MotionReveal>
        <section className="service-section page-gutter" aria-labelledby="branches-heading">
          <div className="delivery-facts">
            <h2>{t.home.deliveryFrom}</h2>
            {config.available && config.delivery.fee > 0 ? (
              <p className="delivery-price">{formatPrice(config.delivery.fee, locale)}</p>
            ) : null}
            {config.contacts.opening_hours ? (
              <p className="delivery-hours">
                <Clock3 aria-hidden="true" size={20} />
                <span>{config.contacts.opening_hours}</span>
              </p>
            ) : null}
          </div>

          <div className="branch-preview">
            <div className="section-heading-row">
              <div>
                <h2 id="branches-heading">{t.home.branchesTitle}</h2>
                <p>{t.home.branchesSubtitle}</p>
              </div>
            </div>
            {config.branches.length > 0 ? (
              <ul>
                {config.branches.slice(0, 3).map((branch) => {
                  const name = getLocalizedField(branch, 'name', locale);
                  const address = getLocalizedField(branch, 'address', locale);
                  return (
                    <li key={branch.id}>
                      <MapPin aria-hidden="true" size={20} />
                      <span className="branch-name">{name}</span>
                      {address ? <span className="branch-address">{address}</span> : null}
                      {branch.hours ? <span className="branch-hours">{branch.hours}</span> : null}
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </div>
        </section>
      </MotionReveal>

      {botHref ? (
        <section className="telegram-order-section" aria-labelledby="telegram-heading">
          <div>
            <h2 id="telegram-heading">{t.home.telegramTitle}</h2>
            <p>{t.home.telegramSubtitle}</p>
          </div>
          <a
            href={botHref}
            target="_blank"
            rel="noopener noreferrer"
            className="telegram-order-link"
          >
            <span>{t.footer.telegramBotCta}</span>
            <ArrowRight aria-hidden="true" size={20} />
          </a>
        </section>
      ) : null}
    </div>
  );
}
