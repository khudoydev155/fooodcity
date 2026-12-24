import { NextResponse } from 'next/server';
import { attachSessionCookie, forwardBackendJson, noStoreHeaders } from '@/lib/bff';

export async function GET(req: Request) {
  const url = new URL(req.url);
  const nonce = (url.searchParams.get('nonce') || '').trim();
  const pollSecret = (req.headers.get('x-poll-secret') || '').trim();

  if (!nonce || !pollSecret) {
    return NextResponse.json(
      { error: 'nonce and X-Poll-Secret are required' },
      { status: 400, headers: noStoreHeaders() },
    );
  }

  const upstream = await forwardBackendJson(
    req,
    `/api/web/auth/status?nonce=${encodeURIComponent(nonce)}`,
    {
      method: 'GET',
      headers: { 'X-Poll-Secret': pollSecret },
    },
  );

  if (Array.isArray(upstream.data)) {
    return NextResponse.json(
      { error: 'Unexpected auth response' },
      { status: 502, headers: noStoreHeaders() },
    );
  }

  const payload = upstream.data;
  if (
    upstream.ok &&
    payload.status === 'verified' &&
    typeof payload.token === 'string' &&
    payload.token.length > 0
  ) {
    const jwtToken = payload.token;
    const responseBody = {
      status: 'verified',
      user: payload.user ?? null,
    };
    const res = NextResponse.json(responseBody, { status: 200, headers: noStoreHeaders() });
    attachSessionCookie(res, req, jwtToken);
    return res;
  }

  // Never forward raw token field even accidentally
  const sanitized = { ...payload };
  delete sanitized.token;
  return NextResponse.json(sanitized, { status: upstream.status, headers: noStoreHeaders() });
}
