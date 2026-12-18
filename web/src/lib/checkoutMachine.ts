import type { PaymentMethodsStatus, WebQuoteResponse, WebSessionUser } from './api';

export type FulfillmentMode = 'delivery' | 'pickup';
export type PaymentMethod = 'cash' | 'click' | 'payme';

export type PhoneAuthStatus =
  | 'unauthenticated'
  | 'starting'
  | 'pending'
  | 'bot_started'
  | 'verified'
  | 'expired'
  | 'cancelled'
  | 'error';

export interface PhoneAuthState {
  status: PhoneAuthStatus;
  nonce: string | null;
  pollSecret: string | null;
  botUrl: string | null;
  expiresIn: number;
  error: string | null;
  user: WebSessionUser | null;
}

export type PhoneAuthAction =
  | { type: 'SESSION_LOADED'; user: WebSessionUser | null }
  | { type: 'START_REQUESTED' }
  | { type: 'START_SUCCEEDED'; nonce: string; pollSecret: string; botUrl: string; expiresIn: number }
  | { type: 'START_FAILED'; error: string }
  | { type: 'POLL_UPDATE'; status: 'pending' | 'bot_started' }
  | { type: 'VERIFIED'; user: WebSessionUser }
  | { type: 'EXPIRED'; error?: string }
  | { type: 'CANCELLED' }
  | { type: 'POLL_ERROR'; error: string }
  | { type: 'LOGGED_OUT' };

export const INITIAL_PHONE_AUTH_STATE: PhoneAuthState = {
  status: 'unauthenticated',
  nonce: null,
  pollSecret: null,
  botUrl: null,
  expiresIn: 0,
  error: null,
  user: null,
};

export function phoneAuthReducer(state: PhoneAuthState, action: PhoneAuthAction): PhoneAuthState {
  switch (action.type) {
    case 'SESSION_LOADED':
      if (action.user) {
        return {
          status: 'verified',
          nonce: null,
          pollSecret: null,
          botUrl: null,
          expiresIn: 0,
          error: null,
          user: action.user,
        };
      }
      return INITIAL_PHONE_AUTH_STATE;

    case 'START_REQUESTED':
      return {
        ...state,
        status: 'starting',
        error: null,
      };

    case 'START_SUCCEEDED':
      return {
        status: 'pending',
        nonce: action.nonce,
        pollSecret: action.pollSecret,
        botUrl: action.botUrl,
        expiresIn: action.expiresIn,
        error: null,
        user: null,
      };

    case 'START_FAILED':
      return {
        ...INITIAL_PHONE_AUTH_STATE,
        status: 'error',
        error: action.error,
      };

    case 'POLL_UPDATE':
      if (state.status !== 'pending' && state.status !== 'bot_started') {
        return state;
      }
      return {
        ...state,
        status: action.status,
      };

    case 'VERIFIED':
      return {
        status: 'verified',
        nonce: null,
        pollSecret: null,
        botUrl: null,
        expiresIn: 0,
        error: null,
        user: action.user,
      };

    case 'EXPIRED':
      return {
        ...INITIAL_PHONE_AUTH_STATE,
        status: 'expired',
        error: action.error ?? null,
      };

    case 'CANCELLED':
      return {
        ...INITIAL_PHONE_AUTH_STATE,
        status: 'cancelled',
      };

    case 'POLL_ERROR':
      return {
        ...INITIAL_PHONE_AUTH_STATE,
        status: 'error',
        error: action.error,
      };

    case 'LOGGED_OUT':
      return INITIAL_PHONE_AUTH_STATE;
  }
}

export type OrderSubmitPhase =
  | 'idle'
  | 'submitting'
  | 'cart_conflict'
  | 'error'
  | 'succeeded';

export interface CheckoutSubmissionState {
  phase: OrderSubmitPhase;
  attemptSignature: string | null;
  idempotencyKey: string | null;
  error: string | null;
  lastOrderId: string | null;
  lastTrackingToken: string | null;
  lastPaymentUrl: string | null;
}

export type CheckoutSubmissionAction =
  | { type: 'SUBMIT_START'; signature: string; idempotencyKey: string }
  | { type: 'SUBMIT_SUCCEEDED'; orderId: string; trackingToken: string; paymentUrl: string | null }
  | { type: 'SUBMIT_CART_CONFLICT'; error: string }
  | { type: 'SUBMIT_FAILED'; error: string }
  | { type: 'PAYLOAD_CHANGED'; signature: string };

