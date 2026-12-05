import React from 'react';
import Image from 'next/image';
import Link from 'next/link';
import {
  ArrowRight,
  ArrowUpRight,
  Clock,
  Flame,
  MapPin,
  ShoppingBag,
  Sparkles,
  Store,
  Truck,
  UtensilsCrossed,
} from 'lucide-react';
import { MotionReveal } from '@/components/MotionReveal';
import { PopularDishesView } from '@/components/PopularDishesView';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import {
  buildMenuRedirectHref,
  fetchMenuCatalog,
  fetchPromotions,
  fetchPublicConfig,
  resolveMediaUrl,
} from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, isLocale, type Locale } from '@/lib/i18n';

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
    fetchPublicConfig(),
    fetchMenuCatalog(),
    fetchPromotions(),
  ]);

  const sortedCategories = [...catalog.categories]
    .filter((c) => c && c.is_active !== false)
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));

  const categoryCounts = new Map<string, number>();
  for (const item of catalog.items) {
    if (!item || !item.category_id || item.is_available === false) continue;
    categoryCounts.set(item.category_id, (categoryCounts.get(item.category_id) ?? 0) + 1);
  }

  const popularDishes = [...catalog.items]
    .filter((item) => item && item.is_available !== false)
    .sort((a, b) => {
      const ordersDiff = (b.total_ordered ?? 0) - (a.total_ordered ?? 0);
      if (ordersDiff !== 0) return ordersDiff;
      return (a.sort_order ?? 0) - (b.sort_order ?? 0);
    })
    .slice(0, 6);

  const featuredPromos = promotions.slice(0, 4);
  const stepIcons = [UtensilsCrossed, MapPin, Truck];

  return (
    <div className="mx-auto max-w-6xl space-y-16 px-4 py-6 sm:px-6 sm:py-10">
      {/* Kill-switch / Temporary pause notice from /api/public/config */}
      {!config.is_active && config.disabled_message ? (
        <div
          role="status"
          className="fc-animate-fade-up rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 px-4 py-3 text-sm font-bold text-[var(--primary-text)]"
        >
          {config.disabled_message}
        </div>
      ) : null}

      {/* Hero Section */}
      <section className="hero-surface relative overflow-hidden rounded-[2rem] border border-[var(--border)] p-6 shadow-xs sm:p-10 lg:p-12">
        {/* Ambient culinary radial accents */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-16 -top-16 h-64 w-64 rounded-full bg-[var(--primary)]/12 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-20 left-1/3 h-56 w-56 rounded-full bg-[var(--accent)]/12 blur-3xl"
        />

        <div className="relative grid items-center gap-8 lg:grid-cols-12 lg:gap-10">
          <div className="space-y-6 lg:col-span-7">
            <div className="fc-animate-fade-up" style={{ animationDelay: '0ms' }}>
              <Badge
                variant="soft"
                className="px-3.5 py-1.5 text-xs font-black uppercase tracking-wider"
              >
                <Flame className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t.home.heroBadge}</span>
              </Badge>
            </div>

            <h1
              className="fc-animate-fade-up text-3xl font-black leading-[1.08] tracking-tight text-[var(--text)] sm:text-4xl lg:text-[2.85rem]"
              style={{ animationDelay: '60ms' }}
            >
              {t.home.heroTitle}
            </h1>

            <p
              className="fc-animate-fade-up max-w-xl text-base leading-relaxed text-[var(--text2)] sm:text-lg"
              style={{ animationDelay: '120ms' }}
            >
              {t.home.heroSubtitle}
            </p>

            <div
              className="fc-animate-fade-up flex flex-wrap items-center gap-3 pt-1"
              style={{ animationDelay: '180ms' }}
            >
              <Link
                href={`/${locale}/menu`}
                className="brand-gradient brand-shadow group inline-flex items-center gap-2 rounded-2xl px-6 py-3.5 text-sm font-black text-white transition-all duration-150 hover:-translate-y-0.5 hover:brightness-105 active:translate-y-0 active:scale-[0.97]"
              >
                <span>{t.home.orderNow}</span>
                <ArrowRight
                  className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
                  aria-hidden="true"
                />
              </Link>

              <Link
                href={`/${locale}/cart`}
                className="inline-flex items-center gap-2 rounded-2xl border border-[var(--border)] bg-[var(--card-bg)] px-5 py-3.5 text-sm font-extrabold text-[var(--text)] shadow-xs transition-all duration-150 hover:-translate-y-0.5 hover:border-[var(--primary)]/45 hover:text-[var(--primary-text)] active:translate-y-0 active:scale-[0.97]"
              >
                <ShoppingBag className="h-4 w-4 text-[var(--primary)]" aria-hidden="true" />
                <span>{t.home.browseMenu}</span>
              </Link>
            </div>

            {/* Verified Operational Pills from /api/public/config */}
            <div
              className="fc-animate-fade-up flex flex-wrap items-center gap-2.5 pt-1 text-xs font-extrabold"
              style={{ animationDelay: '240ms' }}
            >
              {config.available && config.delivery.fee > 0 ? (
                <Badge
                  variant="outline"
                  className="rounded-xl px-3 py-1.5 text-[var(--text)] shadow-2xs"
                >
                  <Truck className="h-3.5 w-3.5 text-[var(--primary)]" aria-hidden="true" />
                  <span>
                    {t.home.deliveryFrom}: {formatPrice(config.delivery.fee, locale)}
                  </span>
                </Badge>
              ) : null}

              {config.branches.length > 0 ? (
                <Badge
                  variant="outline"
                  className="rounded-xl px-3 py-1.5 text-[var(--text)] shadow-2xs"
                >
                  <Store className="h-3.5 w-3.5 text-[var(--accent-text)]" aria-hidden="true" />
                  <span>{t.home.pickupReady}</span>
                </Badge>
              ) : null}

              {config.contacts.opening_hours ? (
                <Badge
                  variant="outline"
                  className="rounded-xl px-3 py-1.5 text-[var(--text)] shadow-2xs"
                >
                  <Clock className="h-3.5 w-3.5 text-[var(--success-text)]" aria-hidden="true" />
                  <span>{config.contacts.opening_hours}</span>
                </Badge>
              ) : null}
            </div>
          </div>

          {/* Visual Showcase Bento using verified Dish WebP Assets */}
          <div className="fc-stagger grid grid-cols-2 gap-3.5 sm:gap-4 lg:col-span-5">
            <Link
              href={`/${locale}/menu`}
              className="brand-card group relative col-span-2 aspect-[16/10] overflow-hidden rounded-3xl ring-1 ring-inset ring-black/5 dark:ring-white/10"
            >
              <Image
                src="/images/lavash.webp"
                alt="Food City Lavash"
                fill
                priority
                loading="eager"
                sizes="(max-width: 1024px) 100vw, 440px"
                className="object-cover transition-transform duration-500 ease-[var(--ease-out-expo)] group-hover:scale-105"
              />
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-black/75 via-black/25 to-transparent" />
              <div className="absolute inset-x-3.5 bottom-3 flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-black/65 px-3 py-1 text-xs font-black text-white backdrop-blur-md">
                  <Flame className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                  <span>{config.site_name}</span>
                </span>
                <span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/20 text-white backdrop-blur-md transition-transform duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5">
                  <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
              </div>
            </Link>

            <Link
              href={`/${locale}/menu`}
              className="brand-card group relative aspect-square overflow-hidden rounded-3xl ring-1 ring-inset ring-black/5 dark:ring-white/10"
            >
              <Image
                src="/images/iskandar_kabob.webp"
                alt="Iskandar Kabob"
                fill
                sizes="(max-width: 1024px) 50vw, 220px"
                className="object-cover transition-transform duration-500 ease-[var(--ease-out-expo)] group-hover:scale-105"
              />
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-black/75 via-black/20 to-transparent" />
              <span className="absolute bottom-2.5 left-3 right-3 truncate text-xs font-black text-white drop-shadow-xs">
                Iskandar Kabob
              </span>
            </Link>

            <Link
              href={`/${locale}/menu`}
              className="brand-card group relative aspect-square overflow-hidden rounded-3xl ring-1 ring-inset ring-black/5 dark:ring-white/10"
            >
              <Image
                src="/images/kushbashi_pide.webp"
                alt="Kushbashi Pide"
                fill
                sizes="(max-width: 1024px) 50vw, 220px"
                className="object-cover transition-transform duration-500 ease-[var(--ease-out-expo)] group-hover:scale-105"
              />
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-black/75 via-black/20 to-transparent" />
              <span className="absolute bottom-2.5 left-3 right-3 truncate text-xs font-black text-white drop-shadow-xs">
                Kushbashi Pide
              </span>
            </Link>
          </div>
        </div>
      </section>

      {/* Promotions & Banners (/api/promotions) */}
      {featuredPromos.length > 0 ? (
        <MotionReveal>
          <section className="space-y-5" aria-labelledby="promos-heading">
            <div>
              <h2 id="promos-heading" className="text-2xl font-black tracking-tight text-[var(--text)]">
                {t.home.promosTitle}
              </h2>
              <p className="mt-1 text-sm text-[var(--text2)]">{t.home.promosSubtitle}</p>
            </div>

            <div className="fc-stagger grid grid-cols-1 gap-4 md:grid-cols-2">
              {featuredPromos.map((promo) => {
                const title = getLocalizedField(promo, 'title', locale);
                const subtitle = getLocalizedField(promo, 'subtitle', locale);
                const imgUrl = resolveMediaUrl(promo.image_url);
                const href = buildMenuRedirectHref(locale, promo.link_url);
                const isExternal = href.startsWith('http');

                const cardContent = (
                  <div className="brand-card-interactive group relative flex min-h-48 overflow-hidden rounded-3xl hover:-translate-y-0.5">
                    {imgUrl ? (
                      <Image
                        src={imgUrl}
                        alt={title}
                        fill
                        sizes="(max-width: 768px) 100vw, 560px"
                        className="object-cover transition-transform duration-500 ease-[var(--ease-out-expo)] group-hover:scale-105"
                      />
                    ) : null}
                    <div className="relative z-10 flex w-full flex-col justify-between bg-gradient-to-t from-black/88 via-black/38 to-black/10 p-5 text-white ring-1 ring-inset ring-white/10">
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex w-fit items-center gap-1 rounded-full bg-[var(--accent)] px-3 py-1 text-[11px] font-black uppercase text-[#14191F] shadow-xs">
                          <Sparkles className="h-3 w-3" aria-hidden="true" />
                          <span>{promo.kind === 'story' ? 'NEW' : 'PROMO'}</span>
                        </span>
                        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-white/18 backdrop-blur-md transition-transform duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5">
                          <ArrowUpRight className="h-4 w-4 text-white" aria-hidden="true" />
                        </span>
                      </div>
                      <div className="pt-8">
                        <h3 className="text-lg font-black leading-snug">{title}</h3>
                        {subtitle ? (
                          <p className="mt-1 line-clamp-2 text-xs text-white/90">{subtitle}</p>
                        ) : null}
                      </div>
                    </div>
                  </div>
                );

                return isExternal ? (
                  <a
                    key={promo.id}
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="block rounded-3xl"
                  >
                    {cardContent}
                  </a>
                ) : (
                  <Link key={promo.id} href={href} className="block rounded-3xl">
                    {cardContent}
                  </Link>
                );
              })}
            </div>
          </section>
        </MotionReveal>
      ) : null}

      {/* Category Shortcuts */}
      {sortedCategories.length > 0 ? (
        <MotionReveal>
          <section className="space-y-5" aria-labelledby="categories-heading">
            <div className="flex items-end justify-between gap-4">
              <h2 id="categories-heading" className="text-2xl font-black tracking-tight text-[var(--text)]">
                {t.home.categoriesTitle}
              </h2>
              <Link
                href={`/${locale}/menu`}
                className="group inline-flex items-center gap-1 text-sm font-extrabold text-[var(--primary-text)] hover:underline"
              >
                <span>{t.home.allDishes}</span>
                <ArrowRight
                  className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
                  aria-hidden="true"
                />
              </Link>
            </div>

            <div className="fc-stagger flex flex-wrap gap-2.5">
              {sortedCategories.map((cat) => {
                const catName = getLocalizedField(cat, 'name', locale);
                const count = categoryCounts.get(cat.id) ?? 0;
                return (
                  <Link
                    key={cat.id}
                    href={`/${locale}/menu?category=${encodeURIComponent(cat.id)}`}
                    className="brand-card-interactive group inline-flex items-center gap-2.5 rounded-2xl px-3.5 py-2.5 text-sm font-extrabold text-[var(--text)] hover:-translate-y-0.5 hover:text-[var(--primary-text)] active:translate-y-0 active:scale-[0.98]"
                  >
                    {cat.emoji ? (
                      <span
                        className="flex h-8 w-8 items-center justify-center rounded-xl bg-[var(--bg-soft)] text-base transition-transform duration-200 ease-[var(--ease-spring)] group-hover:scale-110 group-hover:-rotate-6"
                        aria-hidden="true"
                      >
                        {cat.emoji}
                      </span>
                    ) : null}
                    <span>{catName}</span>
                    {count > 0 ? (
                      <span className="rounded-lg bg-[var(--chip-bg)] px-2 py-0.5 text-[11px] font-black tabular-nums text-[var(--text2)] transition-colors group-hover:bg-[var(--primary)]/12 group-hover:text-[var(--primary-text)]">
                        {count}
                      </span>
                    ) : null}
                  </Link>
                );
              })}
            </div>
          </section>
        </MotionReveal>
      ) : null}

      {/* Popular Dishes */}
      <MotionReveal>
        <section className="space-y-6" aria-labelledby="popular-heading">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 id="popular-heading" className="text-2xl font-black tracking-tight text-[var(--text)]">
                {t.home.popularTitle}
              </h2>
              <p className="mt-1 text-sm text-[var(--text2)]">{t.home.popularSubtitle}</p>
            </div>

            <Link
              href={`/${locale}/menu`}
              className="group inline-flex items-center gap-1.5 rounded-2xl border border-[var(--border)] bg-[var(--card-bg)] px-4 py-2.5 text-sm font-extrabold text-[var(--text)] shadow-2xs transition-all duration-150 hover:-translate-y-0.5 hover:border-[var(--primary)]/50 hover:text-[var(--primary-text)] active:translate-y-0"
            >
              <span>{t.home.viewFullMenu}</span>
              <ArrowRight
                className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
                aria-hidden="true"
              />
            </Link>
          </div>

          {popularDishes.length > 0 ? (
            <PopularDishesView items={popularDishes} locale={locale} />
          ) : (
            <Card className="p-8 text-center text-sm font-bold text-[var(--text2)]">
              {t.home.catalogUnavailable}
            </Card>
          )}
        </section>
      </MotionReveal>

      {/* Customer How-to-Order Steps */}
      <MotionReveal>
        <section
          className="relative overflow-hidden rounded-[2rem] border border-[var(--border)] bg-[var(--bg-soft)] p-6 sm:p-10"
          aria-labelledby="howto-heading"
        >
          <div className="max-w-xl">
            <h2 id="howto-heading" className="text-2xl font-black tracking-tight text-[var(--text)]">
              {t.home.howToTitle}
            </h2>
            <p className="mt-1 text-sm text-[var(--text2)]">{t.home.howToSubtitle}</p>
          </div>

          <div className="relative mt-7 grid gap-4 md:grid-cols-3">
            {/* Desktop step connector rail */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute left-16 right-16 top-10 hidden h-px border-t-2 border-dashed border-[var(--primary)]/20 md:block"
            />

            {t.home.steps.map((step, idx) => {
              const StepIcon = stepIcons[idx] || UtensilsCrossed;
              return (
                <Card
                  key={step.number}
                  interactive
                  className="group relative p-5 hover:-translate-y-0.5 sm:p-6"
                >
                  <div className="flex items-center justify-between gap-3">
                    <span className="brand-gradient brand-shadow inline-flex h-10 w-10 items-center justify-center rounded-2xl text-xs font-black text-white transition-transform duration-200 ease-[var(--ease-spring)] group-hover:scale-105">
                      {step.number}
                    </span>
                    <span
                      className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--bg-soft)] text-[var(--text2)] transition-colors group-hover:bg-[var(--primary)]/10 group-hover:text-[var(--primary-text)]"
                      aria-hidden="true"
                    >
                      <StepIcon className="h-4 w-4" />
                    </span>
                  </div>
                  <h3 className="mt-4 text-base font-black text-[var(--text)]">{step.title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-[var(--text2)]">
                    {step.description}
                  </p>
                </Card>
              );
            })}
          </div>
        </section>
      </MotionReveal>

      {/* Branches & Delivery Info (/api/public/config) */}
      {config.branches.length > 0 ? (
        <MotionReveal>
          <section className="space-y-5" aria-labelledby="branches-heading">
            <div>
              <h2 id="branches-heading" className="text-2xl font-black tracking-tight text-[var(--text)]">
                {t.home.branchesTitle}
              </h2>
              <p className="mt-1 text-sm text-[var(--text2)]">{t.home.branchesSubtitle}</p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              {config.branches.map((branch) => {
                const name = getLocalizedField(branch, 'name', locale);
                const address = getLocalizedField(branch, 'address', locale);
                return (
                  <Card
                    key={branch.id}
                    interactive
                    className="group space-y-3 p-5 hover:-translate-y-0.5 sm:p-6"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <h3 className="inline-flex items-center gap-2.5 text-base font-black text-[var(--text)]">
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--primary)]/12 text-[var(--primary-text)] transition-transform duration-200 group-hover:scale-105">
                          <MapPin className="h-4 w-4" aria-hidden="true" />
                        </span>
                        <span>{name}</span>
                      </h3>
                      {branch.hours ? (
                        <Badge
                          variant="outline"
                          className="shrink-0 rounded-xl px-2.5 py-1 text-xs font-bold tabular-nums"
                        >
                          {branch.hours}
                        </Badge>
                      ) : null}
                    </div>

                    {address ? (
                      <p className="text-sm text-[var(--text2)] sm:pl-11">{address}</p>
                    ) : null}

                    <div className="flex flex-wrap gap-2 pt-0.5 sm:pl-11">
                      {branch.delivery_available ? (
                        <Badge variant="success" className="rounded-xl px-2.5 py-1">
                          <Truck className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{t.home.deliveryLabel}</span>
                        </Badge>
                      ) : null}
                      {branch.pickup_available ? (
                        <Badge variant="accent" className="rounded-xl px-2.5 py-1">
                          <Store className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{t.home.pickupLabel}</span>
                        </Badge>
                      ) : null}
                    </div>
                  </Card>
                );
              })}
            </div>
          </section>
        </MotionReveal>
      ) : null}
    </div>
  );
}
