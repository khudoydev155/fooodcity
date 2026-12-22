import { NextResponse } from 'next/server';
import {
  assertSameOrigin,
  clearSessionCookie,
  forwardBackendJson,
  getSessionCookieToken,
  noStoreHeaders,
} from '@/lib/bff';

export async function GET(req: Request) {
  const token = await getSessionCookieToken();
  if (!token) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401, headers: noStoreHeaders() });
  }

  const incomingUrl = new URL(req.url);
  const limitRaw = incomingUrl.searchParams.get('limit');
  const limit = limitRaw ? `?limit=${encodeURIComponent(limitRaw)}` : '';

  const upstream = await forwardBackendJson(req, `/api/web/user/orders${limit}`, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  const responsePayload =
    upstream.status >= 200 &&
    upstream.status < 300 &&
    upstream.data &&
    typeof upstream.data === 'object' &&
    !Array.isArray(upstream.data) &&
    Array.isArray((upstream.data as { data?: unknown }).data)
      ? (upstream.data as { data: unknown[] }).data
      : upstream.data;

  const res = NextResponse.json(responsePayload, { status: upstream.status, headers: noStoreHeaders() });
  if (upstream.status === 401) {
    clearSessionCookie(res, req);
  }
  return res;
}

export async function POST(req: Request) {
  const originErr = assertSameOrigin(req);
  if (originErr) return originErr;

  const token = await getSessionCookieToken();
  if (!token) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401, headers: noStoreHeaders() });
  }

  let bodyText = '';
  try {
    const payload = await req.json();
    bodyText = JSON.stringify(payload);
  } catch {
    return NextResponse.json({ error: 'Invalid JSON' }, { status: 400, headers: noStoreHeaders() });
  }

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Authorization: `Bearer ${token}`,
  };
  const idemKey = (req.headers.get('idempotency-key') || '').trim();
  if (idemKey) {
    headers['Idempotency-Key'] = idemKey;
  }

  const upstream = await forwardBackendJson(req, '/api/web/orders', {
    method: 'POST',
    headers,
    body: bodyText,
  });

  const responsePayload =
    upstream.status >= 200 &&
    upstream.status < 300 &&
    upstream.data &&
    typeof upstream.data === 'object' &&
    !Array.isArray(upstream.data) &&
    Array.isArray((upstream.data as { data?: unknown }).data)
      ? (upstream.data as { data: unknown[] }).data
      : upstream.data;

  const res = NextResponse.json(responsePayload, { status: upstream.status, headers: noStoreHeaders() });
  if (upstream.status === 401) {
    clearSessionCookie(res, req);
  }
  return res;
}
