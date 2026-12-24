'use client';

import React, { useEffect, useState } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import {
  CheckCircle2,
  ExternalLink,
  Loader2,
  LogOut,
  Phone,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { TurnstileWidget } from './TurnstileWidget';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card } from './ui/card';
import { Input } from './ui/input';
import type { WebSessionUser } from '@/lib/api';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import {
  normalizeUzPhoneInput,
  type PhoneAuthAction,
  type PhoneAuthState,
} from '@/lib/checkoutMachine';
import type { Locale } from '@/lib/i18n';

const POLL_INTERVAL_MS = 2200;

export function TelegramVerifyStep({
  locale,
  turnstileEnabled,
  turnstileSiteKey,
  authState,
  dispatchAuth,
  customerName,
  onCustomerNameChange,
  onVerified,
}: {
  locale: Locale;
  turnstileEnabled: boolean;
  turnstileSiteKey: string;
  authState: PhoneAuthState;
  dispatchAuth: React.Dispatch<PhoneAuthAction>;
  customerName: string;
  onCustomerNameChange: (name: string) => void;
  onVerified?: (user: WebSessionUser) => void;
}) {
  const t = getCheckoutMessages(locale);
  const [phoneInput, setPhoneInput] = useState('+998');
  const [phoneValidationError, setPhoneValidationError] = useState<string | null>(null);
  const [turnstileToken, setTurnstileToken] = useState('');
  const [secondsLeft, setSecondsLeft] = useState(0);

  const isWaitingForBot = authState.status === 'pending' || authState.status === 'bot_started';

  useEffect(() => {
    if (!isWaitingForBot) {
      return;
    }
    const deadline = Date.now() + Math.max(30, authState.expiresIn || 300) * 1000;
    const updateClock = () => {
      const rem = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      setSecondsLeft(rem);
      if (rem <= 0) {
        dispatchAuth({ type: 'EXPIRED', error: t.auth.expiredError });
      }
    };
    updateClock();
    const timer = setInterval(updateClock, 1000);
    return () => clearInterval(timer);
  }, [isWaitingForBot, authState.nonce, authState.expiresIn, dispatchAuth, t.auth.expiredError]);

  useEffect(() => {
    if (
      (authState.status !== 'pending' && authState.status !== 'bot_started') ||
      !authState.nonce ||
      !authState.pollSecret
    ) {
      return;
    }

    let cancelled = false;

    const checkOnce = async () => {
      if (cancelled || document.visibilityState === 'hidden') return;
      try {
        const res = await fetch(
          `/api/session/auth/status?nonce=${encodeURIComponent(authState.nonce || '')}`,
          {
            method: 'GET',
            headers: { 'X-Poll-Secret': authState.pollSecret || '' },
            cache: 'no-store',
          },
        );
        const body = (await res.json().catch(() => ({}))) as {
          status?: string;
          error?: string;
          user?: WebSessionUser;
        };
        if (cancelled) return;

        if (res.status === 410 || body.status === 'expired') {
          setTurnstileToken('');
          dispatchAuth({ type: 'EXPIRED', error: body.error || t.auth.expiredError });
          return;
        }

        if (res.status === 429 || res.status >= 500) {
          // Transient rate-limit/upstream blip — keep polling until deadline
          return;
        }

        if (!res.ok) {
          setTurnstileToken('');
          dispatchAuth({ type: 'POLL_ERROR', error: body.error || t.auth.startError });
          return;
        }

        if (body.status === 'verified' && body.user) {
          dispatchAuth({ type: 'VERIFIED', user: body.user });
          onVerified?.(body.user);
          return;
        }

        if (body.status === 'pending' || body.status === 'bot_started') {
          dispatchAuth({ type: 'POLL_UPDATE', status: body.status });
        }
      } catch {
        // Keep polling on transient offline hiccup until timer expires
      }
    };

    const interval = setInterval(() => {
      void checkOnce();
    }, POLL_INTERVAL_MS);

    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        void checkOnce();
      }
    };
    document.addEventListener('visibilitychange', onVisibilityChange);

    return () => {
      cancelled = true;
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [
    authState.status,
    authState.nonce,
    authState.pollSecret,
    dispatchAuth,
    onVerified,
    t.auth.expiredError,
    t.auth.startError,
  ]);

  const handleStartVerification = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setPhoneValidationError(null);

    const normalized = normalizeUzPhoneInput(phoneInput);
    if (!normalized) {
      setPhoneValidationError(t.auth.phoneError);
      return;
    }

    if (turnstileEnabled && !turnstileToken) {
      setPhoneValidationError(t.auth.turnstilePrompt);
      return;
    }

    dispatchAuth({ type: 'START_REQUESTED' });
    try {
      const res = await fetch('/api/session/auth/start', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'fetch',
        },
        body: JSON.stringify({
          phone: normalized,
          customer_name: customerName.trim(),
          lang: locale,
          captcha_token: turnstileToken || undefined,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        nonce?: string;
        poll_secret?: string;
        bot_url?: string;
        expires_in?: number;
        error?: string;
      };
      if (!res.ok || !data.nonce || !data.poll_secret || !data.bot_url) {
        dispatchAuth({
          type: 'START_FAILED',
          error: data.error || t.auth.startError,
        });
        return;
      }

      dispatchAuth({
        type: 'START_SUCCEEDED',
        nonce: data.nonce,
        pollSecret: data.poll_secret,
        botUrl: data.bot_url,
        expiresIn: Number(data.expires_in) || 300,
      });
    } catch {
      dispatchAuth({ type: 'START_FAILED', error: t.auth.startError });
    } finally {
      setTurnstileToken('');
    }
  };

  const handleLogout = async () => {
    setTurnstileToken('');
    try {
      await fetch('/api/session/me', {
        method: 'DELETE',
        headers: { 'X-Requested-With': 'fetch' },
      });
    } catch {
      // Clear local state regardless
    }
    dispatchAuth({ type: 'LOGGED_OUT' });
  };

  if (authState.status === 'verified' && authState.user) {
    return (
      <Card
        aria-labelledby="auth-verified-heading"
        className="fc-animate-scale-in border-[var(--success)]/35 p-5 sm:p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3.5">
            <span
              className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[var(--success)] text-white shadow-xs"
              aria-hidden="true"
            >
              <CheckCircle2 className="h-5 w-5" />
            </span>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-black uppercase tracking-wider text-[var(--success-text)]">
                  01
                </span>
                <h2 id="auth-verified-heading" className="text-sm font-black text-[var(--text)]">
                  {t.auth.verifiedBadge}
                </h2>
              </div>
              <p className="mt-0.5 text-sm font-extrabold tabular-nums text-[var(--text2)]" dir="ltr">
                {authState.user.phone}
              </p>
            </div>
          </div>

          <Button variant="secondary" size="sm" onClick={handleLogout}>
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t.auth.switchAccount}</span>
          </Button>
        </div>
      </Card>
    );
  }

  const awaitingBot = authState.status === 'pending' || authState.status === 'bot_started';
  const totalSeconds = Math.max(30, authState.expiresIn || 300);
  const timerPercent = Math.max(0, Math.min(100, (secondsLeft / totalSeconds) * 100));

  return (
    <Card aria-labelledby="auth-step-heading" className="space-y-4 p-5 sm:p-6">
      <div className="flex items-start gap-3.5">
        <span
          className="brand-gradient flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl text-white shadow-xs"
          aria-hidden="true"
        >
          <ShieldCheck className="h-5 w-5" />
        </span>
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded-md bg-[var(--primary)]/12 px-1.5 py-0.5 text-[11px] font-black text-[var(--primary-text)]">
              01
            </span>
            <h2 id="auth-step-heading" className="text-lg font-black text-[var(--text)]">
              {t.auth.title}
            </h2>
          </div>
          <p className="mt-0.5 text-xs leading-relaxed text-[var(--text2)]">
            {t.auth.subtitle}
          </p>
        </div>
      </div>

      {awaitingBot && authState.botUrl ? (
        <div className="fc-animate-scale-in space-y-4 rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] p-4 sm:p-5">
          <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-start">
            <div className="hidden shrink-0 rounded-2xl border border-black/10 bg-white p-3 shadow-xs sm:block">
              <QRCodeSVG value={authState.botUrl} size={148} level="M" />
            </div>

            <div className="flex-1 space-y-3 text-center sm:text-left">
              <Badge variant="accent">
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                <span>
                  {authState.status === 'bot_started'
                    ? t.auth.botStartedStatus
                    : t.auth.waitingStatus}
                </span>
              </Badge>

              <p className="text-xs leading-relaxed text-[var(--text2)]">
                <span className="hidden sm:inline">{t.auth.qrHint} </span>
                <span className="sm:hidden">{t.auth.mobileLinkHint} </span>
                <span className="font-extrabold tabular-nums text-[var(--text)]">
                  ({Math.floor(secondsLeft / 60)}:{String(secondsLeft % 60).padStart(2, '0')})
                </span>
              </p>

              {/* Countdown progress rail */}
              <div
                className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--chip-bg)]"
                aria-hidden="true"
              >
                <div
                  className="brand-gradient h-full rounded-full transition-all duration-1000 ease-linear"
                  style={{ width: `${timerPercent}%` }}
                />
              </div>

              <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1 sm:justify-start">
                <a
                  href={authState.botUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="brand-gradient brand-shadow inline-flex items-center gap-2 rounded-xl px-5 py-2.5 text-sm font-black text-white transition-all hover:-translate-y-0.5 hover:brightness-105 active:scale-[0.97]"
                >
                  <span>{t.auth.botLinkBtn}</span>
                  <ExternalLink className="h-4 w-4" aria-hidden="true" />
                </a>

                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => dispatchAuth({ type: 'CANCELLED' })}
                >
                  <XCircle className="h-4 w-4" aria-hidden="true" />
                  <span>{t.auth.cancelBtn}</span>
                </Button>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <form onSubmit={handleStartVerification} className="space-y-4">
          {authState.status === 'expired' ? (
            <div
              role="alert"
              className="fc-animate-fade-in rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-3 text-xs font-bold text-[var(--primary-text)]"
            >
              {authState.error || t.auth.expiredError}
            </div>
          ) : null}

          {authState.status === 'cancelled' ? (
            <div
              role="status"
              className="fc-animate-fade-in rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] p-3 text-xs font-bold text-[var(--text2)]"
            >
              {t.auth.cancelledNotice}
            </div>
          ) : null}

          {authState.status === 'error' && authState.error ? (
            <div
              role="alert"
              className="fc-animate-fade-in rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-3 text-xs font-bold text-[var(--primary-text)]"
            >
              {authState.error}
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="checkout-auth-phone"
                className="mb-1.5 block text-xs font-extrabold text-[var(--text)]"
              >
                {t.auth.phoneLabel}
              </label>
              <div className="relative">
                <Phone
                  className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text2)]"
                  aria-hidden="true"
                />
                <Input
                  id="checkout-auth-phone"
                  type="tel"
                  inputMode="tel"
                  autoComplete="tel"
                  required
                  value={phoneInput}
                  onChange={(e) => {
                    setPhoneInput(e.target.value);
                    setPhoneValidationError(null);
                  }}
                  placeholder="+998 90 123 45 67"
                  aria-invalid={Boolean(phoneValidationError)}
                  aria-describedby={phoneValidationError ? 'checkout-auth-phone-error' : undefined}
                  className="pl-10 font-bold tabular-nums"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="checkout-auth-name"
                className="mb-1.5 block text-xs font-extrabold text-[var(--text)]"
              >
                {t.auth.nameLabel}
              </label>
              <Input
                id="checkout-auth-name"
                type="text"
                autoComplete="name"
                value={customerName}
                onChange={(e) => onCustomerNameChange(e.target.value)}
                placeholder={t.auth.namePlaceholder}
                className="font-bold"
              />
            </div>
          </div>

          {phoneValidationError ? (
            <p
              id="checkout-auth-phone-error"
              role="alert"
              className="text-xs font-bold text-[var(--primary-text)]"
            >
              {phoneValidationError}
            </p>
          ) : null}

          {turnstileEnabled && turnstileSiteKey ? (
            <TurnstileWidget
              siteKey={turnstileSiteKey}
              onToken={setTurnstileToken}
              onExpire={() => setTurnstileToken('')}
            />
          ) : null}

          <Button type="submit" variant="brand" disabled={authState.status === 'starting'}>
            {authState.status === 'starting' ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : authState.status === 'expired' || authState.status === 'error' ? (
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
            ) : null}
            <span>
              {authState.status === 'expired' || authState.status === 'error'
                ? t.auth.retryBtn
                : t.auth.startBtn}
            </span>
          </Button>
        </form>
      )}
    </Card>
  );
}
