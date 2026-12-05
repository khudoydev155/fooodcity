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
    return NextResponse.json({ authenticated: false, user: null }, { status: 200, headers: noStoreHeaders() });
  }

  const upstream = await forwardBackendJson(req, '/api/web/user/profile', {
    method: 'GET',
    headers: { Authorization: `Bearer ${token}` },
  });

  if (upstream.status === 401 || upstream.status === 403) {
    const res = NextResponse.json(
      { authenticated: false, user: null },
      { status: 200, headers: noStoreHeaders() },
    );
    clearSessionCookie(res, req);
    return res;
  }

  if (!upstream.ok) {
    return NextResponse.json(
      { authenticated: false, user: null, error: upstream.data.error || 'Profile unavailable' },
      { status: upstream.status, headers: noStoreHeaders() },
    );
  }

  return NextResponse.json(
    { authenticated: true, user: upstream.data },
    { status: 200, headers: noStoreHeaders() },
  );
}

export async function DELETE(req: Request) {
  const originErr = assertSameOrigin(req);
  if (originErr) return originErr;

  const res = NextResponse.json({ authenticated: false, user: null }, { status: 200, headers: noStoreHeaders() });
  clearSessionCookie(res, req);
  return res;
}
