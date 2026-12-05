import type { MetadataRoute } from 'next';
import { getSiteUrl } from '@/lib/api';

export default function robots(): MetadataRoute.Robots {
  const siteUrl = getSiteUrl();
  return {
    rules: [
      {
        userAgent: '*',
        allow: ['/uz', '/ru', '/en', '/uz/menu', '/ru/menu', '/en/menu'],
        disallow: [
          '/uz/cart',
          '/ru/cart',
          '/en/cart',
          '/uz/checkout',
          '/ru/checkout',
          '/en/checkout',
          '/uz/orders',
          '/ru/orders',
          '/en/orders',
          '/api/',
        ],
      },
    ],
    sitemap: `${siteUrl}/sitemap.xml`,
  };
}
