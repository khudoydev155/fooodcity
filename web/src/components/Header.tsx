'use client';

import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight, Check, Menu as MenuIcon, Moon, ShoppingBag, Sun, X } from 'lucide-react';
import { BrandLogo } from './BrandLogo';
import { Button } from './ui/button';
import { useCart } from '@/context/CartContext';
import { DICTIONARY, formatPrice, getLocalizedField, getMessages, SUPPORTED_LOCALES, type Locale } from '@/lib/i18n';

const THEME_STORAGE_KEY = 'foodcity_web_theme';
const THEME_EVENT = 'foodcity-theme-change';

function subscribeTheme(onChange: () => void): () => void {
  window.addEventListener('storage', onChange);
  window.addEventListener(THEME_EVENT, onChange);
  return () => {
    window.removeEventListener('storage', onChange);
    window.removeEventListener(THEME_EVENT, onChange);
  };
}

function getThemeSnapshot(): 'light' | 'dark' {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
    if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      return 'dark';
    }
    return 'light';
  } catch {
    return 'light';
  }
}

export function Header({ locale, siteName }: { locale: Locale; siteName: string }) {
  const pathname = usePathname() || `/${locale}`;
  const t = getMessages(locale);
  const { hydrated, availableCount, subtotal, lastAdded, dismissAddedToast } = useCart();

  const theme = useSyncExternalStore(subscribeTheme, getThemeSnapshot, () => 'light');
  const [menuState, setMenuState] = useState<{ path: string; open: boolean }>({
    path: pathname,
    open: false,
  });
  const [scrolled, setScrolled] = useState(false);
  const prevCountRef = useRef<number | null>(null);
  const [badgePopKey, setBadgePopKey] = useState(0);

  const mobileMenuOpen = menuState.path === pathname ? menuState.open : false;
  const setMobileMenuOpen = (next: boolean | ((prev: boolean) => boolean)) => {
    setMenuState((prev) => {
      const currentOpen = prev.path === pathname ? prev.open : false;
      const target = typeof next === 'function' ? next(currentOpen) : next;
      return { path: pathname, open: target };
    });
  };

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const onScroll = () => {
      setScrolled(window.scrollY > 8);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenuState({ path: pathname, open: false });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [mobileMenuOpen, pathname]);

  useEffect(() => {
    if (!hydrated) return;
    if (prevCountRef.current !== null && prevCountRef.current !== availableCount) {
      const raf = requestAnimationFrame(() => {
        setBadgePopKey((k) => k + 1);
      });
      prevCountRef.current = availableCount;
      return () => cancelAnimationFrame(raf);
    }
    prevCountRef.current = availableCount;
    return undefined;
  }, [availableCount, hydrated]);

  useEffect(() => {
    if (!lastAdded) return;
    const timer = setTimeout(() => {
      dismissAddedToast();
    }, 2600);
    return () => clearTimeout(timer);
  }, [lastAdded, dismissAddedToast]);

  const toggleTheme = () => {
    const next = theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Ignore storage failures
    }
    window.dispatchEvent(new Event(THEME_EVENT));
  };

  const switchLocalePath = (targetLocale: Locale): string => {
    const stripped = pathname.replace(/^\/(uz|ru|en)(?=\/|$)/, '');
    return `/${targetLocale}${stripped}`;
  };

  const isHome = pathname === `/${locale}` || pathname === `/${locale}/`;
  const isMenu = pathname.startsWith(`/${locale}/menu`);
  const isCart = pathname.startsWith(`/${locale}/cart`);
  const isCheckout = pathname.startsWith(`/${locale}/checkout`);

  const showAddedToast = Boolean(lastAdded && !isCart && !isCheckout);
  const addedItemName = lastAdded
    ? getLocalizedField(lastAdded as unknown as Record<string, unknown>, 'name', locale)
    : '';

  return (
    <>
      <header
        className={`sticky top-0 z-40 border-b backdrop-blur-xl transition-[background-color,border-color,box-shadow] duration-200 ${
          scrolled
            ? 'border-[var(--border)] bg-[var(--card-bg)]/94 shadow-[var(--shadow-card)]'
            : 'border-[var(--border)]/70 bg-[var(--card-bg)]/84'
        }`}
      >
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-50 focus:rounded-xl focus:bg-[var(--primary)] focus:px-4 focus:py-2 focus:text-sm focus:font-bold focus:text-white"
        >
          {t.header.skipToContent}
        </a>

        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex items-center gap-7">
            <Link
              href={`/${locale}`}
              className="rounded-xl"
              onClick={() => setMobileMenuOpen(false)}
            >
              <BrandLogo siteName={siteName} subtitle={t.brandTagline} />
            </Link>

            <nav aria-label="Main navigation" className="hidden items-center gap-1.5 md:flex">
              <Link
                href={`/${locale}`}
                aria-current={isHome ? 'page' : undefined}
                className={`rounded-xl px-3.5 py-2 text-sm font-extrabold transition-all duration-150 ${
                  isHome
                    ? 'bg-[var(--primary)]/12 text-[var(--primary-text)] shadow-2xs'
                    : 'text-[var(--text2)] hover:bg-[var(--chip-bg)] hover:text-[var(--text)]'
                }`}
              >
                {t.nav.home}
              </Link>
              <Link
                href={`/${locale}/menu`}
                aria-current={isMenu ? 'page' : undefined}
                className={`rounded-xl px-3.5 py-2 text-sm font-extrabold transition-all duration-150 ${
                  isMenu
                    ? 'bg-[var(--primary)]/12 text-[var(--primary-text)] shadow-2xs'
                    : 'text-[var(--text2)] hover:bg-[var(--chip-bg)] hover:text-[var(--text)]'
                }`}
              >
                {t.nav.menu}
              </Link>
            </nav>
          </div>

          <div className="flex items-center gap-2 sm:gap-2.5">
            {/* Language Switcher */}
            <div
              className="hidden items-center rounded-xl border border-[var(--chip-border)] bg-[var(--chip-bg)] p-0.5 sm:inline-flex"
              role="group"
              aria-label={t.header.languageLabel}
            >
              {SUPPORTED_LOCALES.map((loc) => {
                const active = loc === locale;
                return (
                  <Link
                    key={loc}
                    href={switchLocalePath(loc)}
                    hrefLang={loc}
                    aria-current={active ? 'page' : undefined}
                    className={`rounded-[10px] px-2.5 py-1 text-xs font-extrabold transition-all duration-150 ${
                      active
                        ? 'bg-[var(--card-bg)] text-[var(--primary-text)] shadow-xs'
                        : 'text-[var(--text2)] hover:text-[var(--text)]'
                    }`}
                  >
                    {DICTIONARY[loc].localeShort}
                  </Link>
                );
              })}
            </div>

            {/* Theme Toggle */}
            <Button
              variant="secondary"
              size="icon"
              onClick={toggleTheme}
              aria-label={theme === 'light' ? t.header.darkTheme : t.header.lightTheme}
              title={theme === 'light' ? t.header.darkTheme : t.header.lightTheme}
              className="group"
            >
              {theme === 'light' ? (
                <Moon className="h-4 w-4 transition-transform duration-200 group-hover:-rotate-12" />
              ) : (
                <Sun className="h-4 w-4 text-[var(--accent)] transition-transform duration-200 group-hover:rotate-45" />
              )}
            </Button>

            {/* Cart Button */}
            <Link
              href={`/${locale}/cart`}
              aria-label={t.header.cartLabel}
              className={`inline-flex h-10 items-center gap-2 rounded-xl px-3.5 text-sm font-black transition-all duration-150 active:scale-[0.97] ${
                isCart || (hydrated && availableCount > 0)
                  ? 'brand-gradient brand-shadow text-white hover:brightness-105'
                  : 'border border-[var(--chip-border)] bg-[var(--chip-bg)] text-[var(--text)] hover:border-[var(--primary)]/40 hover:bg-[var(--card-bg)]'
              }`}
            >
              <ShoppingBag className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="hidden sm:inline">{t.nav.cart}</span>
              {hydrated && availableCount > 0 ? (
                <span
                  key={badgePopKey}
                  className="fc-animate-pop inline-flex items-center gap-1.5 rounded-lg bg-white/22 px-2 py-0.5 text-xs font-black tabular-nums"
                >
                  <span>{availableCount}</span>
                  <span className="hidden lg:inline">• {formatPrice(subtotal, locale)}</span>
                </span>
              ) : (
                <span
                  className={`inline-flex h-5 min-w-5 items-center justify-center rounded-md px-1.5 text-xs font-extrabold tabular-nums ${
                    isCart ? 'bg-white/22 text-white' : 'bg-[var(--text)]/10 text-[var(--text)]'
                  }`}
                >
                  0
                </span>
              )}
            </Link>

            {/* Mobile Drawer Trigger */}
            <Button
              variant="secondary"
              size="icon"
              onClick={() => setMobileMenuOpen((v) => !v)}
              aria-expanded={mobileMenuOpen}
              aria-controls="mobile-nav-drawer"
              aria-label={t.header.menuToggle}
              className="md:hidden"
            >
              {mobileMenuOpen ? <X className="h-5 w-5" /> : <MenuIcon className="h-5 w-5" />}
            </Button>
          </div>
        </div>

        {/* Animated Mobile Dropdown Panel */}
        <div
          id="mobile-nav-drawer"
          className="fc-collapse border-t border-[var(--border)] bg-[var(--card-bg)] md:hidden"
          data-open={mobileMenuOpen ? 'true' : 'false'}
          aria-hidden={!mobileMenuOpen}
        >
          <div>
            <div className="px-4 py-3">
              <nav aria-label="Mobile navigation" className="flex flex-col gap-1.5">
                <Link
                  href={`/${locale}`}
                  tabIndex={mobileMenuOpen ? 0 : -1}
                  onClick={() => setMobileMenuOpen(false)}
                  className={`rounded-xl px-3.5 py-2.5 text-sm font-bold transition-colors ${
                    isHome
                      ? 'bg-[var(--primary)]/12 text-[var(--primary-text)]'
                      : 'text-[var(--text)] hover:bg-[var(--chip-bg)]'
                  }`}
                >
                  {t.nav.home}
                </Link>
                <Link
                  href={`/${locale}/menu`}
                  tabIndex={mobileMenuOpen ? 0 : -1}
                  onClick={() => setMobileMenuOpen(false)}
                  className={`rounded-xl px-3.5 py-2.5 text-sm font-bold transition-colors ${
                    isMenu
                      ? 'bg-[var(--primary)]/12 text-[var(--primary-text)]'
                      : 'text-[var(--text)] hover:bg-[var(--chip-bg)]'
                  }`}
                >
                  {t.nav.menu}
                </Link>
                <Link
                  href={`/${locale}/cart`}
                  tabIndex={mobileMenuOpen ? 0 : -1}
                  onClick={() => setMobileMenuOpen(false)}
                  className={`rounded-xl px-3.5 py-2.5 text-sm font-bold transition-colors ${
                    isCart
                      ? 'bg-[var(--primary)]/12 text-[var(--primary-text)]'
                      : 'text-[var(--text)] hover:bg-[var(--chip-bg)]'
                  }`}
                >
                  {t.nav.cart}
                </Link>
              </nav>

              <div className="mt-3 flex items-center justify-between border-t border-[var(--border)] pt-3">
                <span className="text-xs font-bold text-[var(--text2)]">{t.header.languageLabel}</span>
                <div className="inline-flex items-center rounded-xl border border-[var(--chip-border)] bg-[var(--chip-bg)] p-0.5">
                  {SUPPORTED_LOCALES.map((loc) => (
                    <Link
                      key={loc}
                      href={switchLocalePath(loc)}
                      hrefLang={loc}
                      tabIndex={mobileMenuOpen ? 0 : -1}
                      onClick={() => setMobileMenuOpen(false)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-extrabold ${
                        loc === locale
                          ? 'bg-[var(--card-bg)] text-[var(--primary-text)] shadow-2xs'
                          : 'text-[var(--text2)]'
                      }`}
                    >
                      {DICTIONARY[loc].localeShort}
                    </Link>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </header>

      {/* Non-intrusive Add-to-Cart confirmation toast */}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-4 bottom-20 z-40 flex justify-center md:inset-x-auto md:right-6 md:bottom-6 md:justify-end"
      >
        {showAddedToast && lastAdded ? (
          <div
            key={lastAdded.nonce}
            className="fc-animate-sheet-up pointer-events-auto flex max-w-sm items-center gap-3 rounded-2xl border border-[var(--border)] bg-[var(--card-bg)]/95 px-3.5 py-2.5 text-xs shadow-[var(--shadow-card-hover)] backdrop-blur-xl"
          >
            <span
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-[var(--success)] text-white"
              aria-hidden="true"
            >
              <Check className="h-4 w-4" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate font-black text-[var(--text)]">{addedItemName}</p>
              <p className="font-semibold text-[var(--success-text)]">
                +{lastAdded.delta} {t.menu.inCart.toLowerCase()}
              </p>
            </div>
            <Link
              href={`/${locale}/cart`}
              onClick={dismissAddedToast}
              className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-[var(--primary)]/12 px-2.5 py-1.5 font-black text-[var(--primary-text)] transition-colors hover:bg-[var(--primary)]/20"
            >
              <span>{t.nav.cart}</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        ) : null}
      </div>
    </>
  );
}
