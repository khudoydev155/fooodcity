import React from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowUpRight, Clock3, MapPin, Phone } from 'lucide-react';
import { BurgerMark } from '@/components/BurgerMark';
import { fetchPublicConfigSafe, sanitizeExternalHref } from '@/lib/api';
import { getMessages, isLocale, type Locale } from '@/lib/i18n';
import { buildLocaleAlternates } from '@/lib/seo';

export const revalidate = 45;

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);

  return {
    title: t.meta.contactsTitle,
    description: t.meta.contactsDescription,
    alternates: buildLocaleAlternates(locale, '/contacts'),
  };
}

export default async function ContactsPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale: rawLocale } = await params;
  const locale: Locale = isLocale(rawLocale) ? rawLocale : 'uz';
  const t = getMessages(locale);
  const config = await fetchPublicConfigSafe();
  const contacts = config.contacts;
  const instagramUrl = sanitizeExternalHref(contacts.instagram_url);
  const telegramUrl = sanitizeExternalHref(contacts.telegram_bot_url);
  const payments = [
    config.payment_methods.cash ? t.footer.cashLabel : null,
    config.payment_methods.click ? 'Click' : null,
    config.payment_methods.payme ? 'Payme' : null,
  ].filter((method): method is string => method !== null);
  const hasContactMethods = contacts.phones.length > 0 || instagramUrl || telegramUrl;

  return (
    <div className="page-gutter space-y-8 py-8 sm:py-12">
      <header className="route-hero">
        <div className="route-hero-copy">
          <h1>{t.pages.contactsTitle}</h1>
          <p>{t.pages.contactsSubtitle}</p>
        </div>
        <BurgerMark className="route-hero-mark" />
      </header>

      {!config.available ? (
        <p className="catalog-state" role="alert">{t.home.catalogUnavailable}</p>
      ) : (
        <div className="contacts-page-layout">
          <section aria-labelledby="contact-methods-title">
            <h2 id="contact-methods-title" className="contacts-page-heading">{t.pages.contactsTitle}</h2>
            {hasContactMethods ? (
              <ul className="contacts-page-list fc-stagger">
                {contacts.phones.map((phone) => {
                  const tel = phone.replace(/[^\d+]/g, '');
                  return (
                    <li key={phone}>
                      <Phone aria-hidden="true" size={21} />
                      <a href={`tel:${tel}`}>{phone}</a>
                    </li>
                  );
                })}
                {telegramUrl ? (
                  <li>
                    <span className="contacts-page-label">{t.pages.telegram}</span>
                    <a href={telegramUrl} target="_blank" rel="noopener noreferrer">
                      {contacts.telegram_bot_handle || contacts.telegram_bot_url}
                      <ArrowUpRight aria-hidden="true" size={17} />
                    </a>
                  </li>
                ) : null}
                {instagramUrl ? (
                  <li>
                    <span className="contacts-page-label">{t.pages.instagram}</span>
                    <a href={instagramUrl} target="_blank" rel="noopener noreferrer">
                      {contacts.instagram_handle || contacts.instagram_url}
                      <ArrowUpRight aria-hidden="true" size={17} />
                    </a>
                  </li>
                ) : null}
              </ul>
            ) : (
              <p className="brand-card rounded-[var(--radius-ui)] p-6" role="status">
                {t.pages.contactsUnavailable}
              </p>
            )}
          </section>

          <aside className="contacts-page-facts fc-stagger">
            {contacts.opening_hours ? (
              <section>
                <h2><Clock3 aria-hidden="true" size={23} />{t.pages.hours}</h2>
                <p>{contacts.opening_hours}</p>
              </section>
            ) : null}
            {payments.length > 0 ? (
              <section>
                <h2>{t.pages.payments}</h2>
                <p>{payments.join(' · ')}</p>
              </section>
            ) : null}
            {config.branches.length > 0 ? (
              <Link className="contacts-page-branches" href={`/${locale}/branches`}>
                <MapPin aria-hidden="true" size={20} />
                {t.pages.branchesTitle}
                <ArrowUpRight aria-hidden="true" size={17} />
              </Link>
            ) : null}
          </aside>
        </div>
      )}
    </div>
  );
}
