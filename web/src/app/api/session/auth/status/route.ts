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

  if (
    upstream.ok &&
    upstream.data.status === 'verified' &&
    typeof upstream.data.token === 'string' &&
    upstream.data.token.length > 0
  ) {
    const jwtToken = upstream.data.token;
    const responseBody = {
      status: 'verified',
      user: upstream.data.user ?? null,
    };
    const res = NextResponse.json(responseBody, { status: 200, headers: noStoreHeaders() });
    attachSessionCookie(res, req, jwtToken);
    return res;
  }

  // Never forward raw token field even accidentally
  const sanitized = { ...upstream.data };
  delete sanitized.token;
  return NextResponse.json(sanitized, { status: upstream.status, headers: noStoreHeaders() });
}
