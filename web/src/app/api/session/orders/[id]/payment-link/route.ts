import { proxyOrderSubresource } from '@/lib/bff';

export async function GET(
  req: Request,
  context: { params: Promise<{ id: string }> },
) {
  const { id } = await context.params;
  return proxyOrderSubresource(req, id, 'payment-link', {
    method: 'GET',
    queryPassThrough: ['provider', 'lang'],
  });
}
