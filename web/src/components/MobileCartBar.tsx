'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight, ShoppingBag } from 'lucide-react';
import { useCart } from '@/context/CartContext';
import { formatPrice, getMessages, type Locale } from '@/lib/i18n';
import { getCheckoutMessages } from '@/lib/checkoutI18n';

export function MobileCartBar({ locale }: { locale: Locale }) {
  const pathname = usePathname() || '';
  const isHomeOrMenu =
    pathname === `/${locale}` ||
    pathname === `/${locale}/` ||
    pathname === `/${locale}/menu`;
  const { hydrated, availableCount, subtotal } = useCart();

  if (!isHomeOrMenu) return null;

  const t = getMessages(locale);
  const checkout = getCheckoutMessages(locale);
  const hasItems = hydrated && availableCount > 0;

  return (
    <aside className="mobile-cart-bar md:hidden" aria-label={t.header.cartLabel}>
      <span className="mobile-cart-total" data-cart-target>
        <ShoppingBag aria-hidden="true" size={18} />
        <span>{formatPrice(hasItems ? subtotal : 0, locale)}</span>
      </span>
      <Link
        href={hasItems ? `/${locale}/checkout` : `/${locale}/menu`}
        className="mobile-cart-action"
      >
        <span>{hasItems ? checkout.placeOrderBtn : t.home.orderNow}</span>
        <ArrowRight aria-hidden="true" size={18} />
      </Link>
    </aside>
  );
}
