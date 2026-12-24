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

  if (upstream.status === 401) {
    const res = NextResponse.json(
      { authenticated: false, user: null },
      { status: 200, headers: noStoreHeaders() },
    );
    clearSessionCookie(res, req);
    return res;
  }

  if (upstream.status === 403) {
    const errMsg = !Array.isArray(upstream.data) ? upstream.data.error : 'Forbidden';
    const res = NextResponse.json(
      { authenticated: false, user: null, blocked: true, error: errMsg || 'Account blocked' },
      { status: 403, headers: noStoreHeaders() },
    );
    clearSessionCookie(res, req);
    return res;
  }

  if (!upstream.ok) {
    const errMsg = !Array.isArray(upstream.data) ? upstream.data.error : 'Profile unavailable';
    return NextResponse.json(
      { authenticated: false, user: null, error: errMsg || 'Profile unavailable' },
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
