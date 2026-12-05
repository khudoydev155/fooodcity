import { NextResponse } from 'next/server';
import { assertSameOrigin, forwardBackendJson, noStoreHeaders } from '@/lib/bff';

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

  const upstream = await forwardBackendJson(req, '/api/web/auth/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: bodyText,
  });
  return NextResponse.json(upstream.data, { status: upstream.status, headers: noStoreHeaders() });
}
