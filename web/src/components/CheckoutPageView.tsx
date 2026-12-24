'use client';

import React, { useEffect, useMemo, useReducer, useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Coins,
  Info,
  Loader2,
  MapPin,
  ShoppingBag,
  Store,
  Tag,
  Truck,
} from 'lucide-react';
import { CashLogo, ClickLogo, PaymeLogo } from './PaymentBadges';
import { TelegramVerifyStep } from './TelegramVerifyStep';
import { Alert } from './ui/alert';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Card } from './ui/card';
import { Input, Textarea } from './ui/input';
import { Skeleton } from './ui/skeleton';
import { Switch } from './ui/switch';
import { useCart } from '@/context/CartContext';
import {
  sanitizeExternalHref,
  type PaymentMethodsStatus,
  type PublicConfig,
  type WebQuoteResponse,
  type WebSessionUser,
} from '@/lib/api';
import { getCheckoutMessages } from '@/lib/checkoutI18n';
import {
  buildAttemptSignature,
  checkoutSubmissionReducer,
  INITIAL_PHONE_AUTH_STATE,
  INITIAL_SUBMISSION_STATE,
  isSubmitDisabled,
  phoneAuthReducer,
  selectIdempotencyKey,
  type FulfillmentMode,
  type PaymentMethod,
} from '@/lib/checkoutMachine';
import { checkDeliveryZone, type LatLng } from '@/lib/geo';
import { formatPrice, getLocalizedField, type Locale } from '@/lib/i18n';

const AddressMapPicker = dynamic(
  () => import('./AddressMapPicker').then((mod) => mod.AddressMapPicker),
  { ssr: false },
);

function generateIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `web-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const PENDING_ORDER_STORAGE_KEY = 'gusto_pending_web_order';

interface PendingWebOrder {
  orderId: string;
  trackingToken: string;
  method: PaymentMethod;
  paymentUrl: string | null;
}

function defaultPaymentMethod(methods: PaymentMethodsStatus): PaymentMethod {
  if (methods.click) return 'click';
  if (methods.payme) return 'payme';
  return 'cash';
}

function CheckoutSkeleton() {
  return (
    <div className="grid gap-6 lg:grid-cols-12" aria-busy="true">
      <div className="space-y-5 lg:col-span-7">
        {[0, 1, 2].map((idx) => (
          <Card key={idx} className="space-y-4 p-6">
            <Skeleton className="h-5 w-1/3 rounded-lg" />
            <Skeleton className="h-11 w-full rounded-2xl" />
            <Skeleton className="h-11 w-2/3 rounded-2xl" />
          </Card>
        ))}
      </div>
      <div className="lg:col-span-5">
        <Card className="space-y-4 p-6">
          <Skeleton className="h-5 w-1/2 rounded-lg" />
          <Skeleton className="h-20 w-full rounded-2xl" />
          <Skeleton className="h-13 w-full rounded-2xl" />
        </Card>
      </div>
    </div>
  );
}

export function CheckoutPageView({
  locale,
  config,
  initialPaymentMethods,
}: {
  locale: Locale;
  config: PublicConfig;
  initialPaymentMethods: PaymentMethodsStatus;
}) {
  const ct = getCheckoutMessages(locale);
  const router = useRouter();
  const {
    items,
    hydrated,
    availableCount,
    syncReport,
    clearCart,
    syncWithMenu,
  } = useCart();

  const [authState, dispatchAuth] = useReducer(phoneAuthReducer, INITIAL_PHONE_AUTH_STATE);
  const [subState, dispatchSub] = useReducer(
    checkoutSubmissionReducer,
    INITIAL_SUBMISSION_STATE,
  );

  const paymentMethods = initialPaymentMethods;
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>(() =>
    defaultPaymentMethod(initialPaymentMethods),
  );
  const [cashRestrictionOverride, setCashRestrictionOverride] = useState<string | null>(null);
  const [fulfillmentMode, setFulfillmentMode] = useState<FulfillmentMode>('delivery');
  const [customerName, setCustomerName] = useState('');
  const [deliveryAddress, setDeliveryAddress] = useState('');
  const [coords, setCoords] = useState<LatLng | null>(null);
  const [mapOpen, setMapOpen] = useState(false);
  const [note, setNote] = useState('');
  const [promoInput, setPromoInput] = useState('');
  const [appliedCoupon, setAppliedCoupon] = useState<string | null>(null);
  const [usePoints, setUsePoints] = useState(false);

  const [quote, setQuote] = useState<WebQuoteResponse | null>(null);
  const [quoting, setQuoting] = useState(false);
  const [quoteError, setQuoteError] = useState<string | null>(null);
  const [pendingOrder, setPendingOrder] = useState<PendingWebOrder | null>(null);

  const quoteAbortRef = useRef<AbortController | null>(null);

  const availableItems = useMemo(
    () => items.filter((entry) => entry.is_available && entry.qty > 0),
    [items],
  );

  const cashRestricted = Boolean(
    cashRestrictionOverride !== null ||
      quote?.cash_restricted ||
      authState.user?.cash_restricted,
  );
  const cashRestrictedReason =
    cashRestrictionOverride ||
    quote?.cash_restricted_reason ||
    authState.user?.cash_restricted_reason ||
    null;
  const effectivePaymentMethod: PaymentMethod =
    paymentMethod === 'cash' && cashRestricted
      ? paymentMethods.click
        ? 'click'
        : paymentMethods.payme
          ? 'payme'
          : 'cash'
      : paymentMethod;

  const storeOpen = config.is_active !== false;
  const maxRadiusKm = config.delivery.max_radius_km ?? 15;
  const zoneResult = useMemo(
    () =>
      fulfillmentMode === 'delivery'
        ? checkDeliveryZone(coords, config.branches, maxRadiusKm)
        : { allowed: true },
    [fulfillmentMode, coords, config.branches, maxRadiusKm],
  );
  const currentSubtotal = useMemo(
    () => quote?.subtotal ?? availableItems.reduce((s, i) => s + i.price * i.qty, 0),
    [quote?.subtotal, availableItems],
  );
  const minOrderRequired = useMemo(() => {
    if (fulfillmentMode !== 'delivery') return 0;
    const mins = (config.branches || [])
      .filter((b) => b.is_active !== false && b.delivery_enabled !== false && b.delivery_available !== false && Number(b.min_order_amount) > 0)
      .map((b) => Number(b.min_order_amount));
    return mins.length > 0 ? Math.min(...mins) : 0;
  }, [fulfillmentMode, config.branches]);
  const minOrderError =
    minOrderRequired > 0 && currentSubtotal > 0 && currentSubtotal < minOrderRequired
      ? `${ct.minOrderErrorPrefix}: ${formatPrice(minOrderRequired, locale)}`
      : null;

  useEffect(() => {
    let active = true;
    const init = async () => {
      try {
        const rawPending = window.localStorage.getItem(PENDING_ORDER_STORAGE_KEY);
        if (rawPending) {
          const parsed = JSON.parse(rawPending) as Partial<PendingWebOrder>;
          if (parsed?.orderId) {
            setPendingOrder({
              orderId: String(parsed.orderId),
              trackingToken: String(parsed.trackingToken || ''),
              method: (parsed.method as PaymentMethod) || 'click',
              paymentUrl: parsed.paymentUrl || null,
            });
          }
        }
      } catch {
        // ignore storage errors
      }
      try {
        const meRes = await fetch('/api/session/me', { cache: 'no-store' });
        if (!active) return;
        if (meRes.ok) {
          const meJson = (await meRes.json()) as {
            authenticated?: boolean;
            user?: WebSessionUser | null;
          };
          dispatchAuth({
            type: 'SESSION_LOADED',
            user: meJson.authenticated ? (meJson.user ?? null) : null,
          });
          if (meJson.authenticated && meJson.user?.full_name) {
            setCustomerName((prev) => prev || meJson.user?.full_name || '');
          }
        }
      } catch {
        // Session loading is optional; the server quote and order APIs remain authoritative.
      }
    };
    void init();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!hydrated || items.length === 0) return;
    void syncWithMenu();
    // Sync once after hydration
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated]);

  const attemptSignature = useMemo(
    () =>
      buildAttemptSignature({
        items: availableItems.map((i) => ({ id: i.id, qty: i.qty, price: i.price })),
        fulfillmentMode,
        deliveryAddress,
        ...(coords ? { location: `${coords.lat.toFixed(5)},${coords.lng.toFixed(5)}` } : {}),
        couponCode: appliedCoupon,
        usePoints,
        paymentMethod: effectivePaymentMethod,
        note,
      }),
    [availableItems, fulfillmentMode, deliveryAddress, coords, appliedCoupon, usePoints, effectivePaymentMethod, note],
  );

  useEffect(() => {
    dispatchSub({ type: 'PAYLOAD_CHANGED', signature: attemptSignature });
  }, [attemptSignature]);

  useEffect(() => {
    if (!hydrated || availableItems.length === 0) {
      return;
    }

    const timer = setTimeout(async () => {
      setQuoting(true);
      if (quoteAbortRef.current) {
        quoteAbortRef.current.abort();
      }
      const controller = new AbortController();
      quoteAbortRef.current = controller;

      try {
        const res = await fetch('/api/session/quote', {
          method: 'POST',
          signal: controller.signal,
          headers: {
            'Content-Type': 'application/json',
            'X-Requested-With': 'fetch',
          },
          body: JSON.stringify({
            items: availableItems.map((i) => ({ id: i.id, qty: i.qty })),
            fulfillment_mode: fulfillmentMode,
            coupon_code: appliedCoupon || undefined,
            use_points: usePoints,
            ...(fulfillmentMode === 'delivery' && coords
              ? { location: { lat: coords.lat, lon: coords.lng } }
              : {}),
          }),
        });
        const data = (await res.json().catch(() => ({}))) as WebQuoteResponse & { error?: string };
        if (controller.signal.aborted) return;
        if (!res.ok) {
          setQuoteError(data.error || ct.genericOrderError);
          setQuote(null);
        } else {
          setQuote(data);
          setQuoteError(null);
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setQuoteError(ct.genericOrderError);
      } finally {
        if (!controller.signal.aborted) {
          setQuoting(false);
        }
      }
    }, 300);

    return () => {
      clearTimeout(timer);
      if (quoteAbortRef.current) {
        quoteAbortRef.current.abort();
      }
    };
  }, [
    hydrated,
    availableItems,
    fulfillmentMode,
    coords,
    appliedCoupon,
    usePoints,
    authState.status,
    ct.genericOrderError,
  ]);

  const submitDisabled = isSubmitDisabled({
    storeOpen,
    authStatus: authState.status,
    availableCount: availableItems.length,
    submissionPhase: subState.phase,
    quoting,
    quote,
    fulfillmentMode,
    deliveryAddress,
    zoneAllowed: zoneResult.allowed && !minOrderError,
    couponCodeInput: promoInput,
    paymentMethod: effectivePaymentMethod,
    cashRestricted,
    paymentMethods,
  });

  const handleApplyPromo = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = promoInput.trim().toUpperCase();
    setAppliedCoupon(cleaned || null);
  };

  const handleClearPromo = () => {
    setPromoInput('');
    setAppliedCoupon(null);
  };

  const handlePlaceOrder = async () => {
    if (submitDisabled) return;

    const idemKey = selectIdempotencyKey(subState, attemptSignature, generateIdempotencyKey);
    dispatchSub({
      type: 'SUBMIT_START',
      signature: attemptSignature,
      idempotencyKey: idemKey,
    });

    try {
      const res = await fetch('/api/session/orders', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Idempotency-Key': idemKey,
          'X-Requested-With': 'fetch',
        },
        body: JSON.stringify({
          items: availableItems.map((i) => ({ id: i.id, qty: i.qty })),
          fulfillment_mode: fulfillmentMode,
          delivery_address: fulfillmentMode === 'pickup' ? 'Olib ketish' : deliveryAddress.trim(),
          location: fulfillmentMode === 'delivery' && coords ? { lat: coords.lat, lon: coords.lng } : undefined,
          note: note.trim(),
          coupon_code: quote?.coupon_valid ? quote.coupon_code : undefined,
          use_points: usePoints,
          payment_method: effectivePaymentMethod,
          customer_name: customerName.trim() || authState.user?.full_name || 'Mijoz',
          language: locale,
        }),
      });

      const data = (await res.json().catch(() => ({}))) as {
        success?: boolean;
        error?: string;
        code?: string;
        order?: { id: string; tracking_token?: string };
        payment_url?: string;
      };

      if (res.status === 401) {
        dispatchAuth({ type: 'LOGGED_OUT' });
        dispatchSub({ type: 'SUBMIT_FAILED', error: ct.verifyRequiredHint });
        return;
      }

      if (res.status === 403 && data.code === 'CASH_PAYMENT_RESTRICTED') {
        const msg = data.error || ct.paymentMethods.cashRestrictedBanner;
        setCashRestrictionOverride(msg);
        if (paymentMethods.click) setPaymentMethod('click');
        else if (paymentMethods.payme) setPaymentMethod('payme');
        dispatchSub({ type: 'SUBMIT_FAILED', error: msg });
        return;
      }

      if (!res.ok || !data.order?.id) {
        const msg = data.error || ct.genericOrderError;
        const lower = msg.toLowerCase();
        if (
          lower.includes('mavjud') ||
          lower.includes('tugagan') ||
          lower.includes('narx') ||
          lower.includes('price') ||
          lower.includes('tarkib')
        ) {
          await syncWithMenu();
          dispatchSub({ type: 'SUBMIT_CART_CONFLICT', error: msg });
        } else if (lower.includes('kupon') || lower.includes('promo')) {
          setAppliedCoupon(null);
          dispatchSub({ type: 'SUBMIT_FAILED', error: msg });
        } else {
          dispatchSub({ type: 'SUBMIT_FAILED', error: msg });
        }
        return;
      }

      const trackingToken = String(data.order.tracking_token || '');
      const payUrl = sanitizeExternalHref(data.payment_url);

      dispatchSub({
        type: 'SUBMIT_SUCCEEDED',
        orderId: data.order.id,
        trackingToken,
        paymentUrl: payUrl,
      });

      clearCart();

      if ((effectivePaymentMethod === 'click' || effectivePaymentMethod === 'payme') && payUrl) {
        try {
          window.localStorage.setItem(
            PENDING_ORDER_STORAGE_KEY,
            JSON.stringify({
              orderId: data.order.id,
              trackingToken,
              method: effectivePaymentMethod,
              paymentUrl: payUrl,
            }),
          );
        } catch {
          // ignore storage failures
        }
        window.location.assign(payUrl);
        return;
      }

      const qs = trackingToken ? `?token=${encodeURIComponent(trackingToken)}` : '';
      router.push(`/${locale}/orders/${encodeURIComponent(data.order.id)}${qs}`);
    } catch {
      dispatchSub({ type: 'SUBMIT_FAILED', error: ct.genericOrderError });
    }
  };

  if (subState.phase === 'succeeded' && subState.lastOrderId) {
    return (
      <Card className="fc-animate-scale-in mx-auto max-w-lg space-y-4 p-8 text-center">
        <Loader2 className="mx-auto h-10 w-10 animate-spin text-[var(--primary)]" aria-hidden="true" />
        <h2 className="text-xl font-black tabular-nums text-[var(--text)]">#{subState.lastOrderId}</h2>
        <p className="text-sm text-[var(--text2)]">{ct.placingOrderBtn}</p>
        {subState.lastPaymentUrl ? (
          <a
            href={subState.lastPaymentUrl}
            className="brand-gradient brand-shadow inline-flex items-center justify-center rounded-2xl px-6 py-3 text-sm font-black text-white transition-all hover:-translate-y-0.5 hover:brightness-105"
          >
            {ct.tracking.payNowBtn}
          </a>
        ) : null}
      </Card>
    );
  }

  if (!hydrated) {
    return <CheckoutSkeleton />;
  }

  if (availableCount === 0) {
    return (
      <Card className="fc-animate-scale-in flex flex-col items-center justify-center px-6 py-16 text-center">
        <span
          className="fc-animate-float flex h-16 w-16 items-center justify-center rounded-3xl bg-[var(--primary)]/12 text-[var(--primary-text)]"
          aria-hidden="true"
        >
          <ShoppingBag className="h-8 w-8" />
        </span>
        <h2 className="mt-5 text-2xl font-black text-[var(--text)]">{ct.emptyCartTitle}</h2>
        <p className="mt-2 max-w-md text-sm text-[var(--text2)]">{ct.emptyCartBody}</p>
        <Link
          href={`/${locale}/menu`}
          className="brand-gradient brand-shadow group mt-6 inline-flex items-center gap-2 rounded-2xl px-6 py-3 text-sm font-black text-white transition-all hover:-translate-y-0.5 hover:brightness-105 active:scale-[0.97]"
        >
          <span>{ct.emptyCartCta}</span>
          <ArrowRight
            className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
            aria-hidden="true"
          />
        </Link>
      </Card>
    );
  }

  const enabledPayments = (['cash', 'click', 'payme'] as const).filter(
    (m) => paymentMethods[m],
  );
  const pointsAvailable = quote?.points_available ?? authState.user?.loyalty_points ?? 0;

  const step1Done = authState.status === 'verified';
  const step2Done =
    fulfillmentMode === 'pickup' || (deliveryAddress.trim().length >= 6 && zoneResult.allowed);
  const stepIndicators = [
    { num: '01', label: ct.auth.phoneLabel, done: step1Done },
    { num: '02', label: ct.fulfillmentTitle, done: step2Done },
    { num: '03', label: ct.promoLabel, done: Boolean(quote?.coupon_valid || usePoints) },
    { num: '04', label: ct.paymentTitle, done: Boolean(effectivePaymentMethod) },
  ];

  return (
    <div className="space-y-6">
      {/* Compact Checkout Progress Pills */}
      <div
        className="grid grid-cols-2 gap-2 sm:grid-cols-4"
        aria-hidden="true"
      >
        {stepIndicators.map((step) => (
          <div
            key={step.num}
            className={`flex items-center gap-2 rounded-2xl border px-3 py-2 text-xs font-extrabold transition-colors ${
              step.done
                ? 'border-[var(--success)]/35 bg-[var(--success)]/10 text-[var(--success-text)]'
                : 'border-[var(--border)] bg-[var(--card-bg)] text-[var(--text2)]'
            }`}
          >
            <span
              className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-[10px] font-black ${
                step.done
                  ? 'bg-[var(--success)] text-white'
                  : 'bg-[var(--chip-bg)] text-[var(--text2)]'
              }`}
            >
              {step.done ? <Check className="h-3 w-3" /> : step.num}
            </span>
            <span className="truncate">{step.label}</span>
          </div>
        ))}
      </div>

      {/* Pending Online Order Recovery Banner */}
      {pendingOrder ? (
        <Alert variant="warning" className="fc-animate-fade-in flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <p className="text-sm font-black text-[var(--text)]">
              {ct.pendingOrderTitle} (#{pendingOrder.orderId})
            </p>
            <p className="text-xs text-[var(--text2)]">{ct.pendingOrderBody}</p>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href={`/${locale}/orders/${encodeURIComponent(pendingOrder.orderId)}${
                pendingOrder.trackingToken
                  ? `?token=${encodeURIComponent(pendingOrder.trackingToken)}`
                  : ''
              }`}
              className="brand-gradient rounded-xl px-3.5 py-2 text-xs font-black text-white"
            >
              {ct.pendingOrderBtn}
            </Link>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setPendingOrder(null);
                try {
                  window.localStorage.removeItem(PENDING_ORDER_STORAGE_KEY);
                } catch {
                  // ignore
                }
              }}
            >
              {ct.dismissBtn}
            </Button>
          </div>
        </Alert>
      ) : null}

      {/* Store Closed Gate */}
      {!storeOpen ? (
        <Alert variant="destructive" className="fc-animate-scale-in flex-col gap-1 p-5">
          <p className="text-base font-black">{ct.storeClosedTitle}</p>
          <p className="text-sm font-semibold">
            {config.disabled_message || ct.storeClosedFallback}
          </p>
        </Alert>
      ) : null}

      {/* Cart Conflict / Sync Warning */}
      {subState.phase === 'cart_conflict' ||
      (syncReport && (syncReport.priceUpdates.length > 0 || syncReport.unavailableItems.length > 0)) ? (
        <Alert variant="warning" className="fc-animate-scale-in">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[var(--accent-ink)]" aria-hidden="true" />
          <div className="space-y-1">
            <p className="font-black text-[var(--accent-ink)]">{ct.conflictTitle}</p>
            {subState.error ? <p className="font-semibold text-[var(--text)]">{subState.error}</p> : null}
          </div>
        </Alert>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left Column: Auth, Fulfillment, Address/Map, Comment, Payment */}
        <div className="space-y-5 lg:col-span-7">
          {/* 01. Telegram Phone Verification Step */}
          <TelegramVerifyStep
            locale={locale}
            turnstileEnabled={config.auth.turnstile_enabled}
            turnstileSiteKey={config.auth.turnstile_site_key}
            authState={authState}
            dispatchAuth={dispatchAuth}
            customerName={customerName}
            onCustomerNameChange={setCustomerName}
            onVerified={(user) => {
              if (user.full_name) {
                setCustomerName((prev) => prev || user.full_name);
              }
            }}
          />

          {/* 02. Delivery or Pickup & Address/Map */}
          <Card className="space-y-4 p-5 sm:p-6">
            <div className="flex items-center gap-2">
              <span className="rounded-md bg-[var(--primary)]/12 px-1.5 py-0.5 text-[11px] font-black text-[var(--primary-text)]">
                02
              </span>
              <h2 className="text-lg font-black text-[var(--text)]">{ct.fulfillmentTitle}</h2>
            </div>

            <div
              className="grid grid-cols-2 gap-2 rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] p-1.5"
              role="radiogroup"
              aria-label={ct.fulfillmentTitle}
            >
              <button
                type="button"
                role="radio"
                aria-checked={fulfillmentMode === 'delivery'}
                onClick={() => setFulfillmentMode('delivery')}
                className={`inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-black transition-all duration-150 active:scale-[0.98] ${
                  fulfillmentMode === 'delivery'
                    ? 'brand-gradient brand-shadow text-white'
                    : 'text-[var(--text2)] hover:text-[var(--text)]'
                }`}
              >
                <Truck className="h-4 w-4" aria-hidden="true" />
                <span>{ct.delivery}</span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={fulfillmentMode === 'pickup'}
                onClick={() => setFulfillmentMode('pickup')}
                className={`inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-black transition-all duration-150 active:scale-[0.98] ${
                  fulfillmentMode === 'pickup'
                    ? 'brand-gradient brand-shadow text-white'
                    : 'text-[var(--text2)] hover:text-[var(--text)]'
                }`}
              >
                <Store className="h-4 w-4" aria-hidden="true" />
                <span>{ct.pickup}</span>
              </button>
            </div>

            {fulfillmentMode === 'delivery' ? (
              <div className="fc-animate-fade-in space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label
                    htmlFor="checkout-delivery-address"
                    className="text-xs font-extrabold text-[var(--text)]"
                  >
                    {ct.addressLabel}
                  </label>
                  <button
                    type="button"
                    onClick={() => setMapOpen((v) => !v)}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[var(--primary)]/10 px-2.5 py-1 text-xs font-extrabold text-[var(--primary-text)] transition-colors hover:bg-[var(--primary)]/18 active:scale-95"
                  >
                    <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{mapOpen ? ct.hideMapBtn : ct.openMapBtn}</span>
                  </button>
                </div>

                <Input
                  id="checkout-delivery-address"
                  type="text"
                  value={deliveryAddress}
                  onChange={(e) => setDeliveryAddress(e.target.value)}
                  placeholder={ct.addressPlaceholder}
                  aria-describedby="address-validation-hint"
                  className="py-3"
                />
                {deliveryAddress.trim().length > 0 && deliveryAddress.trim().length < 6 ? (
                  <p id="address-validation-hint" className="text-xs font-bold text-[var(--primary-text)]">
                    {ct.addressMinError}
                  </p>
                ) : null}

                {!zoneResult.allowed ? (
                  <Alert variant="destructive" role="alert">
                    <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <p className="text-xs font-bold">
                      {ct.zoneBlockedError}
                      {zoneResult.reason ? ` (${zoneResult.reason})` : ''}
                    </p>
                  </Alert>
                ) : null}

                {minOrderError ? (
                  <Alert variant="warning" role="alert">
                    <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <p className="text-xs font-bold">{minOrderError}</p>
                  </Alert>
                ) : null}

                {mapOpen ? (
                  <AddressMapPicker
                    locale={locale}
                    value={coords}
                    branches={config.branches}
                    maxRadiusKm={maxRadiusKm}
                    onChange={setCoords}
                    onAddressResolved={(resolved) => setDeliveryAddress(resolved)}
                  />
                ) : null}
              </div>
            ) : (
              <div className="fc-animate-fade-in space-y-2 rounded-2xl border border-[var(--border)] bg-[var(--bg-soft)] p-4 text-xs">
                <p className="font-black text-[var(--text)]">{ct.pickupInfoPrefix}</p>
                {config.branches.map((b) => (
                  <p key={b.id} className="text-[var(--text2)]">
                    <span className="font-bold text-[var(--text)]">
                      {getLocalizedField(b, 'name', locale)}
                    </span>
                    {getLocalizedField(b, 'address', locale)
                      ? ` — ${getLocalizedField(b, 'address', locale)}`
                      : ''}
                    {b.hours ? ` (${b.hours})` : ''}
                  </p>
                ))}
              </div>
            )}

            <div>
              <label
                htmlFor="checkout-order-note"
                className="mb-1.5 block text-xs font-extrabold text-[var(--text)]"
              >
                {ct.commentLabel}
              </label>
              <Textarea
                id="checkout-order-note"
                rows={2}
                maxLength={500}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder={ct.commentPlaceholder}
              />
            </div>
          </Card>

          {/* 03. Promo Code & Loyalty Points */}
          <Card className="space-y-5 p-5 sm:p-6">
            <form onSubmit={handleApplyPromo} className="space-y-2">
              <div className="flex items-center gap-2">
                <span className="rounded-md bg-[var(--primary)]/12 px-1.5 py-0.5 text-[11px] font-black text-[var(--primary-text)]">
                  03
                </span>
                <label
                  htmlFor="checkout-promo-input"
                  className="text-xs font-extrabold uppercase tracking-wider text-[var(--text)]"
                >
                  {ct.promoLabel}
                </label>
              </div>
              <div className="flex gap-2">
                <div className="relative flex-1">
                  <Tag
                    className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text2)]"
                    aria-hidden="true"
                  />
                  <Input
                    id="checkout-promo-input"
                    type="text"
                    value={promoInput}
                    onChange={(e) => setPromoInput(e.target.value.toUpperCase())}
                    placeholder={ct.promoPlaceholder}
                    className="pl-10 font-extrabold uppercase"
                  />
                </div>
                <Button type="submit" variant="outline" size="sm" className="h-auto px-4">
                  {ct.applyPromoBtn}
                </Button>
                {appliedCoupon ? (
                  <Button type="button" variant="ghost" size="sm" onClick={handleClearPromo} className="h-auto">
                    {ct.clearPromoBtn}
                  </Button>
                ) : null}
              </div>

              {quote?.coupon_code && quote.coupon_valid ? (
                <p className="fc-animate-fade-in inline-flex items-center gap-1 text-xs font-extrabold text-[var(--success-text)]">
                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {ct.promoApplied}: {quote.coupon_code} (-
                    {formatPrice(quote.coupon_discount, locale)})
                  </span>
                </p>
              ) : quote?.coupon_error ? (
                <p role="alert" className="text-xs font-bold text-[var(--primary-text)]">
                  {quote.coupon_error}
                </p>
              ) : promoInput.trim().length > 0 &&
                promoInput.trim().toUpperCase() !== (appliedCoupon || '') ? (
                <p className="text-xs font-semibold text-[var(--accent-ink)]">
                  {ct.unappliedPromoWarning}
                </p>
              ) : null}
            </form>

            <div className="flex items-center justify-between gap-4 border-t border-[var(--border)] pt-4">
              <div className="space-y-0.5">
                <div className="inline-flex items-center gap-1.5 text-sm font-black text-[var(--text)]">
                  <Coins className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                  <span>{ct.loyaltyTitle}</span>
                </div>
                <p className="text-xs text-[var(--text2)]">{ct.loyaltySubtitle}</p>
                {authState.status === 'verified' ? (
                  <p className="text-xs font-extrabold tabular-nums text-[var(--accent-ink)]">
                    {ct.loyaltyAvailablePrefix}: {pointsAvailable}
                  </p>
                ) : (
                  <p className="text-xs font-semibold text-[var(--text2)]">{ct.loyaltyLoginHint}</p>
                )}
              </div>

              <Switch
                checked={usePoints}
                aria-label={ct.loyaltyTitle}
                disabled={authState.status !== 'verified' || pointsAvailable <= 0}
                onCheckedChange={setUsePoints}
              />
            </div>
          </Card>

          {/* 04. Payment Method from /api/payments/methods */}
          <Card className="space-y-3.5 p-5 sm:p-6">
            <div className="flex items-center gap-2">
              <span className="rounded-md bg-[var(--primary)]/12 px-1.5 py-0.5 text-[11px] font-black text-[var(--primary-text)]">
                04
              </span>
              <h2 className="text-lg font-black text-[var(--text)]">{ct.paymentTitle}</h2>
            </div>
            <div className="grid gap-3 sm:grid-cols-3" role="radiogroup" aria-label={ct.paymentTitle}>
              {enabledPayments.map((method) => {
                const isCashDisabled = method === 'cash' && cashRestricted;
                const selected = effectivePaymentMethod === method && !isCashDisabled;
                const label = ct.paymentMethods[method];
                const sub = isCashDisabled
                  ? ct.paymentMethods.cashRestrictedSub
                  : ct.paymentMethods[`${method}Sub` as keyof typeof ct.paymentMethods];
                return (
                  <button
                    key={method}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    aria-disabled={isCashDisabled}
                    disabled={isCashDisabled}
                    onClick={() => {
                      if (!isCashDisabled) setPaymentMethod(method);
                    }}
                    className={`relative flex items-center gap-3 rounded-2xl border p-3.5 text-left transition-all duration-150 ${
                      isCashDisabled
                        ? 'cursor-not-allowed border-[var(--border)] bg-[var(--bg-soft)] opacity-50 grayscale'
                        : selected
                          ? 'cursor-pointer border-[var(--primary)] bg-[var(--primary)]/8 ring-1 ring-[var(--primary)] shadow-xs active:scale-[0.98]'
                          : 'cursor-pointer border-[var(--border)] bg-[var(--bg-soft)] hover:border-[var(--primary)]/40 hover:bg-[var(--card-bg)] active:scale-[0.98]'
                    }`}
                  >
                    {method === 'click' ? (
                      <ClickLogo size={34} />
                    ) : method === 'payme' ? (
                      <PaymeLogo size={34} />
                    ) : (
                      <CashLogo size={34} label={label} />
                    )}
                    <div className="min-w-0 pr-5">
                      <p className="text-sm font-black text-[var(--text)]">{label}</p>
                      <p className="text-[11px] font-semibold leading-snug text-[var(--text2)]">{sub}</p>
                    </div>
                    {selected ? (
                      <span
                        aria-hidden="true"
                        className="fc-animate-pop brand-gradient absolute right-2.5 top-2.5 flex h-5 w-5 items-center justify-center rounded-full text-white"
                      >
                        <Check className="h-3 w-3" />
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
            {cashRestricted ? (
              <Alert variant="warning" role="alert">
                <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                <p className="text-xs font-semibold">
                  {cashRestrictedReason || ct.paymentMethods.cashRestrictedBanner}
                </p>
              </Alert>
            ) : null}
          </Card>
        </div>

        {/* Right Column: Live Server Quote Summary & Place Order */}
        <aside className="lg:col-span-5">
          <Card className="sticky top-24">
            <div className="mx-5 mt-4 h-1 rounded-full brand-gradient opacity-90 sm:mx-6" aria-hidden="true" />
            <div className="space-y-5 px-5 pb-5 pt-4 sm:px-6 sm:pb-6">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-lg font-black text-[var(--text)]">{ct.summaryTitle}</h2>
                {quoting ? (
                  <Loader2 className="h-4 w-4 animate-spin text-[var(--primary)]" aria-hidden="true" />
                ) : null}
              </div>

              {/* Compact Cart Items Recap */}
              <ul className="max-h-56 space-y-2.5 overflow-y-auto border-b border-[var(--border)] pb-4 text-xs">
                {availableItems.map((entry) => (
                  <li key={entry.id} className="flex items-center justify-between gap-2">
                    <span className="truncate font-bold text-[var(--text)]">
                      <span className="tabular-nums">{entry.qty} ×</span>{' '}
                      {getLocalizedField(entry as unknown as Record<string, unknown>, 'name', locale)}
                    </span>
                    <span className="shrink-0 whitespace-nowrap font-extrabold tabular-nums text-[var(--text2)]">
                      {formatPrice(entry.price * entry.qty, locale)}
                    </span>
                  </li>
                ))}
              </ul>

              {quoteError ? (
                <div
                  role="alert"
                  className="rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-3 text-xs font-bold text-[var(--primary-text)]"
                >
                  {quoteError}
                </div>
              ) : quote ? (
                <div className="space-y-2.5 text-sm">
                  <div className="flex items-center justify-between">
                    <span className="text-[var(--text2)]">{ct.subtotalLabel}</span>
                    <span className="font-extrabold tabular-nums text-[var(--text)]">
                      {formatPrice(quote.subtotal, locale)}
                    </span>
                  </div>

                  <div className="flex items-center justify-between">
                    <span className="text-[var(--text2)]">{ct.deliveryFeeLabel}</span>
                    <span className="font-extrabold tabular-nums text-[var(--text)]">
                      {formatPrice(quote.delivery_fee, locale)}
                    </span>
                  </div>

                  {quote.coupon_discount > 0 ? (
                    <div className="flex items-center justify-between text-[var(--success-text)]">
                      <span>{ct.promoDiscountLabel}</span>
                      <span className="font-extrabold tabular-nums">
                        -{formatPrice(quote.coupon_discount, locale)}
                      </span>
                    </div>
                  ) : null}

                  {quote.points_used_uzs > 0 ? (
                    <div className="flex items-center justify-between text-[var(--accent-ink)]">
                      <span>{ct.loyaltyDiscountLabel}</span>
                      <span className="font-extrabold tabular-nums">
                        -{formatPrice(quote.points_used_uzs, locale)}
                      </span>
                    </div>
                  ) : null}

                  {quote.points_earned > 0 ? (
                    <div className="flex items-center justify-between text-xs text-[var(--text2)]">
                      <span>{ct.earnedPointsLabel}</span>
                      <Badge variant="outline" className="rounded-lg px-2 py-0.5 text-xs font-black tabular-nums text-[var(--text)]">
                        +{quote.points_earned}
                      </Badge>
                    </div>
                  ) : null}

                  <div className="flex items-center justify-between border-t border-[var(--border)] pt-3.5 text-base">
                    <span className="font-black text-[var(--text)]">{ct.totalLabel}</span>
                    <span className="text-xl font-black tabular-nums text-[var(--primary-text)]">
                      {formatPrice(quote.total, locale)}
                    </span>
                  </div>
                </div>
              ) : (
                <p className="text-xs font-semibold text-[var(--text2)]">{ct.quotingLabel}</p>
              )}

              {subState.phase === 'error' && subState.error ? (
                <div
                  role="alert"
                  className="fc-animate-fade-in rounded-2xl border border-[var(--primary)]/30 bg-[var(--primary)]/10 p-3 text-xs font-bold text-[var(--primary-text)]"
                >
                  {subState.error}
                </div>
              ) : null}

              {authState.status !== 'verified' ? (
                <p className="flex items-start gap-2 rounded-2xl bg-[var(--bg-soft)] p-3 text-xs font-bold text-[var(--text2)]">
                  <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--primary)]" aria-hidden="true" />
                  <span>{ct.verifyRequiredHint}</span>
                </p>
              ) : null}

              <Button
                variant="brand"
                size="lg"
                disabled={submitDisabled}
                aria-busy={subState.phase === 'submitting'}
                onClick={handlePlaceOrder}
                className="w-full"
              >
                {subState.phase === 'submitting' ? (
                  <>
                    <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
                    <span>{ct.placingOrderBtn}</span>
                  </>
                ) : (
                  <span className="tabular-nums">
                    {ct.placeOrderBtn}
                    {quote ? ` • ${formatPrice(quote.total, locale)}` : ''}
                  </span>
                )}
              </Button>
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}
