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

const nextConfig: NextConfig = {
  turbopack: {
    root: path.resolve(import.meta.dirname),
  },
  images: {
    formats: ['image/avif', 'image/webp'],
    remotePatterns: [
      {
        protocol: 'https',
        hostname: '**',
      },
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
    return [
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