export const INITIAL_SUBMISSION_STATE: CheckoutSubmissionState = {
  phase: 'idle',
  attemptSignature: null,
  idempotencyKey: null,
  error: null,
  lastOrderId: null,
  lastTrackingToken: null,
  lastPaymentUrl: null,
};

export function checkoutSubmissionReducer(
  state: CheckoutSubmissionState,
  action: CheckoutSubmissionAction,
): CheckoutSubmissionState {
  switch (action.type) {
    case 'SUBMIT_START':
      return {
        ...state,
        phase: 'submitting',
        attemptSignature: action.signature,
        idempotencyKey: action.idempotencyKey,
        error: null,
      };

    case 'SUBMIT_SUCCEEDED':
      return {
        ...state,
        phase: 'succeeded',
        error: null,
        lastOrderId: action.orderId,
        lastTrackingToken: action.trackingToken,
        lastPaymentUrl: action.paymentUrl,
      };

    case 'SUBMIT_CART_CONFLICT':
      return {
        ...state,
        phase: 'cart_conflict',
        // Rotate attempt key next time since cart contents/prices changed
        idempotencyKey: null,
        error: action.error,
      };

    case 'SUBMIT_FAILED':
      return {
        ...state,
        phase: 'error',
        // Preserve idempotencyKey when attemptSignature did not change so retries reuse it
        error: action.error,
      };

    case 'PAYLOAD_CHANGED':
      if (state.attemptSignature === action.signature) {
        return state;
      }
      return {
        ...state,
        phase: state.phase === 'succeeded' ? 'succeeded' : 'idle',
        attemptSignature: action.signature,
        idempotencyKey: null,
        error: null,
      };
  }
}

export function normalizeUzPhoneInput(raw: string): string | null {
  const digits = raw.replace(/\D/g, '');
  if (digits.length === 9) return `+998${digits}`;
  if (digits.length === 12 && digits.startsWith('998')) return `+${digits}`;
  return null;
}

export function buildAttemptSignature(params: {
  items: Array<{ id: string; qty: number; price: number }>;
  fulfillmentMode: FulfillmentMode;
  deliveryAddress: string;
  couponCode: string | null;
  usePoints: boolean;
  paymentMethod: PaymentMethod;
  note: string;
}): string {
  return JSON.stringify({
    items: params.items.map((i) => ({ id: i.id, qty: i.qty, price: i.price })),
    mode: params.fulfillmentMode,
    addr: params.fulfillmentMode === 'pickup' ? 'pickup' : params.deliveryAddress.trim(),
    coupon: (params.couponCode || '').trim().toUpperCase(),
    pts: params.usePoints,
    pay: params.paymentMethod,
    note: params.note.trim(),
  });
}

export function selectIdempotencyKey(
  state: CheckoutSubmissionState,
  currentSignature: string,
  createKey: () => string,
): string {
  if (state.attemptSignature === currentSignature && state.idempotencyKey) {
    return state.idempotencyKey;
  }
  return createKey();
}

export function isSubmitDisabled(params: {
  storeOpen: boolean;
  authStatus: PhoneAuthStatus;
  availableCount: number;
  submissionPhase: OrderSubmitPhase;
  quoting: boolean;
  quote: WebQuoteResponse | null;
  fulfillmentMode: FulfillmentMode;
  deliveryAddress: string;
  zoneAllowed: boolean;
  couponCodeInput: string;
  paymentMethod?: PaymentMethod;
  cashRestricted?: boolean;
  paymentMethods?: PaymentMethodsStatus;
}): boolean {
  if (!params.storeOpen) return true;
  if (params.authStatus !== 'verified') return true;
  if (params.availableCount <= 0) return true;
  if (params.submissionPhase === 'submitting') return true;
  if (params.quoting || !params.quote) return true;
  if (!params.zoneAllowed) return true;
  if (params.fulfillmentMode === 'delivery' && params.deliveryAddress.trim().length < 6) {
    return true;
  }
  if (params.cashRestricted && params.paymentMethod === 'cash') {
    return true;
  }
  if (params.paymentMethods && params.paymentMethod && !params.paymentMethods[params.paymentMethod]) {
    return true;
  }
  return false;
}
