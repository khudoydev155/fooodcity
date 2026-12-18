import type { Metadata } from 'next';
import { getSiteUrl, sanitizeExternalHref, type PublicConfig } from './api';
import { getLocalizedField, resolveBrandName, SUPPORTED_LOCALES, type Locale } from './i18n';

export function buildLocaleAlternates(locale: Locale, pathSuffix = ''): Metadata['alternates'] {
  const siteUrl = getSiteUrl();
  const suffix = pathSuffix.startsWith('/') || pathSuffix === '' ? pathSuffix : `/${pathSuffix}`;

  const languages: Record<string, string> = {};
  for (const loc of SUPPORTED_LOCALES) {
    languages[loc] = `${siteUrl}/${loc}${suffix}`;
  }
  languages['x-default'] = `${siteUrl}/uz${suffix}`;

  return {
    canonical: `${siteUrl}/${locale}${suffix}`,
    languages,
  };
}

export function buildRestaurantJsonLd(config: PublicConfig, locale: Locale): string {
  const siteUrl = getSiteUrl();
  const sameAs = [
    sanitizeExternalHref(config.contacts.instagram_url),
    sanitizeExternalHref(config.contacts.telegram_bot_url),
  ].filter((v): v is string => Boolean(v));

  const primaryBranch = config.branches[0];
  const branchAddress = primaryBranch
    ? getLocalizedField(primaryBranch, 'address', locale)
    : '';

  const payload: Record<string, unknown> = {
    '@context': 'https://schema.org',
    '@type': 'Restaurant',
    name: resolveBrandName(config.site_name),
    url: `${siteUrl}/${locale}`,
    servesCuisine: ['Fast Food', 'Uzbek', 'Turkish'],
    priceRange: '$$',
    image: `${siteUrl}/images/lavash.webp`,
    hasMenu: `${siteUrl}/${locale}/menu`,
  };

  if (config.contacts.phones.length > 0) {
    payload.telephone = config.contacts.phones[0];
  }
  if (config.contacts.opening_hours) {
    payload.openingHours = config.contacts.opening_hours;
  }
  if (branchAddress) {
    payload.address = {
      '@type': 'PostalAddress',
      streetAddress: branchAddress,
      addressCountry: 'UZ',
    };
  }
  if (sameAs.length > 0) {
    payload.sameAs = sameAs;
  }

  return JSON.stringify(payload).replace(/</g, '\\u003c');
}
