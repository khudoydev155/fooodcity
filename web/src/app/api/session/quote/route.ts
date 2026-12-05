import { NextResponse } from 'next/server';
import {
  assertSameOrigin,
  forwardBackendJson,
  getSessionCookieToken,
  noStoreHeaders,
} from '@/lib/bff';

export async function POST(req: Request) {
  const originErr = assertSameOrigin(req);
  if (originErr) return originErr;

  let bodyText = '';
  try {
    const payload = await req.json();
    bodyText = JSON.stringify(payload);
  } catch {
    return NextResponse.json({ error: 'Invalid JSON' }, { status: 400, headers: noStoreHeaders() });
  }

  const token = await getSessionCookieToken();
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const upstream = await forwardBackendJson(req, '/api/web/quote', {
    method: 'POST',
    headers,
    body: bodyText,
  });
  return NextResponse.json(upstream.data, { status: upstream.status, headers: noStoreHeaders() });
}
