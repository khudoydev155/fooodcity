import React from 'react';
import type { Metadata } from 'next';
import { ArrowUpRight, Clock3, MapPin } from 'lucide-react';
import { BrandImageSlot, BurgerMark } from '@/components/BurgerMark';
import { fetchPublicConfigSafe, type BranchInfo } from '@/lib/api';
import { formatPrice, getLocalizedField, getMessages, isLocale, type Locale } from '@/lib/i18n';
import { buildLocaleAlternates } from '@/lib/seo';

export const revalidate = 45;

type Coordinates = { latitude: number; longitude: number };

function getCoordinates(branch: BranchInfo): Coordinates | null {
  const toNumber = (value: number | string | undefined) => {
    if (value === undefined || value === '') return null;
    const number = typeof value === 'number' ? value : Number(value);
    return Number.isFinite(number) ? number : null;
  };
  const latitude = toNumber(branch.latitude ?? branch.lat);
  const longitude = toNumber(branch.longitude ?? branch.lon ?? branch.lng);

  if (
    latitude === null ||
    longitude === null ||
    latitude < -90 ||
    latitude > 90 ||
    longitude < -180 ||
    longitude > 180
  ) {
    return null;
  }
  return { latitude, longitude };
}

function isBranchOpen(hours: string | undefined): boolean | null {
  if (!hours) return null;
  const match = /(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})/.exec(hours);
  if (!match) return null;

  const [, startHour, startMinute, endHour, endMinute] = match;
  const start = Number(startHour) * 60 + Number(startMinute);
  const end = Number(endHour) * 60 + Number(endMinute);
  if (
    Number(startHour) >= 24 ||
    Number(endHour) >= 24 ||
    Number(startMinute) >= 60 ||
    Number(endMinute) >= 60
  ) {
    return null;
  }

  const nowParts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Tashkent',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date());
  const now = Number(nowParts.find((part) => part.type === 'hour')?.value ?? 0) * 60
    + Number(nowParts.find((part) => part.type === 'minute')?.value ?? 0);

  return start <= end ? now >= start && now < end : now >= start || now < end;
}

function mapHref(branch: BranchInfo, locale: Locale): string | null {
  const name = getLocalizedField(branch, 'name', locale);
  const address = getLocalizedField(branch, 'address', locale);
  const coordinates = getCoordinates(branch);

  if (!coordinates && (!address || /dev mock|namuna|sample|example|update exact|aniqlashtir|уточн/i.test(address))) {
    return null;
  }

  const query = coordinates
    ? `${coordinates.latitude},${coordinates.longitude}`
    : `${name}, ${address}`;
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);

  return {
    title: t.meta.branchesTitle,
    description: t.meta.branchesDescription,
    alternates: buildLocaleAlternates(locale, '/branches'),
  };
}

export default async function BranchesPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const config = await fetchPublicConfigSafe();
  const branches = config.available ? config.branches : [];
  const mappedBranches = branches
    .map((branch) => ({ branch, coordinates: getCoordinates(branch) }))
    .filter((entry) => entry.coordinates !== null);
  const firstCoordinates = mappedBranches[0]?.coordinates;
  const mapUrl = firstCoordinates
    ? `https://www.openstreetmap.org/export/embed.html?bbox=${firstCoordinates.longitude - 0.02}%2C${firstCoordinates.latitude - 0.02}%2C${firstCoordinates.longitude + 0.02}%2C${firstCoordinates.latitude + 0.02}&layer=mapnik&marker=${firstCoordinates.latitude}%2C${firstCoordinates.longitude}`
    : null;

  return (
    <div className="page-gutter space-y-8 py-8 sm:py-12">
      <header className="route-hero">
        <div className="route-hero-copy">
          <h1>{t.pages.branchesTitle}</h1>
          <p>{t.pages.branchesSubtitle}</p>
        </div>
        <BurgerMark className="route-hero-mark" />
      </header>

      {!config.available ? (
        <p className="brand-card rounded-[var(--radius-ui)] p-6" role="alert">
          {t.home.catalogUnavailable}
        </p>
      ) : branches.length === 0 ? (
        <p className="brand-card rounded-[var(--radius-ui)] p-6" role="status">
          {t.pages.branchesEmpty}
        </p>
      ) : (
        <>
          <div className="branch-page-layout">
            <section aria-labelledby="branch-list-title" className="space-y-5">
              <h2 id="branch-list-title" className="m-0 text-3xl font-bold">
                {t.pages.branchesTitle}
              </h2>
              <ul className="branch-page-list fc-stagger">
                {branches.map((branch) => {
                  const name = getLocalizedField(branch, 'name', locale);
                  const address = getLocalizedField(branch, 'address', locale);
                  const open = isBranchOpen(branch.hours);
                  const href = mapHref(branch, locale);

                  return (
                    <li key={branch.id} className="brand-card branch-page-item">
                      <div className="branch-page-item-copy">
                        <div className="flex items-start gap-3">
                          <MapPin aria-hidden="true" className="mt-1 shrink-0 text-[var(--primary-text)]" />
                          <div className="min-w-0 flex-1">
                            <h3 className="m-0 text-xl font-extrabold">{name}</h3>
                            {address ? <p className="mt-2 text-base leading-relaxed">{address}</p> : null}
                            <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm font-bold">
                              {branch.hours ? (
                                <span className="inline-flex items-center gap-2">
                                  <Clock3 aria-hidden="true" size={17} />
                                  {branch.hours}
                                </span>
                              ) : null}
                              {open !== null ? (
                                <span className={open ? 'text-[var(--success-text)]' : 'text-[var(--primary-text)]'}>
                                  {open ? t.pages.openNow : t.pages.closedNow}
                                </span>
                              ) : null}
                              {branch.pickup_available ? <span>{t.pages.pickup}</span> : null}
                              {branch.delivery_available ? <span>{t.pages.delivery}</span> : null}
                            </div>
                            {href ? (
                              <a
                                className="mt-4 inline-flex min-h-11 items-center gap-2 font-extrabold text-[var(--primary-text)] underline-offset-4 hover:underline"
                                href={href}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                {t.pages.openMap}
                                <ArrowUpRight aria-hidden="true" size={17} />
                              </a>
                            ) : null}
                          </div>
                        </div>
                      </div>
                      <BrandImageSlot kind="branch" className="branch-page-photo" />
                    </li>
                  );
                })}
              </ul>
            </section>

            <section aria-labelledby="branch-map-title" className="fc-stagger space-y-5">
              <h2 id="branch-map-title" className="m-0 text-3xl font-bold">
                {t.pages.mapTitle}
              </h2>
              {mapUrl ? (
                <iframe
                  className="branch-map-frame"
                  title={t.pages.mapTitle}
                  src={mapUrl}
                  loading="lazy"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <p className="brand-card rounded-[var(--radius-ui)] p-6" role="status">
                  {t.pages.mapUnavailable}
                </p>
              )}
              <section className="delivery-facts fc-stagger" aria-labelledby="delivery-title">
                <h2 id="delivery-title">{t.home.deliveryFrom}</h2>
                {config.delivery.fee > 0 ? (
                  <p className="delivery-price">{formatPrice(config.delivery.fee, locale)}</p>
                ) : null}
                {config.contacts.opening_hours ? (
                  <p className="delivery-hours">
                    <Clock3 aria-hidden="true" size={20} />
                    <span>{config.contacts.opening_hours}</span>
                  </p>
                ) : null}
              </section>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
