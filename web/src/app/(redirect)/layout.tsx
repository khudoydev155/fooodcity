import type { ReactNode } from 'react';
import { DEFAULT_LOCALE } from '@/lib/i18n';

export default function RedirectRootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang={DEFAULT_LOCALE}>
      <body>{children}</body>
    </html>
  );
}
