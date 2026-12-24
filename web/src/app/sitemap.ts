import type { MetadataRoute } from 'next';
import { getSiteUrl } from '@/lib/api';
import { SUPPORTED_LOCALES } from '@/lib/i18n';

export default function sitemap(): MetadataRoute.Sitemap {
  const siteUrl = getSiteUrl();
  const routes = ['', '/menu', '/promos', '/branches', '/about', '/contacts'];
  const entries: MetadataRoute.Sitemap = [];

  for (const route of routes) {
    for (const locale of SUPPORTED_LOCALES) {
      const languages = Object.fromEntries(
        SUPPORTED_LOCALES.map((alt) => [alt, `${siteUrl}/${alt}${route}`]),
      );
      entries.push({
        url: `${siteUrl}/${locale}${route}`,
        changeFrequency: route === '/menu' ? 'hourly' : 'daily',
        priority: route === '' ? 1.0 : 0.9,
        alternates: {
          languages,
        },
      });
    }
  }

  return entries;
}
