import { proxyOrderSubresource } from '@/lib/bff';

export async function POST(
  req: Request,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  return proxyOrderSubresource(req, id, 'cancel', { method: 'POST' });
}
