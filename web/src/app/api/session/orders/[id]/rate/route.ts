import { NextResponse } from 'next/server';
import { noStoreHeaders, proxyOrderSubresource } from '@/lib/bff';

export async function POST(
  req: Request,
  context: { params: Promise<{ id: string }> },
) {
  let bodyText = '';
  try {
    const payload = await req.json();
    bodyText = JSON.stringify(payload);
  } catch {
    return NextResponse.json({ error: 'Invalid JSON' }, { status: 400, headers: noStoreHeaders() });
  }

  const { id } = await context.params;
  return proxyOrderSubresource(req, id, 'rate', { method: 'POST', body: bodyText });
}
