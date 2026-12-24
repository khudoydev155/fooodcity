import { cookies } from 'next/headers';
import { NextResponse } from 'next/server';
import { getServerApiBase, getSiteUrl } from './api';

export const SESSION_COOKIE_NAME = 'fc_web_session';
const DEFAULT_SESSION_TTL_SECONDS = 604800; // 7 days

export function noStoreHeaders(): Record<string, string> {
  return {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
    'X-Robots-Tag': 'noindex, nofollow',
  };
}

export async function getSessionCookieToken(): Promise<string | null> {
  const store = await cookies();
  const val = store.get(SESSION_COOKIE_NAME)?.value?.trim();
  return val || null;
}

function isSecureContext(req: Request): boolean {
  const proto = req.headers.get('x-forwarded-proto') || '';
  if (proto.toLowerCase().includes('https')) return true;
  if (req.url.startsWith('https://')) return true;
  return getSiteUrl().startsWith('https://');
}

export function attachSessionCookie(res: NextResponse, req: Request, token: string): void {
  res.cookies.set(SESSION_COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: 'lax',
    secure: isSecureContext(req),
    path: '/',
    maxAge: DEFAULT_SESSION_TTL_SECONDS,
  });
}

export function clearSessionCookie(res: NextResponse, req: Request): void {
  res.cookies.set(SESSION_COOKIE_NAME, '', {
    httpOnly: true,
    sameSite: 'lax',
    secure: isSecureContext(req),
    path: '/',
    maxAge: 0,
  });
}

export function assertSameOrigin(req: Request): NextResponse | null {
  const allowedHosts = new Set<string>();
  const rawHost = (req.headers.get('host') || '').split(',')[0]?.trim().toLowerCase();
  if (rawHost) allowedHosts.add(rawHost);

  const trustForwardedHost = process.env.TRUST_FORWARDED_HOST === 'true';
  if (trustForwardedHost) {
    const fwdHost = (req.headers.get('x-forwarded-host') || '').split(',')[0]?.trim().toLowerCase();
    if (fwdHost) allowedHosts.add(fwdHost);
  }

  try {
    allowedHosts.add(new URL(getSiteUrl()).host.toLowerCase());
  } catch {
    // Ignore malformed NEXT_PUBLIC_SITE_URL
  }

  const origin = (req.headers.get('origin') || '').trim();
  const referer = (req.headers.get('referer') || '').trim();
  const checkHeader = origin || referer;

  if (checkHeader) {
    try {
      const parsed = new URL(checkHeader);
      if (allowedHosts.size > 0 && !allowedHosts.has(parsed.host.toLowerCase())) {
        return NextResponse.json({ error: 'Forbidden origin' }, { status: 403, headers: noStoreHeaders() });
      }
      return null;
    } catch {
      return NextResponse.json({ error: 'Forbidden origin' }, { status: 403, headers: noStoreHeaders() });
    }
  }

  // Fallback for clients without Origin/Referer: require explicit custom fetch header
  if (req.headers.get('x-requested-with') !== 'fetch') {
    return NextResponse.json({ error: 'Missing origin verification' }, { status: 403, headers: noStoreHeaders() });
  }
  return null;
}

export function getForwardClientHeaders(req: Request): Record<string, string> {
  const out: Record<string, string> = {};
  const xff = req.headers.get('x-forwarded-for');
  const realIp = req.headers.get('x-real-ip');
  if (xff) out['X-Forwarded-For'] = xff;
  if (realIp) out['X-Real-IP'] = realIp;
  return out;
}

export async function forwardBackendJson(
  req: Request,
  path: string,
  init: RequestInit = {},
): Promise<{ ok: boolean; status: number; data: Record<string, unknown> | unknown[] }> {
  const url = `${getServerApiBase()}${path}`;
  const mergedHeaders: Record<string, string> = {
    Accept: 'application/json',
    ...getForwardClientHeaders(req),
  };

  if (init.headers) {
    const incoming = new Headers(init.headers);
    incoming.forEach((v, k) => {
      mergedHeaders[k] = v;
    });
  }

  try {
    const res = await fetch(url, {
      ...init,
      headers: mergedHeaders,
      cache: 'no-store',
      signal: AbortSignal.timeout(8000),
    });
    const text = await res.text();
    let parsed: Record<string, unknown> | unknown[] = {};
    if (text) {
      try {
        const jsonVal = JSON.parse(text) as unknown;
        if (Array.isArray(jsonVal) || (jsonVal && typeof jsonVal === 'object')) {
          parsed = jsonVal as Record<string, unknown> | unknown[];
        } else {
          parsed = { data: jsonVal };
        }
      } catch {
        parsed = { error: res.ok ? 'Invalid response format' : text.slice(0, 200) };
      }
    }
    return { ok: res.ok, status: res.status, data: parsed };
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Backend unavailable';
    return {
      ok: false,
      status: 502,
      data: { error: `Backend unreachable: ${msg}` },
    };
  }
}

export async function proxyOrderSubresource(
  req: Request,
  orderId: string,
  subpath: string,
  options: { method: 'GET' | 'POST'; queryPassThrough?: string[]; body?: string } = { method: 'GET' },
): Promise<NextResponse> {
  if (options.method === 'POST') {
    const originErr = assertSameOrigin(req);
    if (originErr) return originErr;
  }

  const cleanId = orderId.trim();
  if (!cleanId) {
    return NextResponse.json({ error: 'Order ID is required' }, { status: 400, headers: noStoreHeaders() });
  }

  const incomingUrl = new URL(req.url);
  const trackingToken = (
    req.headers.get('x-tracking-token') ||
    incomingUrl.searchParams.get('token') ||
    ''
  ).trim();
  const sessionToken = await getSessionCookieToken();

  const headers: Record<string, string> = {};
  if (sessionToken) {
    headers.Authorization = `Bearer ${sessionToken}`;
  }
  if (trackingToken) {
    headers['X-Tracking-Token'] = trackingToken;
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  const searchOut = new URLSearchParams();
  for (const key of options.queryPassThrough || []) {
    const val = incomingUrl.searchParams.get(key);
    if (val) searchOut.set(key, val);
  }
  const qs = searchOut.toString();
  const targetPath = `/api/web/orders/${encodeURIComponent(cleanId)}/${subpath}${qs ? `?${qs}` : ''}`;

  const upstream = await forwardBackendJson(req, targetPath, {
    method: options.method,
    headers,
    body: options.body,
  });

  const res = NextResponse.json(upstream.data, { status: upstream.status, headers: noStoreHeaders() });
  if (upstream.status === 401 && sessionToken) {
    clearSessionCookie(res, req);
  }
  return res;
}
