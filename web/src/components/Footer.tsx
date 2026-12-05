import React from 'react';
import Link from 'next/link';
import { AtSign, Clock, MapPin, Phone, Send } from 'lucide-react';
import { BrandLogo } from './BrandLogo';
import { CashLogo, ClickLogo, PaymeLogo } from './PaymentBadges';
import { sanitizeExternalHref, type PublicConfig } from '@/lib/api';
import { getLocalizedField, getMessages, type Locale } from '@/lib/i18n';

export function Footer({ locale, config }: { locale: Locale; config: PublicConfig }) {
  const t = getMessages(locale);
  const { contacts, branches, payment_methods } = config;
  const botHref = sanitizeExternalHref(contacts.telegram_bot_url);
  const instagramHref = sanitizeExternalHref(contacts.instagram_url);
  const currentYear = 2026;

  return (
    <footer className="mt-16 border-t border-[var(--border)] bg-[var(--bg-soft)]">
      <div className="brand-gradient h-0.5 w-full opacity-70" aria-hidden="true" />
      <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
        <div className="grid gap-10 md:grid-cols-2 lg:grid-cols-4">
          {/* Brand Column */}
          <div className="space-y-4">
            <Link href={`/${locale}`} className="inline-flex rounded-xl">
              <BrandLogo siteName={config.site_name} compact />
            </Link>
            <p className="text-sm leading-relaxed text-[var(--text2)]">{t.footer.description}</p>
            {botHref ? (
              <a
                href={botHref}
                target="_blank"
                rel="noopener noreferrer"
                className="brand-gradient brand-shadow inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-extrabold text-white transition-all duration-150 hover:-translate-y-0.5 hover:brightness-105 active:translate-y-0 active:scale-[0.98]"
              >
                <Send className="h-4 w-4" aria-hidden="true" />
                <span>{t.footer.telegramBotCta}</span>
              </a>
            ) : null}
          </div>

          {/* Contacts & Opening Hours from /api/public/config */}
          <div className="space-y-3">
            <h2 className="text-xs font-black uppercase tracking-wider text-[var(--text2)]">
              {t.footer.contactsTitle}
            </h2>
            {contacts.phones.length > 0 || contacts.opening_hours || botHref || instagramHref ? (
              <ul className="space-y-2.5 text-sm text-[var(--text2)]">
                {contacts.phones.map((phone) => (
                  <li key={phone}>
                    <a
                      href={`tel:${phone.replace(/[^+\d]/g, '')}`}
                      className="inline-flex items-center gap-2 font-bold tabular-nums text-[var(--text)] transition-colors hover:text-[var(--primary-text)]"
                    >
                      <Phone className="h-4 w-4 text-[var(--primary)]" aria-hidden="true" />
                      <span>{phone}</span>
                    </a>
                  </li>
                ))}
                {contacts.opening_hours ? (
                  <li className="inline-flex items-center gap-2">
                    <Clock className="h-4 w-4 shrink-0 text-[var(--primary)]" aria-hidden="true" />
                    <span>
                      {t.footer.hoursTitle}: {contacts.opening_hours}
                    </span>
                  </li>
                ) : null}
                {contacts.telegram_bot_handle && botHref ? (
                  <li>
                    <a
                      href={botHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-2 font-semibold transition-colors hover:text-[var(--primary-text)]"
                    >
                      <Send className="h-4 w-4 text-[var(--primary)]" aria-hidden="true" />
                      <span>{contacts.telegram_bot_handle}</span>
                    </a>
                  </li>
                ) : null}
                {contacts.instagram_handle && instagramHref ? (
                  <li>
                    <a
                      href={instagramHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-2 font-semibold transition-colors hover:text-[var(--primary-text)]"
                    >
                      <AtSign className="h-4 w-4 text-[var(--primary)]" aria-hidden="true" />
                      <span>{contacts.instagram_handle}</span>
                    </a>
                  </li>
                ) : null}
              </ul>
            ) : (
              <p className="text-xs leading-relaxed text-[var(--text2)]">{t.home.catalogUnavailable}</p>
            )}
          </div>

          {/* Branches from /api/public/config */}
          {branches.length > 0 ? (
            <div className="space-y-3">
              <h2 className="text-xs font-black uppercase tracking-wider text-[var(--text2)]">
                {t.footer.branchesTitle}
              </h2>
              <ul className="space-y-3 text-sm text-[var(--text2)]">
                {branches.map((branch) => {
                  const name = getLocalizedField(branch, 'name', locale);
                  const address = getLocalizedField(branch, 'address', locale);
                  return (
                    <li key={branch.id} className="space-y-0.5">
                      <p className="inline-flex items-start gap-1.5 font-bold text-[var(--text)]">
                        <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-[var(--primary)]" aria-hidden="true" />
                        <span>{name}</span>
                      </p>
                      {address ? <p className="pl-5 text-xs">{address}</p> : null}
                      {branch.hours ? <p className="pl-5 text-xs tabular-nums">{branch.hours}</p> : null}
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}

          {/* Accepted Payments from /api/public/config */}
          <div className="space-y-3">
            <h2 className="text-xs font-black uppercase tracking-wider text-[var(--text2)]">
              {t.footer.paymentsTitle}
            </h2>
            <div className="flex flex-wrap items-center gap-2.5">
              {payment_methods.click ? (
                <div className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--card-bg)] px-2.5 py-1.5 shadow-2xs transition-transform duration-150 hover:-translate-y-0.5">
                  <ClickLogo size={26} />
                  <span className="text-xs font-extrabold text-[var(--text)]">Click</span>
                </div>
              ) : null}
              {payment_methods.payme ? (
                <div className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--card-bg)] px-2.5 py-1.5 shadow-2xs transition-transform duration-150 hover:-translate-y-0.5">
                  <PaymeLogo size={26} />
                  <span className="text-xs font-extrabold text-[var(--text)]">Payme</span>
                </div>
              ) : null}
              {payment_methods.cash ? (
                <div className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--card-bg)] px-2.5 py-1.5 shadow-2xs transition-transform duration-150 hover:-translate-y-0.5">
                  <CashLogo size={26} label={t.footer.cashLabel} />
                  <span className="text-xs font-extrabold text-[var(--text)]">{t.footer.cashLabel}</span>
                </div>
              ) : null}
            </div>
            <div className="flex gap-3 pt-2 text-xs font-bold text-[var(--text2)]">
              <Link href={`/${locale}/menu`} className="transition-colors hover:text-[var(--primary-text)]">
                {t.nav.menu}
              </Link>
              <span aria-hidden="true">•</span>
              <Link href={`/${locale}/cart`} className="transition-colors hover:text-[var(--primary-text)]">
                {t.nav.cart}
              </Link>
            </div>
          </div>
        </div>

        <div className="mt-10 flex flex-col items-center justify-between gap-2 border-t border-[var(--border)] pt-6 text-xs text-[var(--text2)] sm:flex-row">
          <p>
            © {currentYear} {config.site_name}. {t.footer.rights}
          </p>
          <p>{t.brandTagline}</p>
        </div>
      </div>
    </footer>
  );
}
