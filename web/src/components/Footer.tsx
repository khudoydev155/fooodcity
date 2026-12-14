import React from 'react';
import Link from 'next/link';
import { AtSign, Clock3, MapPin, Phone, Send } from 'lucide-react';
import { BrandLogo } from './BrandLogo';
import { CashLogo, ClickLogo, PaymeLogo } from './PaymentBadges';
import { sanitizeExternalHref, type PublicConfig } from '@/lib/api';
import { getLocalizedField, getMessages, resolveBrandName, type Locale } from '@/lib/i18n';

export function Footer({ locale, config }: { locale: Locale; config: PublicConfig }) {
  const t = getMessages(locale);
  const displayName = resolveBrandName(config.site_name);
  const { contacts, branches, payment_methods } = config;
  const botHref = sanitizeExternalHref(contacts.telegram_bot_url);
  const instagramHref = sanitizeExternalHref(contacts.instagram_url);
  const currentYear = new Date().getFullYear();

  return (
    <footer className="site-footer">
      <div className="footer-main">
        <div className="footer-brand">
          <Link href={`/${locale}`} className="footer-logo">
            <BrandLogo siteName={displayName} compact tone="light" />
          </Link>
          <p>{t.footer.description}</p>
          {botHref ? (
            <a href={botHref} target="_blank" rel="noopener noreferrer" className="footer-bot-link">
              <Send aria-hidden="true" size={20} />
              <span>{t.footer.telegramBotCta}</span>
            </a>
          ) : null}
        </div>

        <div className="footer-details">
          <section aria-labelledby="footer-contacts">
            <h2 id="footer-contacts">{t.footer.contactsTitle}</h2>
            <ul>
              {contacts.phones.map((phone) => (
                <li key={phone}>
                  <Phone aria-hidden="true" size={20} />
                  <a href={`tel:${phone.replace(/[^+\d]/g, '')}`}>{phone}</a>
                </li>
              ))}
              {contacts.opening_hours ? (
                <li>
                  <Clock3 aria-hidden="true" size={20} />
                  <span>{contacts.opening_hours}</span>
                </li>
              ) : null}
              {contacts.telegram_bot_handle && botHref ? (
                <li>
                  <Send aria-hidden="true" size={20} />
                  <a href={botHref} target="_blank" rel="noopener noreferrer">
                    {contacts.telegram_bot_handle}
                  </a>
                </li>
              ) : null}
              {contacts.instagram_handle && instagramHref ? (
                <li>
                  <AtSign aria-hidden="true" size={20} />
                  <a href={instagramHref} target="_blank" rel="noopener noreferrer">
                    {contacts.instagram_handle}
                  </a>
                </li>
              ) : null}
            </ul>
          </section>

          {branches.length > 0 ? (
            <section aria-labelledby="footer-branches">
              <h2 id="footer-branches">{t.footer.branchesTitle}</h2>
              <ul>
                {branches.map((branch) => (
                  <li key={branch.id}>
                    <MapPin aria-hidden="true" size={20} />
                    <span>
                      <strong>{getLocalizedField(branch, 'name', locale)}</strong>
                      {getLocalizedField(branch, 'address', locale) ? (
                        <span className="footer-branch-address">
                          {getLocalizedField(branch, 'address', locale)}
                        </span>
                      ) : null}
                      {branch.hours ? (
                        <span className="footer-branch-address">{branch.hours}</span>
                      ) : null}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <section aria-labelledby="footer-payments">
            <h2 id="footer-payments">{t.footer.paymentsTitle}</h2>
            <div className="footer-payment-list">
              {payment_methods.click ? (
                <span>
                  <ClickLogo size={30} />
                  <span>Click</span>
                </span>
              ) : null}
              {payment_methods.payme ? (
                <span>
                  <PaymeLogo size={30} />
                  <span>Payme</span>
                </span>
              ) : null}
              {payment_methods.cash ? (
                <span>
                  <CashLogo size={30} label={t.footer.cashLabel} />
                  <span>{t.footer.cashLabel}</span>
                </span>
              ) : null}
            </div>
            <nav aria-label={t.header.menuToggle} className="footer-links">
              <Link href={`/${locale}/menu`}>{t.nav.menu}</Link>
              <Link href={`/${locale}/promos`}>{t.nav.promos}</Link>
              <Link href={`/${locale}/branches`}>{t.nav.branches}</Link>
              <Link href={`/${locale}/about`}>{t.nav.about}</Link>
              <Link href={`/${locale}/contacts`}>{t.nav.contacts}</Link>
              <Link href={`/${locale}/cart`}>{t.nav.cart}</Link>
            </nav>
          </section>
        </div>
      </div>

      <p className="footer-wordmark" aria-hidden="true">{displayName}</p>
      <div className="footer-bottom">
        <p>© {currentYear} {displayName}. {t.footer.rights}</p>
        <p>{t.brandTagline}</p>
      </div>
    </footer>
  );
}
