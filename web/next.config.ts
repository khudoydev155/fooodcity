import path from 'node:path';
import type { NextConfig } from 'next';

const configuredBackendUrl = (process.env.BACKEND_INTERNAL_URL || '').trim();
if (!configuredBackendUrl && process.env.NODE_ENV === 'production') {
  throw new Error('BACKEND_INTERNAL_URL is required for production builds and runtime.');
}

const backendInternalUrl = (configuredBackendUrl || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const parsedBackendUrl = new URL(backendInternalUrl);
if (parsedBackendUrl.protocol !== 'http:' && parsedBackendUrl.protocol !== 'https:') {
  throw new Error('BACKEND_INTERNAL_URL must use HTTP or HTTPS.');
}

const extraImageHosts = (process.env.NEXT_PUBLIC_EXTRA_IMAGE_HOSTS || '')
  .split(',')
  .map((h) => h.trim())
  .filter(Boolean);

const allowedHttpsImageHosts = [
  '**.supabase.co',
  'images.unsplash.com',
  'avatars.mds.yandex.net',
  'i.ytimg.com',
  'imageproxy.wolt.com',
  'st28.styapokupayu.ru',
  'static.wixstatic.com',
  'www.chefmarket.ru',
  ...extraImageHosts,
];

const nextConfig: NextConfig = {
  turbopack: {
    root: path.resolve(import.meta.dirname),
  },
  images: {
    formats: ['image/avif', 'image/webp'],
    remotePatterns: [
      ...allowedHttpsImageHosts.map((hostname) => ({
        protocol: 'https' as const,
        hostname,
      })),
      ...(parsedBackendUrl.protocol === 'https:'
        ? [{ protocol: 'https' as const, hostname: parsedBackendUrl.hostname }]
        : []),
      {
        protocol: 'http',
        hostname: '127.0.0.1',
      },
      {
        protocol: 'http',
        hostname: 'localhost',
      },
    ],
  },
  async headers() {
    const baseSecurityHeaders = [
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'X-Frame-Options', value: 'DENY' },
      { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
      { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(self)' },
      ...(process.env.NODE_ENV === 'production'
        ? [{ key: 'Strict-Transport-Security', value: 'max-age=31536000; includeSubDomains' }]
        : []),
    ];
    return [
      {
        source: '/:path*',
        headers: baseSecurityHeaders,
      },
      {
        source: '/:locale(uz|ru|en)/orders/:path*',
        headers: [
          { key: 'Referrer-Policy', value: 'no-referrer' },
          { key: 'X-Robots-Tag', value: 'noindex, nofollow' },
          { key: 'Cache-Control', value: 'no-store' },
        ],
      },
      {
        source: '/:locale(uz|ru|en)/checkout',
        headers: [
          { key: 'X-Robots-Tag', value: 'noindex, nofollow' },
        ],
      },
    ];
  },
  async rewrites() {
    return {
      fallback: [
        {
          source: '/api/:path*',
          destination: `${backendInternalUrl}/api/:path*`,
        },
        {
          source: '/images/:path*',
          destination: `${backendInternalUrl}/images/:path*`,
        },
      ],
    };
  },
};

export default nextConfig;
